"""Orquestra o pré-cadastro: consulta as fontes, aplica o Código Florestal e monta o resultado."""
from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime

from shapely.geometry import MultiLineString, Point
from shapely.geometry.base import BaseGeometry

from . import __version__, geo
from .entrada import Entrada
from .fontes import RegistroFonte, ibge, imagens, prodes, relevo, restricoes, sicar
from .motor import app as m_app
from .motor import cobertura as m_cob
from .motor import hidro as m_hidro
from .motor import regras
from .motor import reserva as m_rl
from .motor import servidao as m_serv
from .motor.camadas import Camada, nova

Progresso = Callable[[str, float], None]


@dataclass
class Resultado:
    id: str
    entrada: Entrada
    parametros: dict
    camadas: dict[str, Camada] = field(default_factory=dict)
    dados: dict = field(default_factory=dict)
    imagens: dict[str, bytes] = field(default_factory=dict)  # Landsat do marco e atual, gravadas em imagens/


def _nada(msg: str, frac: float) -> None:  # progresso padrão
    pass


def gerar(entrada: Entrada, parametros: dict | None = None, progresso: Progresso = _nada, id_: str | None = None) -> Resultado:
    t0 = time.perf_counter()
    par = {"area_2008_ha": None, "servidao_confirmada_ha": 0.0, "permitir_art15": True, **(parametros or {})}
    res = Resultado(id=id_ or uuid.uuid4().hex[:12], entrada=entrada, parametros=par)
    imovel = entrada.geom
    proj = geo.Projetor.para(imovel)
    area = geo.area_ha(imovel)
    area_busca = geo.buffer_m(imovel, 600, proj)
    fontes: list[RegistroFonte] = []
    avisos = list(entrada.avisos)

    progresso("Identificando município, bioma e Amazônia Legal", 0.05)
    with ThreadPoolExecutor(max_workers=7) as ex:
        f_bio = ex.submit(ibge.biomas, imovel)
        f_amz = ex.submit(ibge.amazonia_legal, imovel)
        f_mun = ex.submit(ibge.municipios, imovel)
        f_rel = ex.submit(relevo.consultar, imovel, proj)
        f_hid = ex.submit(ibge.hidrografia, area_busca)
        f_inf = ex.submit(ibge.infraestrutura, imovel)
        f_emb = ex.submit(restricoes.embargos_ibama, imovel)
        f_img = ex.submit(imagens.consultar, imovel)

        biomas, r = f_bio.result()
        fontes.append(r)
        amz, r = f_amz.result()
        fontes.append(r)
        nomes_biomas = [b["nome"] for b in biomas]
        progresso("Consultando PRODES, terras indígenas e unidades de conservação", 0.2)
        f_prodes = {b: ex.submit(prodes.consultar, b, area_busca, proj) for b in nomes_biomas}
        f_ti = ex.submit(restricoes.terras_indigenas, imovel, nomes_biomas)
        f_uc = ex.submit(restricoes.unidades_conservacao, imovel, nomes_biomas)

        municipios, r = f_mun.result()
        fontes.append(r)
        attrs = entrada.atributos_sicar or {}
        uf = attrs.get("uf") or (municipios[0]["uf"] if municipios else None)
        cod_ibge = attrs.get("cod_municipio_ibge") or (municipios[0]["cod_ibge"] if municipios else None)
        progresso("Buscando imóveis vizinhos no SICAR e o módulo fiscal", 0.35)
        f_viz = ex.submit(sicar.vizinhos, imovel, uf, entrada.cod_imovel) if uf else None
        f_mf = ex.submit(sicar.modulo_fiscal, cod_ibge, uf) if (cod_ibge and uf) else None

        # As consultas correm em paralelo; a mensagem acompanha a que ainda está sendo esperada.
        progresso("Lendo o relevo (Copernicus 30 m)", 0.4)
        rel = f_rel.result()
        fontes.append(rel.registro)
        progresso("Lendo a hidrografia e a infraestrutura do IBGE", 0.44)
        hid = f_hid.result()
        fontes.extend(hid.registros)
        infra, r = f_inf.result()
        fontes.append(r)
        progresso("Consultando embargos do Ibama, terras indígenas e unidades de conservação", 0.48)
        embargos, r = f_emb.result()
        fontes.append(r)
        tis, r = f_ti.result()
        fontes.append(r)
        ucs, r = f_uc.result()
        fontes.append(r)
        progresso("Lendo o desmatamento do PRODES (INPE)", 0.52)
        prods = {}
        for b, f in f_prodes.items():
            prods[b] = f.result()
            fontes.append(prods[b].registro)
        progresso("Buscando imóveis vizinhos e o módulo fiscal no SICAR", 0.56)
        if f_viz:
            viz, r = f_viz.result()
            fontes.append(r)
        else:
            viz = []
            fontes.append(sicar.registro("nao_consultada", obs="UF não identificada"))
        mf_ha, mf_obs = f_mf.result() if f_mf else (None, "município não identificado")
        progresso("Montando as imagens de satélite de 2008 e atual (INPE)", 0.58)
        img = f_img.result()
        fontes.append(img.registro)
        res.imagens = img.arquivos

    # módulo fiscal: no código do CAR, vem do próprio imóvel
    if attrs.get("modulos_fiscais") and attrs.get("area_declarada_ha"):
        mf_ha = round(attrs["area_declarada_ha"] / attrs["modulos_fiscais"])
        mf_obs = "razão área / módulos fiscais do próprio imóvel no SICAR"
    area_2008 = par["area_2008_ha"] or area
    n_mf_2008 = area_2008 / mf_ha if mf_ha else None
    n_mf = area / mf_ha if mf_ha else None
    if not mf_ha:
        avisos.append("Módulo fiscal não identificado: faixas de recomposição calculadas como imóvel acima de 4 MF.")
    mf_calc = n_mf_2008 if n_mf_2008 is not None else 99.0

    progresso("Classificando hidrografia e nascentes", 0.6)
    hidro = m_hidro.classificar(hid, imovel, area_busca, nomes_biomas, proj, rel)
    avisos.extend(hidro.avisos)

    progresso("Separando vegetação nativa, área consolidada e uso após 2008", 0.68)
    prod_unico = _juntar_prodes(prods, imovel)
    cob = m_cob.classificar(imovel, hidro.agua, prod_unico, proj)

    progresso("Calculando APP e recomposição", 0.76)
    linhas = MultiLineString([ln for g, _ in hid.drenagem for ln in m_hidro._linhas(g)]) if hid.drenagem else geo.VAZIO
    rapp = m_app.calcular(hidro, rel, imovel, proj, mf_calc, cob.consolidada, cob.antropizada_pos_2008,
                          cob.remanescente, linhas)

    serv = m_serv.sugerir(infra, imovel, proj)

    progresso("Propondo a Reserva Legal", 0.85)
    rl = m_rl.calcular(imovel, biomas, amz, cob, rapp, mf_calc, proj,
                       servidao_ha=float(par["servidao_confirmada_ha"] or 0), permitir_art15=par["permitir_art15"])

    progresso("Montando camadas e lista do analista", 0.93)
    _camadas(res, imovel, cob, hidro, rel, rapp, rl, serv, viz, tis, ucs, embargos, prod_unico, biomas, proj)

    eventos = prod_unico.eventos_pos_2008 if prod_unico else []
    municipio = municipios[0] if municipios else {}
    res.dados = {
        "id": res.id,
        "versao": __version__,
        "regras": regras()["versao"],
        "gerado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "segundos": None,
        "entrada": {
            "origem": entrada.origem,
            "arquivo": entrada.nome_arquivo,
            "cod_imovel": entrada.cod_imovel,
            "atributos_sicar": {k: v for k, v in attrs.items() if k != "consultado_em"},
        },
        "parametros": par,
        "imovel": {
            "area_ha": round(area, 4),
            "perimetro_m": round(geo.perimetro_m(imovel), 1),
            "partes": len(geo.poligonos(imovel)),
            "centroide": [round(imovel.centroid.x, 6), round(imovel.centroid.y, 6)],
            "bbox": [round(v, 6) for v in imovel.bounds],
            "municipio": municipio.get("nome") or attrs.get("municipio"),
            "cod_ibge": municipio.get("cod_ibge") or cod_ibge,
            "uf": uf,
            "municipios": municipios,
            "modulo_fiscal_ha": mf_ha,
            "modulo_fiscal_fonte": mf_obs,
            "modulos_fiscais": round(n_mf, 4) if n_mf else None,
            "area_2008_ha": round(area_2008, 4),
            "modulos_fiscais_2008": round(n_mf_2008, 4) if n_mf_2008 else None,
            "faixa_tamanho": _porte(n_mf_2008),
            "biomas": [{k: v for k, v in b.items() if k != "geom"} for b in biomas],
            "amazonia_legal": {"dentro": amz.get("dentro"), "pct": amz.get("pct")},
            "utm_epsg": proj.epsg,
            "costeiro": hidro.costeiro,
            "escala_hidrografia": hidro.escala,
        },
        "relevo": {
            "ok": rel.ok,
            "altitude_min_m": _r(rel.alt_min),
            "altitude_max_m": _r(rel.alt_max),
            "amplitude_entorno_m": _r(rel.amplitude_entorno),
            "declividade_max_graus": _r(rel.decl_max),
            "pct_area_acima_25_graus": rel.pct_area_acima_25,
        },
        "imagens": img.dados,
        "cobertura_classificada": cob.classificada,
        "app": {
            "por_tipo_ha": {m_app.TITULO_APP[k]: round(geo.area_ha(g), 4) for k, g in rapp.por_tipo.items()},
            "total_ha": round(geo.area_ha(rapp.total), 4),
            "vegetada_ha": round(geo.area_ha(rapp.vegetada), 4),
            "consolidada_em_app_ha": round(geo.area_ha(rapp.consolidada_em_app), 4),
            "recompor_61a_ha": round(geo.area_ha(rapp.recompor_61a), 4),
            "recompor_pos_2008_ha": round(geo.area_ha(rapp.recompor_pos_2008), 4),
            "teto_61b_ha": rapp.teto_61b_ha,
            "dispensadas": rapp.dispensadas,
            "notas": rapp.notas,
        },
        # Feições exportadas (já recortadas no alcance da APP), não as do entorno inteiro.
        "hidrografia": {k: len(res.camadas[k].feicoes) for k in hidro.por_tipo if k in res.camadas},
        "reserva_legal": {k: v for k, v in rl.__dict__.items() if k not in ("rl_proposta", "rl_recompor")},
        "sobreposicoes": {
            "car": [_sem_geom(v) for v in viz],
            "terras_indigenas": [_sem_geom(v) for v in tis],
            "unidades_conservacao": [_sem_geom(v) for v in ucs],
            "embargos_ibama": [_sem_geom(v) for v in embargos],
            "prodes_pos_2008": [
                {**_sem_geom(e), "area_no_imovel_ha": round(geo.area_ha(geo.inter(imovel, e["geom"])), 4)}
                for e in eventos if geo.area_ha(geo.inter(imovel, e["geom"])) > 0.0001
            ],
        },
        "servidao_sugerida": [p for _, p in serv],
        "fontes": [f.dict() for f in fontes if f is not None],
        "avisos": avisos,
    }
    res.dados["quadro_areas"] = quadro_areas(res)
    from .cadastro import montar as montar_cadastro
    from .pendencias import montar as montar_pendencias

    res.dados["pendencias"] = montar_pendencias(res)
    res.dados["cadastro"] = montar_cadastro(res)
    from . import validacao

    res.dados["pre_analise"] = validacao.pre_analise(res)
    if par.get("analise_cod"):
        progresso("Cruzando com o que está declarado no SICAR", 0.96)
        res.dados["analise"] = validacao.executar(res, par["analise_cod"])
    res.dados["segundos"] = round(time.perf_counter() - t0, 1)
    progresso("Pronto", 1.0)
    return res


