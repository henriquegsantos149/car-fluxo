"""PRODES (INPE/TerraBrasilis): o que foi desmatado até 22/07/2008 e depois.

- Desmatamento acumulado (até 2000, ou até 2007 na Amazônia): pedido por WMS e
  vetorizado aqui, porque as feições originais têm milhares de km².
- Desmatamento anual e resíduo: pedidos por WFS, com ano e data da imagem.

O ano PRODES vai de agosto a julho (ano 2008 = ago/2007 a jul/2008), por isso
"ano <= 2008" aproxima bem o marco de 22/07/2008 do Código Florestal.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from shapely.geometry.base import BaseGeometry

from .. import geo
from ..config import ENDPOINTS
from ..rede import FonteIndisponivel
from . import RegistroFonte, ogc

TB = ENDPOINTS["terrabrasilis"]

BIOMAS = {
    "Amazônia": ("prodes-legal-amz", "accumulated_deforestation_2007", 2007),
    "Cerrado": ("prodes-cerrado-nb", "accumulated_deforestation_2000", 2000),
    "Mata Atlântica": ("prodes-mata-atlantica-nb", "accumulated_deforestation_2000", 2000),
    "Caatinga": ("prodes-caatinga-nb", "accumulated_deforestation_2000", 2000),
    "Pampa": ("prodes-pampa-nb", "accumulated_deforestation_2000", 2000),
    "Pantanal": ("prodes-pantanal-nb", "accumulated_deforestation_2000", 2000),
}
MARCO = 2008


@dataclass
class Prodes:
    bioma: str
    ate_2008: BaseGeometry = geo.VAZIO
    pos_2008: BaseGeometry = geo.VAZIO
    agua: BaseGeometry = geo.VAZIO
    nao_floresta: BaseGeometry = geo.VAZIO  # só Amazônia: vegetação nativa não florestal
    eventos_pos_2008: list[dict] = field(default_factory=list)
    registro: RegistroFonte | None = None


def _res_m(bbox) -> float:
    x0, y0, x1, y1 = bbox
    lado_km = max(x1 - x0, y1 - y0) * 111
    if lado_km < 6:
        return 5.0
    if lado_km < 25:
        return 10.0
    return 20.0


def _vetorizar(mascara, afim, proj: geo.Projetor, res: float) -> BaseGeometry:
    polis = ogc.mascara_para_poligonos(mascara, afim)
    if not polis:
        return geo.VAZIO
    u = geo.uniao(polis)
    # suaviza a escada dos pixels sem deslocar a borda mais que meio pixel
    um = proj.m(u).simplify(res * 0.6, preserve_topology=True)
    return geo.so_poligonal(geo.valida(proj.g(um)))


def consultar(bioma: str, area_busca: BaseGeometry, proj: geo.Projetor) -> Prodes:
    if bioma not in BIOMAS:
        reg = RegistroFonte(id="prodes", titulo="PRODES", orgao="INPE", url=TB, status="sem_cobertura",
                            observacao=f"bioma {bioma} sem PRODES mapeado")
        return Prodes(bioma, registro=reg)
    ws, acumulado, ano_acum = BIOMAS[bioma]
    url_wms, url_wfs = f"{TB}/{ws}/wms", f"{TB}/{ws}/ows"
    reg = RegistroFonte(
        id=f"prodes_{ws}",
        titulo=f"PRODES {bioma}: desmatamento acumulado até {ano_acum} e anual",
        orgao="INPE (TerraBrasilis)",
        url=f"{TB}/{ws}",
        escala="Landsat/Sentinel (30 m a 10 m); área mínima mapeada de 1 a 6,25 ha conforme o bioma",
    )
    out = Prodes(bioma, registro=reg)
    bbox = area_busca.bounds
    res = _res_m(bbox)
    try:
        m, afim, quando = ogc.wms_mascara(url_wms, f"{ws}:{acumulado}", bbox, res_m=res, familia="prodes")
        reg.consultado_em = quando
        acum = _vetorizar(m, afim, proj, res)

        anuais, _ = ogc.wfs(url_wfs, f"{ws}:yearly_deforestation", bbox=bbox, max_feicoes=20000, familia="prodes")
        residuos, _ = ogc.wfs(url_wfs, f"{ws}:residual", bbox=bbox, max_feicoes=20000, familia="prodes")
        ate, pos = [acum], []
        for g, p in anuais + residuos:
            if g is None or not g.intersects(area_busca):
                continue
            ano = _ano(p)
            if ano is None:
                continue
            if ano <= MARCO:
                ate.append(g)
            else:
                pos.append(g)
                out.eventos_pos_2008.append(
                    {
                        "ano_prodes": ano,
                        "data_imagem": p.get("image_date"),
                        "classe": p.get("main_class") or p.get("class_name"),
                        "residuo": (p.get("main_class") or "").upper().startswith("RESID"),
                        "satelite": p.get("satellite"),
                        "geom": geo.valida(g),
                    }
                )
        out.ate_2008 = geo.so_poligonal(geo.uniao(ate))
        out.pos_2008 = geo.menos(geo.so_poligonal(geo.uniao(pos)), out.ate_2008)

        m, afim, _ = ogc.wms_mascara(url_wms, f"{ws}:hydrography", bbox, res_m=res, familia="prodes")
        out.agua = _vetorizar(m, afim, proj, res)
        if bioma == "Amazônia":
            m, afim, _ = ogc.wms_mascara(url_wms, f"{ws}:no_forest", bbox, res_m=res, familia="prodes")
            out.nao_floresta = _vetorizar(m, afim, proj, res)
        reg.feicoes = len(anuais) + len(residuos)
    except FonteIndisponivel as e:
        reg.status, reg.observacao = "indisponivel", str(e)[:200]
    return out


def _ano(p: dict) -> int | None:
    for k in ("year", "ano"):
        v = p.get(k)
        if v not in (None, ""):
            try:
                return int(float(v))
            except ValueError:
                pass
    cls = str(p.get("class_name") or "")
    digitos = "".join(c for c in cls if c.isdigit())
    if len(digitos) == 4:
        return int(digitos)
    return None
