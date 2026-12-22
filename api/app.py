"""API do CAR Fluxo e servidor da interface web.

Rotas:
    POST /v1/processos                      cria um pré-cadastro (código do CAR, arquivo, desenho ou texto)
    GET  /v1/processos/{id}                 situação, etapa e, quando pronto, o resultado
    GET  /v1/processos/{id}/camadas.geojson camadas para o mapa
    POST /v1/processos/{id}/atualizar       dados do analista, pendências feitas, sede (sem refazer o geoprocessamento)
    POST /v1/processos/{id}/reprocessar     área em 2008, servidão confirmada, cômputo de APP (refaz o cálculo)
    POST /v1/processos/{id}/analisar        cruza com o que está declarado no SICAR para um CAR inscrito
    GET  /v1/processos/{id}/arquivos/{rel}  pacote, ficha, shapefiles, KML, GeoPackage
    GET  /v1/exemplos                       imóveis de exemplo
"""
from __future__ import annotations

import json
import re
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from shapely.geometry import Point, shape

from carfluxo import __version__, entrada, gerador, saida, validacao
from carfluxo.cadastro import montar as montar_cadastro
from carfluxo.config import PROCESSOS, RAIZ
from carfluxo.entrada import Entrada, EntradaInvalida
from carfluxo.fontes.consulta_car import CodigoNaoEncontrado
from carfluxo.motor.camadas import nova
from carfluxo.pendencias import montar as montar_pendencias
from carfluxo.rede import FonteIndisponivel

app = FastAPI(title="CAR Fluxo", version=__version__,
              description="Do perímetro ou do código do CAR ao pré-cadastro, com a lista do que o analista precisa fazer.")
_exec = ThreadPoolExecutor(max_workers=2)
_lock = threading.Lock()
_jobs: dict[str, dict] = {}
_travas: dict[str, threading.Lock] = {}  # uma por processo: serializa exportação, atualização e reprocesso
RE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

EXEMPLOS = [
    {"rotulo": "Sapucaia/RJ · 186 ha · Mata Atlântica", "codigo": "RJ-3305406-77E7693004F54E9498DEBFF9D43E11D9"},
]


# ----------------------------------------------------------------- persistência mínima


def _pasta(id_: str) -> Path:
    """Pasta do processo. O id vem da URL: só letras, números, _ e -, e a pasta tem de ficar dentro de PROCESSOS."""
    if not RE_ID.fullmatch(id_ or ""):
        raise HTTPException(404, "Processo não encontrado.")
    raiz = PROCESSOS.resolve()
    pasta = (raiz / id_).resolve()
    if pasta.parent != raiz:
        raise HTTPException(404, "Processo não encontrado.")
    return pasta


def _trava(id_: str) -> threading.Lock:
    with _lock:
        return _travas.setdefault(id_, threading.Lock())


def _sem_caminho(msg: str) -> str:
    """Tira caminhos absolutos da máquina das mensagens que vão para a tela."""
    for base in (RAIZ.resolve(), Path.home()):  # a pasta do projeto antes da pasta do usuário, que a contém
        for p in (str(base), str(base).replace("\\", "/")):
            msg = msg.replace(p, "…")
    return msg


def _salvar_entrada(id_: str, ent: Entrada) -> None:
    saida.salvar_entrada(ent, _pasta(id_))


def _ler_entrada(id_: str) -> Entrada | None:
    arq = _pasta(id_) / "entrada.json"
    if not arq.exists():
        return None
    d = json.loads(arq.read_text(encoding="utf-8"))
    return Entrada(geom=shape(d["geom"]), origem=d["origem"], nome_arquivo=d.get("nome_arquivo"),
                   cod_imovel=d.get("cod_imovel"), atributos_sicar=d.get("atributos_sicar") or {},
                   avisos=d.get("avisos") or [])


def _job(id_: str) -> dict:
    pasta = _pasta(id_)
    with _lock:
        j = _jobs.get(id_)
    if j:
        return j
    if (pasta / "resultado.json").exists():
        dados = json.loads((pasta / "resultado.json").read_text(encoding="utf-8"))
        j = {"id": id_, "status": "pronto", "etapa": "Pronto", "progresso": 1.0, "dados": dados, "res": None,
             "parametros": dados.get("parametros") or {}}
        with _lock:
            return _jobs.setdefault(id_, j)
    raise HTTPException(404, "Processo não encontrado.")


def _rodar(id_: str, ent: Entrada, parametros: dict, j: dict) -> None:
    def prog(msg: str, frac: float) -> None:
        j["etapa"], j["progresso"] = msg, frac

    try:
        j["status"] = "processando"
        res = gerador.gerar(ent, parametros, prog, id_=id_)
        j["etapa"] = "Gravando arquivos"
        with _trava(id_):
            saida.exportar(res)
            j.update(status="pronto", etapa="Pronto", progresso=1.0, dados=res.dados, res=res,
                     parametros=res.parametros)
    except Exception as e:
        traceback.print_exc()
        j.update(status="erro", erro=_sem_caminho(f"{type(e).__name__}: {e}"))