def _r(v, n=1):
    return round(v, n) if v is not None else None


def _sem_geom(d: dict) -> dict:
    return {k: v for k, v in d.items() if k not in ("geometria", "geom")}


def _porte(n_mf: float | None) -> str | None:
    if n_mf is None:
        return None
    if n_mf <= 1:
        return "até 1 módulo fiscal"
    if n_mf <= 2:
        return "de 1 a 2 módulos fiscais"
    if n_mf <= 4:
        return "de 2 a 4 módulos fiscais (pequena propriedade, se familiar)"
    if n_mf <= 10:
        return "de 4 a 10 módulos fiscais"
    if n_mf <= 15:
        return "de 10 a 15 módulos fiscais"
    return "acima de 15 módulos fiscais"


def _juntar_prodes(prods: dict, imovel: BaseGeometry) -> prodes.Prodes | None:
    """Imóvel em dois biomas: usa a cobertura de cada bioma só dentro dele."""
    validos = [p for p in prods.values() if p.registro and p.registro.status == "ok"]
    if not validos:
        return next(iter(prods.values()), None)
    if len(validos) == 1:
        return validos[0]
    out = prodes.Prodes(bioma=" + ".join(p.bioma for p in validos), registro=validos[0].registro)
    out.ate_2008 = geo.uniao([p.ate_2008 for p in validos])
    out.pos_2008 = geo.uniao([p.pos_2008 for p in validos])
    out.agua = geo.uniao([p.agua for p in validos])
    out.nao_floresta = geo.uniao([p.nao_floresta for p in validos])
    out.eventos_pos_2008 = [e for p in validos for e in p.eventos_pos_2008]
    return out


