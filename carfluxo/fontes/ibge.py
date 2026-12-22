"""IBGE: município, bioma, Amazônia Legal, hidrografia e infraestrutura (bases cartográficas contínuas).

Hidrografia e infraestrutura vêm da BC25 (1:25.000) onde ela existe e da BC250
(1:250.000) no resto do país. A escala de cada feição fica registrada porque
muda o que o analista precisa conferir.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field

import shapely
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from .. import geo, rede
from ..config import ENDPOINTS, REF
from ..rede import FonteIndisponivel
from . import RegistroFonte, ogc

WFS = ENDPOINTS["ibge_wfs"]
CAMADA_MUNICIPIOS = "CGMAT:qg_2025_030_munic"
CAMADA_BIOMAS = "CGMAT:qg_2025_240_bioma"
CAMADA_AMZ_LEGAL = "CGMAT:pbqg22_15_LimAmazoniaLegal"

_lock = threading.Lock()
_ref: dict[str, list[tuple[BaseGeometry, dict]]] = {}


def _texto(v):
    """A BC25 devolve 'í' corrompido em alguns campos; corrige o caso conhecido."""
    if isinstance(v, str):
        return v.replace("�\xad", "í").replace("�", "")
    return v


# ------------------------------------------------------------ referências fixas


def _referencia(nome: str, camada: str) -> list[tuple[BaseGeometry, dict]]:
    """Camadas nacionais pequenas o bastante para guardar em disco (biomas, Amazônia Legal)."""
    with _lock:
        if nome in _ref:
            return _ref[nome]
        arq = REF / f"{nome}.geojson"
        if not arq.exists():
            r = rede.buscar(
                WFS,
                {
                    "service": "WFS",
                    "version": "1.0.0",
                    "request": "GetFeature",
                    "typeName": camada,
                    "outputFormat": "application/json",
                },
                familia="ibge",
            )
            arq.write_bytes(r.conteudo)
        dados = json.loads(arq.read_text(encoding="utf-8"))
        itens = [(geo.valida(shape(f["geometry"])), f["properties"]) for f in dados["features"] if f.get("geometry")]
        _ref[nome] = itens
        return itens


def _partilha(imovel: BaseGeometry, itens, chave: str) -> list[dict]:
    x0, y0, x1, y1 = imovel.bounds
    area_total = geo.area_ha(imovel)
    out = []
    for g, p in itens:
        if not g.intersects(imovel):
            continue
        recorte = shapely.clip_by_rect(g, x0 - 0.01, y0 - 0.01, x1 + 0.01, y1 + 0.01)
        a = geo.area_ha(geo.inter(imovel, recorte))
        if a > 0:
            out.append({"nome": p.get(chave), "area_ha": round(a, 4), "pct": round(100 * a / area_total, 2), "geom": geo.inter(imovel, recorte)})
    out.sort(key=lambda d: -d["area_ha"])
    return out


def biomas(imovel: BaseGeometry) -> tuple[list[dict], RegistroFonte]:
    reg = RegistroFonte(
        id="ibge_biomas",
        titulo="Biomas do Brasil 1:250.000 (2025)",
        orgao="IBGE",
        url=f"{WFS}?typeName={CAMADA_BIOMAS}",
        escala="1:250.000",
    )
    try:
        itens = _referencia("biomas_ibge_2025", CAMADA_BIOMAS)
    except FonteIndisponivel as e:
        reg.status, reg.observacao = "indisponivel", str(e)[:200]
        return [], reg
    return _partilha(imovel, itens, "nm_bioma"), reg


def amazonia_legal(imovel: BaseGeometry) -> tuple[dict, RegistroFonte]:
    reg = RegistroFonte(
        id="ibge_amazonia_legal",
        titulo="Limite da Amazônia Legal",
        orgao="IBGE",
        url=f"{WFS}?typeName={CAMADA_AMZ_LEGAL}",
    )
    try:
        itens = _referencia("amazonia_legal_ibge", CAMADA_AMZ_LEGAL)
    except FonteIndisponivel as e:
        reg.status, reg.observacao = "indisponivel", str(e)[:200]
        return {"dentro": None, "pct": None, "geom": geo.VAZIO}, reg
    partes = _partilha(imovel, itens, "nome")
    pct = sum(p["pct"] for p in partes)
    return {"dentro": pct > 0, "pct": round(pct, 2), "geom": geo.uniao([p["geom"] for p in partes])}, reg


def municipios(imovel: BaseGeometry) -> tuple[list[dict], RegistroFonte]:
    reg = RegistroFonte(
        id="ibge_municipios",
        titulo="Malha municipal 2025",
        orgao="IBGE",
        url=f"{WFS}?typeName={CAMADA_MUNICIPIOS}",
    )
    try:
        feicoes, resp = ogc.wfs(WFS, CAMADA_MUNICIPIOS, bbox=imovel.bounds, max_feicoes=50, familia="ibge")
    except FonteIndisponivel as e:
        reg.status, reg.observacao = "indisponivel", str(e)[:200]
        return [], reg
    reg.consultado_em = resp.consultado_em
    area_total = geo.area_ha(imovel)
    out = []
    for g, p in feicoes:
        if g is None:
            continue
        a = geo.area_ha(geo.inter(imovel, g))
        if a > 0:
            out.append(
                {
                    "cod_ibge": p.get("cd_mun"),
                    "nome": p.get("nm_mun"),
                    "uf": p.get("sigla_uf"),
                    "area_ha": round(a, 4),
                    "pct": round(100 * a / area_total, 2),
                }
            )
    out.sort(key=lambda d: -d["area_ha"])
    reg.feicoes = len(out)
    return out, reg


# ------------------------------------------------------------ hidrografia


@dataclass
class Hidrografia:
    escala: str = ""
    drenagem: list[tuple[BaseGeometry, dict]] = field(default_factory=list)  # linhas
    massas: list[tuple[BaseGeometry, dict]] = field(default_factory=list)  # polígonos de água
    brejos: list[tuple[BaseGeometry, dict]] = field(default_factory=list)
    mangues: list[tuple[BaseGeometry, dict]] = field(default_factory=list)
    restingas: list[tuple[BaseGeometry, dict]] = field(default_factory=list)
    registros: list[RegistroFonte] = field(default_factory=list)


def _limpar_props(p: dict) -> dict:
    return {k: _texto(v) for k, v in p.items() if v not in (None, "")}


def hidrografia(area_busca: BaseGeometry) -> Hidrografia:
    """Drenagem, massas d'água, brejos, mangues e restingas no entorno do imóvel."""
    bbox = area_busca.bounds
    x0, y0, x1, y1 = bbox
    h = Hidrografia()
    # A BC25 cobre só parte do país. Testa a cobertura numa janela maior: se há
    # drenagem 1:25.000 em volta, a ausência dentro do recorte é real.
    usar_bc25 = False
    try:
        teste, _ = ogc.wfs(
            WFS,
            "CCAR:BC25_Trecho_Drenagem_L",
            bbox=(x0 - 0.05, y0 - 0.05, x1 + 0.05, y1 + 0.05),
            propriedades=["id_objeto"],
            max_feicoes=1,
            familia="ibge",
        )
        usar_bc25 = len(teste) > 0
    except FonteIndisponivel:
        usar_bc25 = False

    if usar_bc25:
        h.escala = "1:25.000"
        camadas = {
            "drenagem": "CCAR:BC25_Trecho_Drenagem_L",
            "massas": ["CCAR:BC25_Massa_Dagua_A", "CCAR:BC25_Trecho_Massa_Dagua_A"],
            "brejos": "CCAR:BC25_Brejo_Pantano_A",
            "mangues": "CCAR:BC25_Mangue_A",
            "restingas": "CCAR:BC25_Veg_Restinga_A",
        }
        prefixo = "BC25"
    else:
        h.escala = "1:250.000"
        camadas = {
            "drenagem": "CCAR:BC250_2017_Trecho_Drenagem_L",
            "massas": ["CCAR:BC250_2017_Massa_Dagua_A", "CCAR:BC250_2017_Trecho_Massa_Dagua_A"],
            "brejos": "CCAR:BC250_2017_Terreno_Sujeito_Inundacao_A",
        }
        prefixo = "BC250"

    reg = RegistroFonte(
        id=f"ibge_{prefixo.lower()}_hidrografia",
        titulo=f"Hidrografia da Base Cartográfica Contínua {prefixo} ({h.escala})",
        orgao="IBGE",
        url=WFS,
        escala=h.escala,
    )
    n = 0
    try:
        for chave, nomes in camadas.items():
            for nome in nomes if isinstance(nomes, list) else [nomes]:
                feicoes, resp = ogc.wfs(WFS, nome, bbox=bbox, max_feicoes=5000, familia="ibge")
                reg.consultado_em = resp.consultado_em
                for g, p in feicoes:
                    if g is None or not g.intersects(area_busca.envelope):
                        continue
                    p = _limpar_props(p)
                    p["_camada"] = nome.split(":")[1]
                    tipo = p.get("tipomassadagua") or p.get("tipotrechomassa")
                    # Oceano e baías: polígonos enormes que só servem para dizer que há costa.
                    if chave == "massas" and tipo in ("Oceano", "Baía", "Enseada", "Meandro abandonado"):
                        g = shapely.clip_by_rect(g, *area_busca.bounds)
                        if g.is_empty:
                            continue
                    getattr(h, chave).append((geo.valida(g), p))
                    n += 1
    except FonteIndisponivel as e:
        reg.status, reg.observacao = "indisponivel", str(e)[:200]
    reg.feicoes = n
    h.registros.append(reg)
    return h


