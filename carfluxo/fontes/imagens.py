"""Imagens Landsat do imóvel: a do marco legal (até 22/07/2008) e a atual, do catálogo aberto do INPE.

Servem para o analista ver o que já estava aberto em 22/07/2008 (Lei 12.651, art. 3º, IV). São
evidência visual: não entram no cálculo de áreas, que continua vindo do PRODES.

Regras:
- a imagem do marco só usa cenas até 22/07/2008; nada posterior preenche falha;
- a cena principal é a que melhor junta proximidade da data e pixels válidos sobre o imóvel;
- nuvem, sombra e as faixas sem dado do Landsat 7 (defeito do sensor desde 2003) são preenchidas
  pelas cenas seguintes, e cada data usada fica registrada com a parte do imóvel que ela cobre;
- as duas imagens usam o mesmo realce, para a diferença de cor ser do terreno e não do ajuste.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import numpy as np
from shapely import transform
from shapely.geometry.base import BaseGeometry

from ..config import CACHE, ENDPOINTS, VALIDADE_CACHE
from ..rede import buscar_json
from . import RegistroFonte

log = logging.getLogger(__name__)

MARCO = date(2008, 7, 22)
INICIO_MARCO = date(2007, 4, 1)  # duas estações secas antes do marco
BANDAS = ["blue", "green", "red", "nir08", "swir16"]
SENSOR = {"LT05": "Landsat 5", "LE07": "Landsat 7", "LC08": "Landsat 8", "LC09": "Landsat 9"}
NUVEM_MAX = 60  # % da cena inteira; o que vale mesmo é a máscara de pixels sobre o imóvel
AZUL_MAX = 0.15  # reflectância no azul acima disso é névoa ou nuvem fina que a máscara não marcou
LOTE, MAX_LOTES, MAX_CENAS = 16, 3, 6
PRAZO_S = 75  # depois disso não abre lote novo: a imagem não pode segurar o pré-cadastro
RAIO = 6378137.0
# Realce fixo (reflectância de superfície mínima e máxima por canal)
REALCE = {
    "natural": (("red", 0.01, 0.20), ("green", 0.02, 0.17), ("blue", 0.01, 0.13)),
    "falsa": (("swir16", 0.03, 0.38), ("nir08", 0.05, 0.42), ("red", 0.01, 0.20)),
}


@dataclass
class Grade:
    """Janela do imóvel em Web Mercator, para a imagem encaixar no mapa sem distorção."""
    x0: float
    y1: float
    res: float
    largura: int
    altura: int

    @property
    def cantos(self) -> list[list[float]]:
        """Noroeste, nordeste, sudeste, sudoeste, em longitude e latitude (ordem do MapLibre)."""
        x1, y0 = self.x0 + self.res * self.largura, self.y1 - self.res * self.altura
        return [[round(v, 7) for v in _lonlat(x, y)] for x, y in
                ((self.x0, self.y1), (x1, self.y1), (x1, y0), (self.x0, y0))]

    def afim(self):
        from rasterio.transform import Affine

        return Affine(self.res, 0, self.x0, 0, -self.res, self.y1)


@dataclass
class Imagens:
    registro: RegistroFonte
    dados: dict | None = None  # o que vai para o resultado.json
    arquivos: dict[str, bytes] = field(default_factory=dict)  # nome -> conteúdo, gravados em imagens/


def _merc(c: np.ndarray) -> np.ndarray:
    lon, lat = np.radians(c[:, 0]), np.radians(c[:, 1])
    return np.column_stack([RAIO * lon, RAIO * np.log(np.tan(math.pi / 4 + lat / 2))])


def _lonlat(x: float, y: float) -> tuple[float, float]:
    return math.degrees(x / RAIO), math.degrees(2 * math.atan(math.exp(y / RAIO)) - math.pi / 2)


def para_mercator(g: BaseGeometry) -> BaseGeometry:
    return transform(g, _merc)


def grade_de(imovel: BaseGeometry) -> Grade:
    esc = 1 / math.cos(math.radians(imovel.centroid.y))  # metros de Mercator por metro no terreno
    x0, y0, x1, y1 = para_mercator(imovel).bounds
    margem = max(0.12 * max(x1 - x0, y1 - y0), 300 * esc)
    x0, y0, x1, y1 = x0 - margem, y0 - margem, x1 + margem, y1 + margem
    res = max(30 * esc, max(x1 - x0, y1 - y0) / 1600)
    return Grade(x0, y1, res, math.ceil((x1 - x0) / res), math.ceil((y1 - y0) / res))


# ----------------------------------------------------------------- leitura das cenas


def pixels_validos(qa: np.ndarray, radsat: np.ndarray, azul: np.ndarray) -> np.ndarray:
    """Sem nuvem, sombra, cirrus, neve, saturação, névoa ou falha, com 1 pixel de folga em volta."""
    from scipy.ndimage import binary_dilation

    qa = qa.astype(np.uint16)
    ruim = (qa == 0) | ((qa & 0b111111) != 0) | (radsat != 0)
    ruim |= (azul < 7273) | (azul > 43636) | (_reflectancia(azul) > AZUL_MAX)
    return ~binary_dilation(ruim, iterations=1)


def _reflectancia(dn: np.ndarray) -> np.ndarray:
    return dn.astype(np.float32) * 0.0000275 - 0.2  # Landsat Collection 2, nível 2


def _ler(href: str, g: Grade) -> np.ndarray:
    import rasterio
    from rasterio.vrt import WarpedVRT

    with (rasterio.Env(GDAL_HTTP_TIMEOUT="25", GDAL_HTTP_CONNECTTIMEOUT="10", GDAL_HTTP_MAX_RETRY="1",
                       GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif"),
          rasterio.open(href) as src,
          WarpedVRT(src, crs="EPSG:3857", transform=g.afim(), width=g.largura, height=g.altura,
                    src_nodata=0, nodata=0) as v):
        return v.read(1)


def _avaliar(item: dict, g: Grade) -> dict | None:
    """Máscara de pixels válidos de uma cena; None se a leitura falhou."""
    a = item["assets"]
    try:
        azul = _ler(a["blue"]["href"], g)
        valido = pixels_validos(_ler(a["qa_pixel"]["href"], g), _ler(a["qa_radsat"]["href"], g), azul)
    except Exception as e:  # uma cena ilegível não derruba as outras
        log.warning("cena %s não lida: %s", item["id"], e)
        return None
    return {"id": item["id"], "data": _data(item), "assets": a, "valido": valido, "azul": azul}


def _data(item: dict) -> date:
    return date.fromisoformat(item["properties"]["datetime"][:10])


def _buscar(bbox, ini: date, fim: date, plataformas: tuple[str, ...]) -> list[dict]:
    corpo, _ = buscar_json(ENDPOINTS["inpe_stac"], {
        "collections": "landsat-2", "bbox": ",".join(f"{v:.6f}" for v in bbox), "limit": 500,
        "datetime": f"{ini.isoformat()}T00:00:00Z/{fim.isoformat()}T23:59:59Z",
    }, familia="imagens")
    exigidas = {*BANDAS, "qa_pixel", "qa_radsat"}
    # A data é conferida de novo aqui: a regra do marco não pode depender do filtro do servidor.
    return [i for i in corpo.get("features", [])
            if i["id"][:4] in plataformas and exigidas <= set(i["assets"]) and ini <= _data(i) <= fim
            and (i["properties"].get("eo:cloud_cover") or 0) <= NUVEM_MAX]


# ----------------------------------------------------------------- escolha e composição


def _fora_da_epoca(d: date) -> float:
    """0 em 22 de julho, 1 em janeiro. Na seca o pasto amarela e se separa da mata; na chuva se confundem."""
    dias = abs(d.timetuple().tm_yday - MARCO.timetuple().tm_yday)
    return min(dias, 365 - dias) / 182


def penalidade_marco(d: date) -> float:
    return 0.4 * (MARCO - d).days / 365 + 0.25 * _fora_da_epoca(d)


def penalidade_atual(d: date, hoje: date) -> float:
    return 0.15 * (hoje - d).days / 365 + 0.25 * _fora_da_epoca(d)


def escolher(cenas: list[dict], dentro: np.ndarray, penalidade) -> tuple[list[dict], np.ndarray]:
    """Ordem de uso das cenas e, por pixel, qual delas o preenche (0 = sem dado, 1 = principal...)."""
    origem = np.zeros(dentro.shape, dtype=np.uint8)
    usadas: list[dict] = []
    restam = list(cenas)
    while restam and len(usadas) < MAX_CENAS and not origem.all():
        falta = origem == 0
        no_imovel = falta & dentro
        n_im, n_jan = max(no_imovel.sum(), 1), falta.sum()

        def ganho(c, falta=falta, no_imovel=no_imovel, n_im=n_im, n_jan=n_jan):
            return 0.7 * (c["valido"] & no_imovel).sum() / n_im + 0.3 * (c["valido"] & falta).sum() / n_jan

        melhor = max(restam, key=lambda c: ganho(c) - penalidade(c["data"]))
        restam.remove(melhor)
        novos = melhor["valido"] & falta
        if novos.sum() < max(1, 0.002 * dentro.size):
            continue
        usadas.append(melhor)
        origem[novos] = len(usadas)
    return usadas, origem


def compor(itens: list[dict], g: Grade, dentro: np.ndarray, penalidade) -> dict | None:
    """Composição (bandas x linhas x colunas, reflectância) com as cenas usadas e a parte de cada uma."""
    t0 = time.monotonic()
    itens = sorted(itens, key=lambda i: penalidade(_data(i)))
    cenas, falhas, usadas, origem = [], 0, [], np.zeros(dentro.shape, dtype=np.uint8)
    with ThreadPoolExecutor(8) as ex:
        for k in range(0, min(len(itens), LOTE * MAX_LOTES), LOTE):
            if k and time.monotonic() - t0 > PRAZO_S:
                falhas += 1  # busca incompleta: não guardar em cache
                break
            lidas = list(ex.map(lambda i: _avaliar(i, g), itens[k:k + LOTE]))
            falhas += sum(c is None for c in lidas)
            cenas += [c for c in lidas if c is not None and c["valido"].any()]
            usadas, origem = escolher(cenas, dentro, penalidade)
            if (origem[dentro] > 0).mean() >= 0.995 and (origem > 0).mean() >= 0.98:
                break
        if not cenas and falhas:
            raise ConnectionError(f"{falhas} cenas encontradas, nenhuma pôde ser lida")
        if not usadas:
            return None
        pares = [(c, b) for c in usadas for b in BANDAS[1:]]
        lidos = dict(zip([(c["id"], b) for c, b in pares],
                         ex.map(lambda p: _ler(p[0]["assets"][p[1]]["href"], g), pares), strict=True))
    pilha = np.full((len(BANDAS), *dentro.shape), np.nan, dtype=np.float32)
    for n, c in enumerate(usadas, 1):
        for i, b in enumerate(BANDAS):
            dn = c["azul"] if b == "blue" else lidos[c["id"], b]
            m = (origem == n) & (dn > 0)
            pilha[i][m] = _reflectancia(dn)[m]
    return {
        "pilha": pilha,
        "completo": falhas == 0,
        "cenas": [{"id": c["id"], "sensor": SENSOR[c["id"][:4]], "data": c["data"].isoformat(),
                   "pct_imovel": round(100 * float((origem[dentro] == n).mean()), 1)}
                  for n, c in enumerate(usadas, 1)],
        "cobertura_pct": round(100 * float((origem[dentro] > 0).mean()), 1),
    }


def _com_cache(chave: str, validade_dias: float, montar) -> dict | None:
    pasta = CACHE / "imagens"
    pasta.mkdir(parents=True, exist_ok=True)
    arq = pasta / f"{hashlib.sha1(chave.encode()).hexdigest()}.npz"
    if arq.exists() and time.time() - arq.stat().st_mtime < validade_dias * 86400:
        try:
            with np.load(arq) as z:
                return {"pilha": z["pilha"], **json.loads(str(z["meta"]))}
        except Exception:  # arquivo truncado: refaz
            arq.unlink(missing_ok=True)
    r = montar()
    if r and r["completo"]:
        np.savez_compressed(arq, pilha=r["pilha"],
                            meta=json.dumps({k: v for k, v in r.items() if k != "pilha"}))
    return r


# ----------------------------------------------------------------- saída


def _rgba(pilha: np.ndarray, realce: str) -> np.ndarray:
    canais = []
    for banda, lo, hi in REALCE[realce]:
        v = np.clip((pilha[BANDAS.index(banda)] - lo) / (hi - lo), 0, 1) ** 0.8
        canais.append(np.nan_to_num(v * 255).astype(np.uint8))
    alfa = np.isfinite(pilha).all(axis=0)
    return np.stack([*canais, np.where(alfa, 255, 0).astype(np.uint8)])


def _gravar(rgba: np.ndarray, driver: str, **perfil) -> bytes:
    import warnings

    from rasterio.errors import NotGeoreferencedWarning
    from rasterio.io import MemoryFile

    with warnings.catch_warnings(), MemoryFile() as mem:
        warnings.simplefilter("ignore", NotGeoreferencedWarning)  # PNG não leva coordenada; o GeoTIFF leva
        with mem.open(driver=driver, count=4, dtype="uint8", height=rgba.shape[1], width=rgba.shape[2],
                      **perfil) as d:
            d.write(rgba)
        return bytes(mem.getbuffer())


def consultar(imovel: BaseGeometry, hoje: date | None = None) -> Imagens:
    from rasterio.features import geometry_mask

    hoje = hoje or datetime.now(UTC).date()
    reg = RegistroFonte(
        id="landsat_inpe", titulo="Landsat 5, 7, 8 e 9 (imagem de 2008 e atual)",
        orgao="USGS/NASA, catálogo do INPE", url=ENDPOINTS["inpe_stac"], escala="30 m",
        observacao="Evidência visual para o analista; não entra no cálculo de áreas.",
    )
    out = Imagens(registro=reg)
    g = grade_de(imovel)
    dentro = ~geometry_mask([para_mercator(imovel).__geo_interface__], out_shape=(g.altura, g.largura),
                            transform=g.afim(), all_touched=True)
    (oeste, norte), _, (leste, sul), _ = g.cantos
    bbox = (oeste, sul, leste, norte)
    base = hashlib.sha1(imovel.wkb).hexdigest()
    pedidos = {
        "marco": (INICIO_MARCO, MARCO, ("LT05", "LE07"), penalidade_marco, "2008", 3650),
        "atual": (hoje - timedelta(days=365), hoje, ("LC08", "LC09"),
                  lambda d: penalidade_atual(d, hoje), "atual", VALIDADE_CACHE["imagens"]),
    }

    def uma(chave):
        ini, fim, plataformas, pen, _, validade = pedidos[chave]
        return _com_cache(f"v1|{chave}|{base}", validade,
                          lambda: compor(_buscar(bbox, ini, fim, plataformas), g, dentro, pen))

    prontas, erros = {}, []
    with ThreadPoolExecutor(2) as ex:
        for chave, f in [(c, ex.submit(uma, c)) for c in pedidos]:
            try:
                prontas[chave] = f.result()
            except Exception as e:
                log.warning("imagem %s não montada: %s", chave, e)
                erros.append(f"imagem {'de 2008' if chave == 'marco' else 'atual'}: {str(e)[:150]}")
    reg.consultado_em = datetime.now(UTC).isoformat(timespec="seconds")
    dados: dict = {"cantos": g.cantos, "resolucao_m": 30}
    for chave, r in prontas.items():
        if not r or r["cobertura_pct"] < 30:  # pedaços soltos confundem mais do que ajudam
            erros.append(f"sem imagem {'até 22/07/2008' if chave == 'marco' else 'atual'} aproveitável sobre o imóvel")
            continue
        nome = pedidos[chave][4]
        arqs = {}
        for realce in REALCE:
            rgba = _rgba(r["pilha"], realce)
            arqs[realce] = f"landsat_{nome}_{realce}.png"
            out.arquivos[arqs[realce]] = _gravar(rgba, "PNG")
            out.arquivos[f"landsat_{nome}_{realce}.tif"] = _gravar(
                rgba, "GTiff", crs="EPSG:3857", transform=g.afim(), compress="deflate", photometric="RGB")
        dados[chave] = {"cenas": r["cenas"], "cobertura_pct": r["cobertura_pct"], "arquivos": arqs}
        dados[chave]["descricao"] = descrever(dados[chave])  # a tela e a ficha usam o mesmo texto
    if "marco" in dados or "atual" in dados:
        out.dados = dados
        reg.feicoes = sum(len(dados[c]["cenas"]) for c in pedidos if c in dados)
    if erros:
        reg.status = "ok" if out.dados else ("indisponivel" if len(prontas) < len(pedidos) else "sem_cobertura")
        reg.observacao = "; ".join(erros)
    return out


def _dia(iso: str) -> str:
    a, m, d = iso.split("-")
    return f"{d}/{m}/{a}"


def descrever(img: dict) -> str:
    """'Landsat 7 de 24/05/2008 (81% do imóvel), completada com 27/08/2007 (19%)'."""
    p, *resto = img["cenas"]
    txt = f"{p['sensor']} de {_dia(p['data'])}"
    if resto:
        def pct(c):
            return "menos de 1%" if c["pct_imovel"] < 1 else f"{c['pct_imovel']:.0f}%"
        dentro = [c for c in resto if c["pct_imovel"] > 0]
        if dentro:
            txt += f" ({pct(p)} do imóvel), completada com " + ", ".join(
                f"{c['sensor']} de {_dia(c['data'])} ({pct(c)})" for c in dentro)
    if img["cobertura_pct"] < 99.5:
        txt += f"; {100 - img['cobertura_pct']:.0f}% do imóvel sem imagem limpa"
    return txt