def _camadas(res, imovel, cob, hidro, rel, rapp, rl, serv, viz, tis, ucs, embargos, prod, biomas, proj):
    C = res.camadas
    attrs_imovel = {"area_ha": round(geo.area_ha(imovel), 4), "cod_imovel": res.entrada.cod_imovel or ""}
    C["area_imovel"] = nova("area_imovel", [(imovel, attrs_imovel)])
    sede = res.parametros.get("sede")
    if sede:
        C["sede"] = nova("sede", [(Point(sede), {"descricao": "sede informada pelo analista"})], status="automatico")
    else:
        C["sede"] = nova("sede", [(imovel.representative_point(), {"descricao": "ponto de referência provisório"})],
                         nota="Ponto interno provisório: marque a sede real no mapa.")

    def pol(id_, g, props=None, **kw):
        if g is not None and not g.is_empty:
            C[id_] = nova(id_, [(g, {"area_ha": round(geo.area_ha(g), 4), **(props or {})})], **kw)

    if cob.classificada:
        pol("remanescente", cob.remanescente, {"fonte": "PRODES (complemento do desmatamento)"})
        pol("consolidada", cob.consolidada, {"fonte": "PRODES: desmatamento até o ano 2008"})
        pol("antropizada_pos_2008", cob.antropizada_pos_2008, {"fonte": "PRODES: desmatamento a partir de 2009"})
    if serv:
        C["servidao"] = nova("servidao", serv)
    # Feição de água fora do imóvel só interessa até onde a APP dela alcança o imóvel: o trecho
    # além dessa distância não gera APP dentro do limite. Recortar ali não muda a APP calculada
    # e evita importar no SICAR quilômetros de rio do vizinho.
    alcance = _alcance_app()
    zonas: dict[float, BaseGeometry] = {}
    for tipo in ("curso_ate_10m", "curso_ate_10m_pol", "curso_10_50m", "curso_50_200m", "curso_200_600m",
                 "curso_acima_600m", "nascente", "lago_natural", "reservatorio", "vereda", "manguezal",
                 "restinga", "banhado"):
        fs = []
        dist = alcance.get(tipo, 0) + 10
        zona = zonas.setdefault(dist, geo.buffer_m(imovel, dist, proj))
        for g, p in hidro.por_tipo.get(tipo, []):
            if g.geom_type == "Point":
                if zona.contains(g):
                    fs.append((g, p))
                continue
            r = geo.valida(g).intersection(zona)
            r = r if g.geom_type.endswith("Polygon") else _so_linhas(r)
            if r is not None and not r.is_empty:
                fs.append((geo.so_poligonal(r) if g.geom_type.endswith("Polygon") else r, p))
        if fs:
            C[tipo] = nova(tipo, fs, nota="Recortado no limite do imóvel mais a faixa de APP da feição." if tipo != "nascente" else "")
    if rel.ok:
        pol("declividade_45", rel.decl_45, {"fonte": "Copernicus DEM 30 m"})
        pol("altitude_1800", rel.alt_1800, {"fonte": "Copernicus DEM 30 m"})
        pol("uso_restrito_25_45", rel.decl_25_45, {"fonte": "Copernicus DEM 30 m"})
    if any(b["nome"] == "Pantanal" for b in biomas):
        pant = geo.uniao([b["geom"] for b in biomas if b["nome"] == "Pantanal"])
        pol("uso_restrito_pantanal", pant, {"fonte": "IBGE biomas (limite do Pantanal, aproximação da planície)"})
    pol("rl_proposta", rl.rl_proposta, {"situacao": rl.situacao[:250]})
    pol("rl_recompor", rl.rl_recompor)
    pol("app_total", rapp.total)
    pol("app_vegetada", rapp.vegetada)
    pol("app_recompor", rapp.recompor_61a, {"base_legal": "art. 61-A"})
    pol("app_recompor_pos_2008", rapp.recompor_pos_2008)
    pol("agua", cob.agua)
    for id_, lista, rot in (("sobrep_car", viz, "cod_imovel"), ("sobrep_ti", tis, "nome"), ("sobrep_uc", ucs, "nome"),
                            ("embargo", embargos, "termo")):
        fs = [(d["geometria"], {"rotulo": d.get(rot), "area_ha": d["area_sobreposta_ha"]}) for d in lista
              if not d["geometria"].is_empty]
        if fs:
            C[id_] = nova(id_, fs)
    if prod and prod.eventos_pos_2008:
        fs = []
        for e in prod.eventos_pos_2008:
            g = geo.inter(imovel, e["geom"])
            if not g.is_empty:
                fs.append((g, {"ano_prodes": e["ano_prodes"], "data_imagem": e["data_imagem"],
                               "area_ha": round(geo.area_ha(g), 4)}))
        if fs:
            C["desmate_pos_2008"] = nova("desmate_pos_2008", fs)