def _iniciar(ent: Entrada, parametros: dict, id_: str | None = None) -> dict:
    """Põe o processo na fila. No reprocesso, quem chama já segura a trava do id."""
    id_ = id_ or uuid.uuid4().hex[:12]
    _salvar_entrada(id_, ent)
    j = {"id": id_, "status": "fila", "etapa": "Na fila", "progresso": 0.0, "dados": None, "res": None,
         "parametros": parametros}
    with _lock:
        _jobs[id_] = j
    _exec.submit(_rodar, id_, ent, parametros, j)
    return {"id": id_, "status": "fila", "avisos": ent.avisos}


# ----------------------------------------------------------------- rotas


@app.get("/", include_in_schema=False)
def raiz():
    return RedirectResponse("/app/")


@app.get("/v1/saude")
def saude():
    return {"ok": True, "versao": __version__}


@app.get("/v1/exemplos")
def exemplos():
    return EXEMPLOS


@app.post("/v1/processos")
async def criar(
    texto: str | None = Form(None),
    geojson: str | None = Form(None),
    epsg: int | None = Form(None),
    parametros: str | None = Form(None),
    arquivo: UploadFile | None = File(None),
):
    try:
        par = json.loads(parametros) if parametros else {}
        if not isinstance(par, dict):
            raise EntradaInvalida("Os parâmetros precisam ser um objeto JSON.")
        if arquivo is not None and arquivo.filename:
            ent = entrada.de_arquivo(arquivo.filename, await arquivo.read(), epsg)
        elif geojson:
            ent = entrada.de_geojson_desenho(json.loads(geojson))
        elif texto:
            ent = entrada.de_texto(texto)
        else:
            raise EntradaInvalida("Informe um código do CAR, um arquivo ou desenhe o perímetro.")
    except EntradaInvalida as e:
        raise HTTPException(422, str(e)) from e
    except json.JSONDecodeError as e:
        raise HTTPException(422, f"JSON inválido: {e}") from e
    except FonteIndisponivel as e:
        raise HTTPException(
            503, _sem_caminho(f"O SICAR não respondeu agora ({e}). Tente de novo ou envie o perímetro em arquivo.")
        ) from e
    return _iniciar(ent, par)


@app.get("/v1/processos/{id_}")
def situacao(id_: str):
    j = _job(id_)
    out = {k: j.get(k) for k in ("id", "status", "etapa", "progresso", "erro")}
    if j["status"] == "pronto":
        out["resultado"] = j["dados"]
    return out


@app.get("/v1/processos/{id_}/camadas.geojson")
def camadas(id_: str):
    arq = _pasta(id_) / "camadas.geojson"
    if not arq.exists():
        raise HTTPException(404, "Camadas ainda não geradas.")
    # O arquivo muda a cada reprocesso e análise: sem isto o navegador reaproveita a versão antiga.
    return FileResponse(arq, media_type="application/geo+json", headers={"Cache-Control": "no-cache"})


class Atualizacao(BaseModel):
    cadastro: dict | None = None
    feitos: list[str] | None = None
    sede: list[float] | None = None


@app.post("/v1/processos/{id_}/atualizar")
def atualizar(id_: str, a: Atualizacao):
    _job(id_)  # 404 antes de pegar a trava
    with _trava(id_):
        return _atualizar(id_, a)


def _atualizar(id_: str, a: Atualizacao) -> dict:
    j = _job(id_)
    if j["status"] != "pronto":
        raise HTTPException(409, "O processo ainda não terminou.")
    res = j.get("res")
    if res is None:  # servidor reiniciado: refaz a partir da entrada gravada (usa o cache das fontes)
        ent = _ler_entrada(id_)
        if ent is None:
            raise HTTPException(410, "Entrada não encontrada; gere de novo.")
        par = {**(j.get("parametros") or {})}
        res = gerador.gerar(ent, par, id_=id_)
        j["res"] = res
    par = res.parametros
    if a.cadastro is not None:
        par["cadastro"] = {k: v for k, v in {**(par.get("cadastro") or {}), **a.cadastro}.items() if v not in (None, "")}
    if a.feitos is not None:
        par["feitos"] = a.feitos
    if a.sede is not None:
        p = Point(a.sede)
        if not res.entrada.geom.buffer(1e-6).contains(p):
            raise HTTPException(422, "A sede precisa ficar dentro do perímetro do imóvel.")
        par["sede"] = list(a.sede)
        res.camadas["sede"] = nova("sede", [(p, {"descricao": "sede informada pelo analista"})], status="automatico")
    res.dados["parametros"] = par
    res.dados["pendencias"] = montar_pendencias(res)
    res.dados["cadastro"] = montar_cadastro(res)
    res.dados["pre_analise"] = validacao.pre_analise(res)  # a área do documento muda o inciso II
    saida.exportar(res)
    j.update(dados=res.dados, parametros=par)
    return {"ok": True, "resultado": res.dados}


