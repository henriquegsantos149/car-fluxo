"""APP (art. 4º) e recomposição em área consolidada (art. 61-A, art. 61-B; Decreto 7.830, art. 19)."""
from __future__ import annotations

from dataclasses import dataclass, field

from shapely.geometry.base import BaseGeometry

from .. import geo
from . import regras
from .hidro import FeicoesHidro

FAIXA_CURSO = {
    "curso_ate_10m": 30,
    "curso_ate_10m_pol": 30,
    "curso_10_50m": 50,
    "curso_50_200m": 100,
    "curso_200_600m": 200,
    "curso_acima_600m": 500,
}
TITULO_APP = {
    "cursos": "APP de curso d'água",
    "nascentes": "APP de nascente",
    "lagos": "APP de lago ou lagoa natural",
    "reservatorios": "APP de reservatório artificial",
    "veredas": "APP de vereda",
    "manguezal": "APP de manguezal",
    "declividade_45": "APP de encosta > 45°",
    "altitude_1800": "APP de altitude > 1.800 m",
}


@dataclass
class ResultadoAPP:
    por_tipo: dict[str, BaseGeometry] = field(default_factory=dict)  # recortadas no imóvel
    total: BaseGeometry = geo.VAZIO
    vegetada: BaseGeometry = geo.VAZIO
    recompor_61a: BaseGeometry = geo.VAZIO
    recompor_pos_2008: BaseGeometry = geo.VAZIO
    consolidada_em_app: BaseGeometry = geo.VAZIO
    teto_61b_ha: float | None = None
    notas: list[str] = field(default_factory=list)
    dispensadas: list[dict] = field(default_factory=list)


def _faixa_por_mf(tabela, n_mf: float) -> float:
    for f in tabela:
        if n_mf <= f["ate_mf"]:
            return f["faixa_m"]
    return tabela[-1]["faixa_m"]


def _faixa_recomposicao_curso(tipo: str, largura: float | None, n_mf: float) -> float:
    r = regras()["recomposicao_app"]
    if n_mf <= 4:
        return _faixa_por_mf(r["cursos_dagua"], n_mf)
    larg = largura if largura is not None else 10.0
    if n_mf <= 10 and tipo in ("curso_ate_10m", "curso_ate_10m_pol") and larg <= 10:
        return r["cursos_4_10_mf_ate_10m_m"]
    d = r["cursos_demais"]
    return min(max(d["fracao_largura"] * larg, d["minimo_m"]), d["maximo_m"])


