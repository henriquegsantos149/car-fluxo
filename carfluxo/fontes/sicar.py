"""SICAR: imóvel por código, imóveis vizinhos (sobreposição) e tamanho do módulo fiscal.

Fonte: GeoServer público do SICAR (geoserver.car.gov.br, camadas sicar:sicar_imoveis_<uf>).
A camada traz só o perímetro e atributos públicos (IN MMA 2/2014, art. 12): nada de dado pessoal.
"""
from __future__ import annotations

import statistics

from shapely.geometry.base import BaseGeometry

from .. import geo
from ..config import ENDPOINTS
from ..rede import FonteIndisponivel
from . import RegistroFonte, ogc

STATUS = {"AT": "Ativo", "PE": "Pendente", "SU": "Suspenso", "CA": "Cancelado"}
TIPOS = {
    "IRU": "Imóvel rural",
    "AST": "Assentamento de reforma agrária",
    "PCT": "Território de povos e comunidades tradicionais",
}
UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"]


def _camada(uf: str) -> str:
    return f"sicar:sicar_imoveis_{uf.lower()}"


def registro(status="ok", consultado=None, obs=None, n=None) -> RegistroFonte:
    return RegistroFonte(
        id="sicar",
        titulo="Base pública de imóveis do CAR (perímetros)",
        orgao="Serviço Florestal Brasileiro / MGI (SICAR)",
        url=ENDPOINTS["sicar_wfs"],
        status=status,
        consultado_em=consultado,
        observacao=obs,
        feicoes=n,
    )


def entrada_por_codigo(cod: str):
    from ..entrada import Entrada, EntradaInvalida, _finalizar

    uf = cod[:2]
    if uf not in UFS:
        raise EntradaInvalida(f"UF {uf} inválida no código do CAR.")
    try:
        feicoes, resp = ogc.wfs(
            ENDPOINTS["sicar_wfs"], _camada(uf), cql=f"cod_imovel='{cod}'", max_feicoes=5, familia="sicar"
        )
    except FonteIndisponivel as e:
        raise EntradaInvalida(
            f"O SICAR não respondeu agora ({e}). Tente de novo ou envie o perímetro em arquivo (KML, shapefile)."
        ) from e
    feicoes = [(g, p) for g, p in feicoes if g is not None]
    if not feicoes:
        raise EntradaInvalida(
            f"O código {cod} não está na base pública do SICAR. Ele pode estar cancelado, ter sido "
            "retificado com outro número, ou ser de estado com sistema próprio de CAR."
        )
    g, p = feicoes[0]
    attrs = {
        "cod_imovel": p.get("cod_imovel"),
        "status": STATUS.get(p.get("status_imovel"), p.get("status_imovel")),
        "data_inscricao": (p.get("dat_criacao") or "")[:10],
        "area_declarada_ha": p.get("area"),
        "condicao": p.get("condicao"),
        "uf": p.get("uf"),
        "municipio": p.get("municipio"),
        "cod_municipio_ibge": str(p.get("cod_municipio_ibge") or ""),
        "modulos_fiscais": p.get("m_fiscal"),
        "tipo_imovel": TIPOS.get(p.get("tipo_imovel"), p.get("tipo_imovel")),
        "tipo_imovel_sigla": p.get("tipo_imovel"),
        "consultado_em": resp.consultado_em,
    }
    ent: Entrada = _finalizar(g, "codigo_car", cod_imovel=cod, atributos_sicar=attrs)
    if attrs["status"] in ("Cancelado", "Suspenso"):
        ent.avisos.append(f"O cadastro {cod} está {attrs['status'].lower()} no SICAR.")
    return ent


