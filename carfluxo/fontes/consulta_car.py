"""Consulta pública do CAR: o que o proprietário declarou em cada imóvel inscrito.

Fonte: GeoServer da consulta pública do CAR (consulta.car.gov.br, MGI/SFB, no ar desde maio/2026),
espaço `consulta_publica`. Cada tema declarado na etapa Geo (vegetação nativa, área consolidada,
hidrografia, APP, Reserva Legal, uso restrito, servidão) é uma camada WFS filtrável pelo código do
imóvel. As feições trazem também a situação da análise, o número de retificações e as sobreposições
que o próprio SICAR calculou, em hectares. Não há dado pessoal (IN MMA 2/2014, art. 12).

O site da consulta pública usa reCAPTCHA no download em lote; o WFS é um serviço OGC aberto, sem
captcha nem login, e é o que se usa aqui, um imóvel por vez.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from shapely.geometry.base import BaseGeometry

from .. import geo
from ..config import ENDPOINTS
from ..entrada import RE_CODIGO_CAR
from ..rede import FonteIndisponivel
from . import RegistroFonte, ogc

URL = ENDPOINTS["consulta_car_wfs"]
NS = "consulta_publica"

# Perímetro e atributos do imóvel, por tipo de inscrição (as camadas mv_ trazem datas e retificações).
PERIMETROS = {"IRU": "mv_iru", "AST": "mv_ast", "PCT": "mv_pct"}

# camada -> (grupo, título). Os grupos são o que a análise compara com a referência.
TEMAS: dict[str, tuple[str, str]] = {
    "vegetacao_nativa": ("vegetacao", "Remanescente de vegetação nativa"),
    "area_consolidada": ("consolidada", "Área consolidada"),
    "area_pousio": ("pousio", "Área de pousio"),
    "arl_proposta": ("rl", "Reserva Legal proposta"),
    "arl_averbada": ("rl", "Reserva Legal averbada"),
    "arl_aprovada_nao_averbada": ("rl", "Reserva Legal aprovada e não averbada"),
    "rio_ate_10": ("agua", "Curso d'água natural de até 10 metros"),
    "rio_10_a_50": ("agua", "Curso d'água natural de 10 a 50 metros"),
    "rio_50_a_200": ("agua", "Curso d'água natural de 50 a 200 metros"),
    "rio_200_a_600": ("agua", "Curso d'água natural de 200 a 600 metros"),
    "rio_acima_600": ("agua", "Curso d'água natural acima de 600 metros"),
    "lago_natural": ("agua", "Lago ou lagoa natural"),
    "reservatorio_artificial_decorrente_barramento": ("agua", "Reservatório artificial de barramento"),
    "reservatorio_geracao_energia_ate_24_08_2001": ("agua", "Reservatório de energia até 24/08/2001"),
    "vereda": ("agua", "Vereda"),
    "manguezal": ("agua", "Manguezal"),
    "restinga": ("agua", "Restinga"),
    "banhado": ("agua", "Banhado"),
    "nascente_olho_dagua": ("nascente", "Nascente ou olho d'água perene"),
    "app_rio_ate_10": ("app", "APP de rios até 10 m"),
    "app_rio_10_a_50": ("app", "APP de rios de 10 a 50 m"),
    "app_rio_50_a_200": ("app", "APP de rios de 50 a 200 m"),
    "app_rio_200_a_600": ("app", "APP de rios de 200 a 600 m"),
    "app_rio_acima_600": ("app", "APP de rios acima de 600 m"),
    "app_nascente_olho_dagua": ("app", "APP de nascentes"),
    "app_lago_natural": ("app", "APP de lagos e lagoas naturais"),
    "app_reservatorio_artificial_decorrente_barramento": ("app", "APP de reservatório de barramento"),
    "app_reservatorio_geracao_energia_ate_24_08_2001": ("app", "APP de reservatório de energia até 2001"),
    "app_vereda": ("app", "APP de veredas"),
    "app_manguezal": ("app", "APP de manguezais"),
    "app_restinga": ("app", "APP de restingas"),
    "app_banhado": ("app", "APP de banhado"),
    "app_area_topo_morro": ("app", "APP de topo de morro"),
    "app_area_altitude_superior_1800": ("app", "APP de altitude acima de 1.800 m"),
    "app_borda_chapada": ("app", "APP de borda de chapada"),
    "app_area_declividade_maior_45": ("app", "APP de declividade acima de 45°"),
    "app_escadinha_rio_ate_10": ("app_recompor", "APP a recompor de rios até 10 m"),
    "app_escadinha_rio_10_a_50": ("app_recompor", "APP a recompor de rios de 10 a 50 m"),
    "app_escadinha_rio_50_a_200": ("app_recompor", "APP a recompor de rios de 50 a 200 m"),
    "app_escadinha_rio_200_a_600": ("app_recompor", "APP a recompor de rios de 200 a 600 m"),
    "app_escadinha_rio_acima_600": ("app_recompor", "APP a recompor de rios acima de 600 m"),
    "app_escadinha_nascente_olho_dagua": ("app_recompor", "APP a recompor de nascentes"),
    "app_escadinha_lago_natural": ("app_recompor", "APP a recompor de lagos naturais"),
    "app_escadinha_vereda": ("app_recompor", "APP a recompor de veredas"),
    "area_uso_restrito_declividade_25_a_45": ("uso_restrito", "Uso restrito: declividade de 25° a 45°"),
    "area_uso_restrito_pantaneira": ("uso_restrito", "Uso restrito: planície pantaneira"),
    "area_servidao_administrativa_total": ("servidao", "Servidão administrativa total"),
}

SOBREPOSICOES = {
    "sobreposicao_area_indigena": "terra indígena",
    "sobreposicao_unidade_conservacao": "unidade de conservação",
    "sobreposicao_quilombo": "território quilombola",
    "sobreposicao_area_embargada": "área embargada",
    "sobreposicao_terras_da_uniao": "terras da União",
}


class CodigoNaoEncontrado(LookupError):
    """O código não está na consulta pública (cancelado, retificado com outro número ou estado com sistema próprio)."""


@dataclass
class Declarado:
    cod_imovel: str
    tipo: str
    perimetro: BaseGeometry
    atributos: dict
    temas: dict[str, list[tuple[BaseGeometry, dict]]] = field(default_factory=dict)
    falhas: list[str] = field(default_factory=list)
    consultado_em: str | None = None

    def geom(self, grupo: str) -> BaseGeometry:
        return geo.uniao([g for c, fs in self.temas.items() if TEMAS[c][0] == grupo for g, _ in fs
                          if g is not None and not g.is_empty])

    def pontos(self, grupo: str) -> list[BaseGeometry]:
        return [g for c, fs in self.temas.items() if TEMAS[c][0] == grupo for g, _ in fs if g is not None]

    def registro(self) -> RegistroFonte:
        return RegistroFonte(
            id="consulta_car",
            titulo="Consulta pública do CAR: feições declaradas do imóvel",
            orgao="Serviço Florestal Brasileiro / MGI (consulta.car.gov.br)",
            url=URL,
            status="ok" if not self.falhas else "indisponivel",
            consultado_em=self.consultado_em,
            observacao=(f"{len(self.falhas)} tema(s) não responderam: " + ", ".join(self.falhas)) if self.falhas else None,
            feicoes=sum(len(v) for v in self.temas.values()),
        )


def _cql(cod: str) -> str:
    if not RE_CODIGO_CAR.fullmatch(cod or ""):
        raise CodigoNaoEncontrado(f"Código do CAR inválido: {cod!r}. Formato: UF-1234567-32 caracteres hexadecimais.")
    return f"cod_imovel='{cod}'"


def perimetro(cod: str) -> tuple[BaseGeometry, dict, str, str]:
    """Perímetro declarado, atributos, tipo (IRU/AST/PCT) e data da consulta. Uma a três consultas leves."""
    cql = _cql(cod)
    for t, camada in PERIMETROS.items():
        feicoes, resp = ogc.wfs(URL, f"{NS}:{camada}", cql=cql, max_feicoes=5, familia="sicar")
        feicoes = [(g, p) for g, p in feicoes if g is not None]
        if feicoes:
            g, attrs = feicoes[0]
            return geo.valida(g), dict(attrs), t, resp.consultado_em
    raise CodigoNaoEncontrado(
        f"O código {cod} não está na consulta pública do CAR. Ele pode estar cancelado, ter sido retificado "
        "com outro número ou ser de estado com sistema próprio."
    )


def declarado(cod: str, max_workers: int = 8) -> Declarado:
    """Perímetro, atributos e todos os temas declarados de um imóvel inscrito."""
    cql = _cql(cod)
    g, attrs, tipo, consultado = perimetro(cod)
    dec = Declarado(cod_imovel=cod, tipo=tipo, perimetro=g, atributos=attrs, consultado_em=consultado)

    def um(camada: str):
        feicoes, _ = ogc.wfs(URL, f"{NS}:{camada}", cql=cql, max_feicoes=5000, familia="sicar")
        return [(geo.valida(g) if g.geom_type != "Point" else g, p) for g, p in feicoes if g is not None and not g.is_empty]

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futuros = {c: ex.submit(um, c) for c in TEMAS}
        for c, f in futuros.items():
            try:
                fs = f.result()
            except FonteIndisponivel:
                dec.falhas.append(TEMAS[c][1])
                continue
            if fs:
                dec.temas[c] = fs
    return dec


def situacao(dec: Declarado) -> dict:
    """Atributos públicos do imóvel declarado, já com nomes legíveis."""
    from .sicar import STATUS, TIPOS

    a = dec.atributos
    return {
        "cod_imovel": dec.cod_imovel,
        "tipo": TIPOS.get(dec.tipo, dec.tipo),
        "status": STATUS.get(a.get("status_imovel"), a.get("status_imovel")),
        "situacao_analise": a.get("situacao_analise"),
        "retificacoes": a.get("num_retificacao"),
        "inscrito_em": (a.get("dat_criacao") or "")[:10] or None,
        "atualizado_em": (a.get("dat_atualizacao") or "")[:10] or None,
        "area_declarada_ha": a.get("nu_area_imovel"),
        "area_perimetro_ha": round(geo.area_ha(dec.perimetro), 4),
        "modulos_fiscais": a.get("modulos_rurais"),
        "municipio": a.get("municipio"),
        "uf": a.get("uf"),
        "sobreposicoes_sicar_ha": {rot: round(float(a.get(k) or 0), 4) for k, rot in SOBREPOSICOES.items()},
    }