def _alcance_app() -> dict[str, float]:
    """Maior faixa de APP de cada tipo de feição de água, em metros (regras do art. 4º)."""
    a = regras()["app"]
    out = {f["feicao"]: float(f["faixa_m"]) for f in a["cursos_dagua"]["faixas"]}
    out["curso_ate_10m_pol"] = out["curso_ate_10m"]
    out["nascente"] = float(a["nascentes"]["raio_m"])
    out["lago_natural"] = float(a["lagos_naturais"]["faixa_acima_limite_m"])
    out["reservatorio"] = float(a["reservatorios"]["faixa_padrao_m"])
    out["vereda"] = float(a["veredas"]["faixa_m"])
    return out


def _so_linhas(g: BaseGeometry) -> BaseGeometry | None:
    partes = [x for x in (g.geoms if hasattr(g, "geoms") else [g]) if x.geom_type in ("LineString", "MultiLineString")]
    if not partes:
        return None
    linhas = [ln for x in partes for ln in (x.geoms if x.geom_type == "MultiLineString" else [x])]
    return linhas[0] if len(linhas) == 1 else MultiLineString(linhas)


def quadro_areas(res: Resultado) -> list[dict]:
    d = res.dados
    rl = d["reserva_legal"]
    ap = d["app"]
    C = res.camadas

    def a(id_):
        return round(C[id_].area_ha, 4) if id_ in C else 0.0

    area = d["imovel"]["area_ha"]
    serv_conf = float(res.parametros.get("servidao_confirmada_ha") or 0)
    servidao = (("Servidão administrativa (confirmada, deduzida da base)", round(serv_conf, 4), "Imóvel") if serv_conf
                else ("Servidão administrativa (sugerida, não deduzida)", a("servidao"), "Imóvel"))
    linhas = [
        ("Área total do imóvel", area, "Imóvel"),
        servidao,
        ("Área líquida (base da RL)", rl["base_calculo_ha"], "Imóvel"),
        ("Corpo d'água", a("agua"), "Cobertura"),
        ("Remanescente de vegetação nativa", a("remanescente"), "Cobertura"),
        ("Área rural consolidada", a("consolidada"), "Cobertura"),
        ("Área antropizada após 22/07/2008", a("antropizada_pos_2008"), "Cobertura"),
        ("APP total", ap["total_ha"], "APP"),
        ("APP com vegetação nativa", ap["vegetada_ha"], "APP"),
        ("APP em área consolidada", ap["consolidada_em_app_ha"], "APP"),
        ("APP a recompor (faixa do art. 61-A)", ap["recompor_61a_ha"], "APP"),
        ("APP a recompor integralmente (uso após 2008)", ap["recompor_pos_2008_ha"], "APP"),
        ("Uso restrito (declividade 25° a 45°)", a("uso_restrito_25_45"), "Uso restrito"),
        (f"Reserva Legal mínima ({rl['percentual']:.0f}%)", rl["rl_minima_ha"], "Reserva Legal"),
        ("Remanescente fora de APP", rl["remanescente_fora_app_ha"], "Reserva Legal"),
        ("Reserva Legal proposta", rl["rl_proposta_ha"], "Reserva Legal"),
        *([("APP computada na RL (art. 15)", rl.get("app_computavel_ha"), "Reserva Legal")] if rl.get("usa_art15") else []),
        ("Excedente de vegetação nativa", rl["excedente_ha"], "Reserva Legal"),
        ("Déficit de Reserva Legal", rl["deficit_final_ha"], "Reserva Legal"),
    ]
    return [{"item": n, "area_ha": round(v or 0, 4), "pct": round(100 * (v or 0) / area, 2) if area else None,
             "grupo": g} for n, v, g in linhas]