def calcular(
    hidro: FeicoesHidro,
    relevo,
    imovel: BaseGeometry,
    proj: geo.Projetor,
    n_mf_2008: float,
    consolidada: BaseGeometry,
    antropizada_pos: BaseGeometry,
    remanescente: BaseGeometry,
    drenagem_linhas: BaseGeometry,
) -> ResultadoAPP:
    R = regras()["app"]
    res = ResultadoAPP()
    agua = hidro.agua
    bruto: dict[str, list[BaseGeometry]] = {k: [] for k in TITULO_APP}
    faixas_61a: list[BaseGeometry] = []  # faixa mínima de recomposição, por feição

    def ring(g: BaseGeometry, metros: float) -> BaseGeometry:
        # A faixa conta da borda da feição: o próprio espelho d'água ou leito não é APP,
        # mesmo que a feição não esteja na camada de água do entorno.
        sem = geo.uniao([agua, g]) if g.geom_type.endswith("Polygon") else agua
        return geo.menos(geo.buffer_m(g, metros, proj), sem)

    # cursos d'água
    for tipo, faixa in FAIXA_CURSO.items():
        for g, p in hidro.por_tipo.get(tipo, []):
            bruto["cursos"].append(ring(g, faixa))
            f61 = _faixa_recomposicao_curso(tipo, p.get("largura_estimada_m"), n_mf_2008)
            faixas_61a.append(ring(g, min(f61, faixa)))

    # nascentes (perenes e intermitentes)
    rn = R["nascentes"]["raio_m"]
    rn61 = regras()["recomposicao_app"]["nascentes_raio_m"]
    for g, _ in hidro.por_tipo.get("nascente", []):
        bruto["nascentes"].append(ring(g, rn))
        faixas_61a.append(ring(g, rn61))

    # lagos naturais
    L = R["lagos_naturais"]
    for g, p in hidro.por_tipo.get("lago_natural", []):
        a = geo.area_ha(g)
        if a < L["dispensa_abaixo_ha"]:
            res.dispensadas.append({"feicao": "lago natural", "nome": p.get("nome"), "area_ha": round(a, 3),
                                    "motivo": "espelho d'água menor que 1 ha (art. 4º, §4º)"})
            continue
        faixa = L["faixa_ate_limite_m"] if a <= L["limite_ha"] else L["faixa_acima_limite_m"]
        bruto["lagos"].append(ring(g, faixa))
        f61 = _faixa_por_mf(regras()["recomposicao_app"]["lagos"], n_mf_2008)
        faixas_61a.append(ring(g, min(f61, faixa)))

    # reservatórios: só os que barram curso d'água natural e têm 1 ha ou mais
    Rv = R["reservatorios"]
    for g, p in hidro.por_tipo.get("reservatorio", []):
        a = geo.area_ha(g)
        if a < Rv["dispensa_abaixo_ha"]:
            res.dispensadas.append({"feicao": "reservatório", "nome": p.get("nome"), "area_ha": round(a, 3),
                                    "motivo": "acumulação menor que 1 ha (art. 4º, §4º)"})
            continue
        if drenagem_linhas.is_empty or not g.buffer(0.0002).intersects(drenagem_linhas):
            res.dispensadas.append({"feicao": "reservatório", "nome": p.get("nome"), "area_ha": round(a, 3),
                                    "motivo": "não há curso d'água mapeado chegando nele: sem APP se não decorre de barramento (art. 4º, §1º). Confirmar."})
            continue
        bruto["reservatorios"].append(ring(g, Rv["faixa_padrao_m"]))

    # veredas: o espaço brejoso e a faixa de 50 m
    fv = R["veredas"]["faixa_m"]
    for g, _ in hidro.por_tipo.get("vereda", []):
        bruto["veredas"].append(geo.uniao([g, ring(g, fv)]))
        f61 = _faixa_por_mf(regras()["recomposicao_app"]["veredas"], n_mf_2008)
        faixas_61a.append(geo.uniao([g, ring(g, f61)]))

    for g, _ in hidro.por_tipo.get("manguezal", []):
        bruto["manguezal"].append(g)

    if relevo is not None and relevo.ok:
        bruto["declividade_45"].append(relevo.decl_45)
        bruto["altitude_1800"].append(relevo.alt_1800)

    for k, lst in bruto.items():
        g = geo.limpar(geo.inter(geo.uniao(lst), imovel), proj, min_m2=regras()["limpeza"]["min_feicao_m2"])
        if not g.is_empty:
            res.por_tipo[k] = g

    res.total = geo.uniao(res.por_tipo.values())
    if res.total.is_empty:
        return res
    res.vegetada = geo.inter(res.total, remanescente)
    res.consolidada_em_app = geo.inter(res.total, consolidada)
    # Encosta, topo e altitude (art. 63) admitem atividades lenhosas sem faixa fixa: a
    # recomposição mínima do art. 61-A vale para água (cursos, nascentes, lagos, veredas).
    faixa_min = geo.inter(geo.uniao(faixas_61a), imovel)
    res.recompor_61a = geo.limpar(geo.inter(res.consolidada_em_app, faixa_min), proj, 10)
    res.recompor_pos_2008 = geo.limpar(geo.inter(res.total, antropizada_pos), proj, 10)

    teto = regras()["recomposicao_app"]["teto_61B"]["faixas"]
    for f in teto:
        if n_mf_2008 <= f["ate_mf"]:
            res.teto_61b_ha = round(geo.area_ha(imovel) * f["pct_imovel"] / 100, 4)
            break
    if res.teto_61b_ha is not None:
        a = geo.area_ha(res.recompor_61a)
        if a > res.teto_61b_ha:
            res.notas.append(
                f"A recomposição de APP em área consolidada ({a:.2f} ha) passa do teto do art. 61-B "
                f"({res.teto_61b_ha:.2f} ha): o PRA limita a exigência a esse valor."
            )
    return res