class Reprocesso(BaseModel):
    area_2008_ha: float | None = None
    servidao_confirmada_ha: float | None = None
    permitir_art15: bool | None = None


@app.post("/v1/processos/{id_}/reprocessar")
def reprocessar(id_: str, r: Reprocesso):
    _job(id_)
    with _trava(id_):  # checar e trocar a situação de uma vez só: dois cliques não abrem dois cálculos
        j = _job(id_)
        if j["status"] in ("fila", "processando"):
            raise HTTPException(409, "Já está processando.")
        ent = _ler_entrada(id_)
        if ent is None:
            raise HTTPException(410, "Entrada não encontrada; gere de novo.")
        par = {**(j.get("parametros") or {})}
        if r.permitir_art15 is not None:
            par["permitir_art15"] = r.permitir_art15
        if r.area_2008_ha is not None:  # 0 ou negativo = usar a área atual
            par["area_2008_ha"] = r.area_2008_ha if r.area_2008_ha > 0 else None
        if r.servidao_confirmada_ha is not None:
            par["servidao_confirmada_ha"] = max(r.servidao_confirmada_ha, 0.0)
        return _iniciar(ent, par, id_=id_)


class PedidoAnalise(BaseModel):
    cod_imovel: str | None = None


@app.post("/v1/processos/{id_}/analisar")
def analisar(id_: str, p: PedidoAnalise):
    """Cruza o processo com o que está declarado no SICAR para o CAR indicado (ou o sugerido)."""
    _job(id_)
    with _trava(id_):
        j = _job(id_)
        if j["status"] in ("fila", "processando"):
            raise HTTPException(409, "Já está processando.")
        ent = _ler_entrada(id_)
        if ent is None:
            raise HTTPException(410, "Entrada não encontrada; gere de novo.")
        if p.cod_imovel and p.cod_imovel.strip():
            cod = entrada.normalizar_codigo(p.cod_imovel)
            if not cod:
                raise HTTPException(422, f"Código do CAR inválido: {p.cod_imovel.strip()[:60]!r}. "
                                         "Formato: UF-1234567-32 caracteres hexadecimais.")
        else:
            cod = validacao.cod_sugerido(j.get("dados") or {})
        if not cod:
            raise HTTPException(422, "Informe o código do CAR inscrito que deve ser comparado.")
        try:
            validacao.checar_codigo(cod, ent.geom, ent.cod_imovel)
        except (CodigoNaoEncontrado, validacao.AnaliseInvalida) as e:
            raise HTTPException(422, str(e)) from e
        except FonteIndisponivel as e:
            raise HTTPException(503, _sem_caminho(f"A consulta pública do CAR não respondeu agora ({e}).")) from e
        par = {**(j.get("parametros") or {}), "analise_cod": cod}
        return _iniciar(ent, par, id_=id_)


@app.get("/v1/processos/{id_}/arquivos/{rel:path}")
def arquivo(id_: str, rel: str):
    base = _pasta(id_)
    alvo = (base / rel).resolve()
    if not alvo.is_relative_to(base) or alvo == base or not alvo.is_file():
        raise HTTPException(404, "Arquivo não encontrado.")
    tipos = {".html": "text/html; charset=utf-8", ".json": "application/json", ".geojson": "application/geo+json",
             ".zip": "application/zip", ".kml": "application/vnd.google-earth.kml+xml",
             ".gpkg": "application/geopackage+sqlite3", ".txt": "text/plain; charset=utf-8"}
    inline = alvo.suffix in (".html", ".json", ".txt")
    return FileResponse(alvo, media_type=tipos.get(alvo.suffix, "application/octet-stream"),
                        filename=None if inline else alvo.name, headers={"Cache-Control": "no-cache"})


@app.exception_handler(EntradaInvalida)
def _entrada_invalida(_, exc: EntradaInvalida):
    return JSONResponse({"detail": str(exc)}, status_code=422)


WEB = RAIZ / "web"
WEB.mkdir(exist_ok=True)
app.mount("/app", StaticFiles(directory=WEB, html=True), name="web")


def _main():  # pragma: no cover
    import uvicorn

    uvicorn.run("api.app:app", host="127.0.0.1", port=8050)


if __name__ == "__main__":  # pragma: no cover
    _main()
