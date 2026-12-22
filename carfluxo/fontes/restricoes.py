"""Áreas que o SICAR cruza com o imóvel: terras indígenas, unidades de conservação e embargos do Ibama.

Nome, CPF e CNPJ de autuados existem na origem do Ibama e não são pedidos
(lista de campos fechada; LGPD, art. 6º, III).
"""
from __future__ import annotations

from datetime import UTC, datetime

from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from .. import geo, rede
from ..config import ENDPOINTS
from ..rede import FonteIndisponivel
from . import RegistroFonte, ogc

TB = ENDPOINTS["terrabrasilis"]
SUFIXO_BIOMA = {
    "Amazônia": ("prodes-legal-amz", "legal_amazon"),
    "Cerrado": ("prodes-cerrado-nb", "cerrado_biome"),
    "Mata Atlântica": ("prodes-mata-atlantica-nb", "mata_atlantica_biome"),
    "Caatinga": ("prodes-caatinga-nb", "caatinga_biome"),
    "Pampa": ("prodes-pampa-nb", "pampa_biome"),
    "Pantanal": ("prodes-pantanal-nb", "pantanal_biome"),
}
CAMPOS_EMBARGO = [
    "num_tad", "serie_tad", "uf", "municipio", "des_tad", "des_infracao", "sit_desmatamento",
    "dat_embargo", "qtd_area_embargada",
]


def _sobrepor(imovel: BaseGeometry, feicoes, rotulo) -> list[dict]:
    area_imovel = geo.area_ha(imovel)
    out = []
    for g, p in feicoes:
        if g is None:
            continue
        i = geo.inter(imovel, geo.valida(g))
        a = geo.area_ha(i)
        if a < 0.0001:
            continue
        item = rotulo(p)
        item.update({"area_sobreposta_ha": round(a, 4), "pct_do_imovel": round(100 * a / area_imovel, 2), "geometria": i})
        out.append(item)
    return out


def terras_indigenas(imovel: BaseGeometry, biomas: list[str]) -> tuple[list[dict], RegistroFonte]:
    reg = RegistroFonte(
        id="funai_ti", titulo="Terras indígenas (todas as fases)", orgao="Funai",
        url=ENDPOINTS["funai_wfs"],
    )
    try:
        feicoes, resp = ogc.wfs(ENDPOINTS["funai_wfs"], "Funai:tis_poligonais", bbox=imovel.bounds,
                                max_feicoes=200, familia="restricoes")
        reg.consultado_em = resp.consultado_em
        nomes = ("terrai_nome", "etnia_nome", "fase_ti", "modalidade_ti")
    except FonteIndisponivel as e:
        # Reserva: compilação do INPE por bioma (mesma origem Funai, atualização menos frequente).
        feicoes, nomes = [], ("terrai_nom", "etnia_nome", "fase_ti", None)
        reg.observacao = f"Funai indisponível ({str(e)[:80]}); usada a compilação do TerraBrasilis"
        for b in biomas:
            if b not in SUFIXO_BIOMA:
                continue
            ws, suf = SUFIXO_BIOMA[b]
            try:
                f2, resp = ogc.wfs(f"{TB}/{ws}/ows", f"{ws}:indigenous_area_{suf}", bbox=imovel.bounds,
                                   max_feicoes=200, familia="restricoes")
                feicoes += f2
                reg.consultado_em = resp.consultado_em
            except FonteIndisponivel as e2:
                reg.status, reg.observacao = "indisponivel", f"Funai e TerraBrasilis indisponíveis: {str(e2)[:80]}"
                return [], reg
        reg.url = f"{TB} (indigenous_area_*)"
    n, e_, f, m = nomes
    out = _sobrepor(imovel, feicoes, lambda p: {
        "tipo": "Terra indígena", "nome": p.get(n), "etnia": p.get(e_), "fase": p.get(f),
        "modalidade": p.get(m) if m else None,
    })
    reg.feicoes = len(out)
    return out, reg


def unidades_conservacao(imovel: BaseGeometry, biomas: list[str]) -> tuple[list[dict], RegistroFonte]:
    reg = RegistroFonte(
        id="ucs", titulo="Unidades de conservação (compilação do CNUC/MMA pelo INPE, por bioma)",
        orgao="MMA (CNUC) / INPE (TerraBrasilis)", url=f"{TB} (conservation_units_*)",
    )
    feicoes = []
    for b in biomas:
        if b not in SUFIXO_BIOMA:
            continue
        ws, suf = SUFIXO_BIOMA[b]
        try:
            f2, resp = ogc.wfs(f"{TB}/{ws}/ows", f"{ws}:conservation_units_{suf}", bbox=imovel.bounds,
                               max_feicoes=200, familia="restricoes")
            feicoes += f2
            reg.consultado_em = resp.consultado_em
        except FonteIndisponivel as e:
            reg.status, reg.observacao = "indisponivel", str(e)[:200]
            return [], reg
    vistos, unicos = set(), []
    for g, p in feicoes:  # a mesma UC aparece em mais de um bioma
        k = (p.get("nome"), p.get("categoria"))
        if k not in vistos:
            vistos.add(k)
            unicos.append((g, p))
    grupo = {"PI": "Proteção integral", "US": "Uso sustentável"}
    out = _sobrepor(imovel, unicos, lambda p: {
        "tipo": "Unidade de conservação", "nome": p.get("nome"), "categoria": p.get("categoria"),
        "grupo": grupo.get(p.get("grupo"), p.get("grupo")), "esfera": p.get("esfera"), "ano_criacao": p.get("ano_cria"),
    })
    reg.feicoes = len(out)
    return out, reg


def embargos_ibama(imovel: BaseGeometry) -> tuple[list[dict], RegistroFonte]:
    reg = RegistroFonte(
        id="ibama_embargos", titulo="Áreas embargadas pelo Ibama (polígonos)", orgao="Ibama",
        url=ENDPOINTS["ibama_embargos"],
        observacao="Nome e CPF/CNPJ do autuado não são consultados (LGPD).",
    )
    x0, y0, x1, y1 = imovel.bounds
    params = {
        "where": "1=1",
        "geometry": f"{x0},{y0},{x1},{y1}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4674",
        "outSR": "4674",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": ",".join(CAMPOS_EMBARGO),
        "returnGeometry": "true",
        "f": "geojson",
    }
    try:
        dados, resp = rede.buscar_json(ENDPOINTS["ibama_embargos"], params, familia="restricoes")
    except FonteIndisponivel as e:
        reg.status, reg.observacao = "indisponivel", str(e)[:200]
        return [], reg
    reg.consultado_em = resp.consultado_em
    feicoes = [(shape(f["geometry"]) if f.get("geometry") else None, f.get("properties") or {})
               for f in dados.get("features", [])]

    def data(v):
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000, tz=UTC).date().isoformat()
        return v

    out = _sobrepor(imovel, feicoes, lambda p: {
        "tipo": "Embargo do Ibama", "termo": f"{p.get('num_tad') or ''} {p.get('serie_tad') or ''}".strip(),
        "data_embargo": data(p.get("dat_embargo")), "infracao": p.get("des_infracao"),
        "situacao": p.get("sit_desmatamento"), "area_embargada_ha": p.get("qtd_area_embargada"),
    })
    reg.feicoes = len(out)
    return out, reg