# ------------------------------------------------------------ infraestrutura (servidão)


def infraestrutura(imovel: BaseGeometry) -> tuple[list[tuple[BaseGeometry, dict]], RegistroFonte]:
    """Rodovias, ferrovias, linhas de transmissão e dutos que cruzam o imóvel."""
    bbox = imovel.bounds
    x0, y0, x1, y1 = bbox
    try:
        teste, _ = ogc.wfs(
            WFS,
            "CCAR:BC25_Trecho_Drenagem_L",
            bbox=(x0 - 0.05, y0 - 0.05, x1 + 0.05, y1 + 0.05),
            propriedades=["id_objeto"],
            max_feicoes=1,
            familia="ibge",
        )
        bc = "BC25" if teste else "BC250_2017"
    except FonteIndisponivel:
        bc = "BC250_2017"
    escala = "1:25.000" if bc == "BC25" else "1:250.000"
    reg = RegistroFonte(
        id=f"ibge_{bc.lower()}_infra",
        titulo=f"Rodovias, ferrovias, energia e dutos ({bc.replace('_2017', '')}, {escala})",
        orgao="IBGE",
        url=WFS,
        escala=escala,
    )
    out = []
    try:
        for nome, tipo in (
            (f"CCAR:{bc}_Trecho_Rodoviario_L", "rodovia"),
            (f"CCAR:{bc}_Trecho_Ferroviario_L", "ferrovia"),
            (f"CCAR:{bc}_Trecho_Energia_L", "energia"),
            (f"CCAR:{bc}_Trecho_Duto_L", "duto"),
        ):
            feicoes, resp = ogc.wfs(WFS, nome, bbox=bbox, max_feicoes=5000, familia="ibge")
            reg.consultado_em = resp.consultado_em
            for g, p in feicoes:
                if g is None or not g.intersects(imovel):
                    continue
                p = _limpar_props(p)
                p["_tipo"] = tipo
                out.append((g, p))
    except FonteIndisponivel as e:
        reg.status, reg.observacao = "indisponivel", str(e)[:200]
    reg.feicoes = len(out)
    return out, reg