def vizinhos(imovel: BaseGeometry, uf: str, excluir: str | None = None) -> tuple[list[dict], RegistroFonte]:
    """Imóveis do CAR que se sobrepõem ao perímetro (área e % da sobreposição)."""
    x0, y0, x1, y1 = imovel.bounds
    m = 0.0005
    try:
        feicoes, resp = ogc.wfs(
            ENDPOINTS["sicar_wfs"],
            _camada(uf),
            bbox=(x0 - m, y0 - m, x1 + m, y1 + m),
            max_feicoes=3000,
            familia="sicar",
        )
    except FonteIndisponivel as e:
        return [], registro("indisponivel", obs=str(e)[:200])
    area_imovel = geo.area_ha(imovel)
    out = []
    for g, p in feicoes:
        if g is None or p.get("cod_imovel") == excluir:
            continue
        if p.get("status_imovel") == "CA":
            continue
        inter = geo.inter(imovel, g)
        a = geo.area_ha(inter)
        if a < 0.01:
            continue
        out.append(
            {
                "cod_imovel": p.get("cod_imovel"),
                "status": STATUS.get(p.get("status_imovel"), p.get("status_imovel")),
                "tipo": TIPOS.get(p.get("tipo_imovel"), p.get("tipo_imovel")),
                "area_vizinho_ha": p.get("area"),
                "area_sobreposta_ha": round(a, 4),
                "pct_do_imovel": round(100 * a / area_imovel, 2) if area_imovel else None,
                "pct_do_vizinho": round(100 * a / p["area"], 2) if p.get("area") else None,
                "geometria": inter,
            }
        )
    out.sort(key=lambda d: -d["area_sobreposta_ha"])
    return out, registro("ok", resp.consultado_em, n=len(feicoes))


def historico(cod: str) -> tuple[list[dict], RegistroFonte]:
    """Versões anteriores do cadastro (camada sicar_imoveis_historico_<uf>), da mais antiga à mais nova.

    Cada retificação guarda a versão substituída com status "RE" e o perímetro da época: é o que mostra
    se a área mudou depois da inscrição.
    """
    from ..entrada import RE_CODIGO_CAR

    if not RE_CODIGO_CAR.fullmatch(cod or ""):
        return [], registro("nao_consultada", obs="código inválido")
    try:
        feicoes, resp = ogc.wfs(
            ENDPOINTS["sicar_wfs"], f"sicar:sicar_imoveis_historico_{cod[:2].lower()}",
            cql=f"cod_imovel='{cod}'", max_feicoes=50, familia="sicar",
        )
    except FonteIndisponivel as e:
        return [], registro("indisponivel", obs=f"histórico: {e}"[:200])
    versoes = [
        {"data": (p.get("dat_criacao") or "")[:10] or None, "area_ha": p.get("area"),
         "modulos_fiscais": p.get("m_fiscal"), "status": "Retificado" if p.get("status_imovel") == "RE"
         else STATUS.get(p.get("status_imovel"), p.get("status_imovel")),
         "area_perimetro_ha": round(geo.area_ha(g), 4) if g is not None else None}
        for g, p in feicoes
    ]
    versoes.sort(key=lambda v: v["data"] or "")
    return versoes, registro("ok", resp.consultado_em, obs="histórico de retificações", n=len(versoes))


def modulo_fiscal(cod_ibge: str, uf: str) -> tuple[float | None, str]:
    """Tamanho do módulo fiscal (ha) do município, derivado da própria base do SICAR.

    Cada imóvel público traz área (ha) e área em módulos fiscais; a razão é o
    módulo fiscal do município (tabela do Incra usada pelo SICAR). Usa a mediana
    de até 60 imóveis para não depender de um registro isolado.
    """
    try:
        feicoes, _ = ogc.wfs(
            ENDPOINTS["sicar_wfs"],
            _camada(uf),
            cql=f"cod_municipio_ibge={int(cod_ibge)}",
            propriedades=["area", "m_fiscal"],
            max_feicoes=60,
            familia="sicar",
        )
    except (FonteIndisponivel, ValueError) as e:
        return None, f"SICAR indisponível para o módulo fiscal: {e}"[:200]
    razoes = [p["area"] / p["m_fiscal"] for _, p in feicoes if p.get("m_fiscal") and p.get("area")]
    razoes = [r for r in razoes if 1 <= r <= 120]
    if len(razoes) < 3:
        return None, "poucos imóveis no município para derivar o módulo fiscal"
    mf = statistics.median(razoes)
    return float(round(mf)), f"mediana de {len(razoes)} imóveis do município na base do SICAR"
