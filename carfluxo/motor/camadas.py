"""Catálogo das camadas geradas, na ordem e com os nomes da etapa Geo do SICAR.

`sicar` é o nome da feição no Módulo de Cadastro; `arquivo` é o shapefile
exportado para importação. Camadas com `sicar=None` são só para revisão
(o SICAR calcula sozinho ou não tem feição equivalente).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from shapely.geometry.base import BaseGeometry

from .. import geo


@dataclass
class Camada:
    id: str
    titulo: str
    grupo: str
    tipo_geom: str  # Polygon | LineString | Point
    sicar: str | None
    arquivo: str | None
    cor: str
    feicoes: list[tuple[BaseGeometry, dict]] = field(default_factory=list)
    status: str = "automatico"  # automatico | sugestao | conferir | revisao
    nota: str = ""

    @property
    def geom(self) -> BaseGeometry:
        return geo.uniao([g for g, _ in self.feicoes])

    @property
    def area_ha(self) -> float:
        if self.tipo_geom != "Polygon":
            return 0.0
        return geo.area_ha(self.geom)

    @property
    def vazia(self) -> bool:
        return not any(g is not None and not g.is_empty for g, _ in self.feicoes)


GRUPOS = [
    "Imóvel",
    "Cobertura do solo",
    "Servidão administrativa",
    "APP e uso restrito: feições",
    "APP calculada (conferência)",
    "Uso restrito",
    "Reserva Legal",
    "Alertas e sobreposições",
    "Declarado no SICAR (análise)",
    "Divergências da análise",
]

# id: (título, grupo, tipo, nome no SICAR, arquivo, cor, status padrão)
CATALOGO: dict[str, tuple] = {
    "area_imovel": ("Limite do imóvel", "Imóvel", "Polygon", "Limite do Imóvel", "01_limite_do_imovel", "#f2f2f2", "automatico"),
    "sede": ("Sede ou ponto de referência", "Imóvel", "Point", "Sede ou Ponto de Referência", "02_sede_ponto_referencia", "#ffffff", "conferir"),
    "remanescente": ("Remanescente de vegetação nativa", "Cobertura do solo", "Polygon", "Remanescente de Vegetação Nativa", "03_remanescente_vegetacao_nativa", "#1b7a3a", "conferir"),
    "consolidada": ("Área rural consolidada", "Cobertura do solo", "Polygon", "Área Consolidada", "04_area_consolidada", "#e0c36a", "conferir"),
    "antropizada_pos_2008": ("Área antropizada após 22/07/2008", "Cobertura do solo", "Polygon", "Área Antropizada após 2008", "05_area_antropizada_apos_2008", "#d9480f", "conferir"),
    "servidao": ("Servidão: infraestrutura pública (sugestão)", "Servidão administrativa", "Polygon", "Infraestrutura Pública", "06_servidao_infraestrutura_publica", "#868e96", "sugestao"),
    "curso_ate_10m": ("Curso d'água até 10 m", "APP e uso restrito: feições", "LineString", "Curso d'água natural de até 10 metros", "07_curso_dagua_ate_10m", "#1c7ed6", "conferir"),
    "curso_ate_10m_pol": ("Curso d'água até 10 m (margens mapeadas)", "APP e uso restrito: feições", "Polygon", "Curso d'água natural de até 10 metros", "07b_curso_dagua_ate_10m_poligono", "#1c7ed6", "conferir"),
    "curso_10_50m": ("Curso d'água de 10 a 50 m", "APP e uso restrito: feições", "Polygon", "Curso d'água natural de 10 a 50 metros", "08_curso_dagua_10_a_50m", "#1971c2", "conferir"),
    "curso_50_200m": ("Curso d'água de 50 a 200 m", "APP e uso restrito: feições", "Polygon", "Curso d'água natural de 50 a 200 metros", "09_curso_dagua_50_a_200m", "#1864ab", "conferir"),
    "curso_200_600m": ("Curso d'água de 200 a 600 m", "APP e uso restrito: feições", "Polygon", "Curso d'água natural de 200 a 600 metros", "10_curso_dagua_200_a_600m", "#145591", "conferir"),
    "curso_acima_600m": ("Curso d'água acima de 600 m", "APP e uso restrito: feições", "Polygon", "Curso d'água natural acima de 600 metros", "11_curso_dagua_acima_600m", "#0b3d6b", "conferir"),
    "nascente": ("Nascente ou olho d'água", "APP e uso restrito: feições", "Point", "Nascente ou Olho d'Água Perene", "12_nascente_olho_dagua", "#4dabf7", "conferir"),
    "lago_natural": ("Lago ou lagoa natural", "APP e uso restrito: feições", "Polygon", "Lago ou Lagoa Natural", "13_lago_lagoa_natural", "#74c0fc", "conferir"),
    "reservatorio": ("Reservatório artificial (barramento de curso d'água)", "APP e uso restrito: feições", "Polygon", "Reservatório Artificial decorrente de barramento", "14_reservatorio_artificial", "#339af0", "conferir"),
    "vereda": ("Vereda", "APP e uso restrito: feições", "Polygon", "Vereda", "15_vereda", "#66a80f", "conferir"),
    "manguezal": ("Manguezal", "APP e uso restrito: feições", "Polygon", "Manguezal", "16_manguezal", "#2b8a3e", "conferir"),
    "restinga": ("Restinga (verificar função)", "APP e uso restrito: feições", "Polygon", "Restinga", "17_restinga", "#94d82d", "conferir"),
    "banhado": ("Banhado ou área úmida (verificar)", "APP e uso restrito: feições", "Polygon", "Banhado", "18_banhado", "#3bc9db", "conferir"),
    "declividade_45": ("Declividade acima de 45°", "APP e uso restrito: feições", "Polygon", "Área com Declividade Superior a 45°", "19_declividade_superior_45", "#ae3ec9", "conferir"),
    "altitude_1800": ("Altitude acima de 1.800 m", "APP e uso restrito: feições", "Polygon", "Área com Altitude Superior a 1.800 m", "20_altitude_superior_1800m", "#7048e8", "conferir"),
    "uso_restrito_25_45": ("Uso restrito: declividade de 25° a 45°", "Uso restrito", "Polygon", "Área de Uso Restrito para declividade de 25° a 45°", "21_uso_restrito_declividade_25_45", "#f783ac", "conferir"),
    "uso_restrito_pantanal": ("Uso restrito: planície pantaneira", "Uso restrito", "Polygon", "Área de Uso Restrito para regiões pantaneiras", "22_uso_restrito_pantaneira", "#e599f7", "conferir"),
    "rl_proposta": ("Reserva Legal proposta", "Reserva Legal", "Polygon", "Reserva Legal Proposta", "23_reserva_legal_proposta", "#2f9e44", "sugestao"),
    "app_total": ("APP total calculada", "APP calculada (conferência)", "Polygon", None, "conf_app_total", "#e03131", "revisao"),
    "app_vegetada": ("APP com vegetação nativa", "APP calculada (conferência)", "Polygon", None, "conf_app_com_vegetacao", "#2b8a3e", "revisao"),
    "app_recompor": ("APP a recompor (art. 61-A)", "APP calculada (conferência)", "Polygon", None, "conf_app_a_recompor_61A", "#ff922b", "revisao"),
    "app_recompor_pos_2008": ("APP a recompor integralmente (uso após 2008)", "APP calculada (conferência)", "Polygon", None, "conf_app_recompor_pos_2008", "#c92a2a", "revisao"),
    "rl_recompor": ("Reserva Legal a recompor (sugestão)", "Reserva Legal", "Polygon", None, "conf_rl_a_recompor_sugestao", "#a9e34b", "sugestao"),
    "agua": ("Corpo d'água no imóvel", "Alertas e sobreposições", "Polygon", None, "conf_corpo_dagua", "#228be6", "revisao"),
    "sobrep_car": ("Sobreposição com outros imóveis do CAR", "Alertas e sobreposições", "Polygon", None, "conf_sobreposicao_car", "#f03e3e", "revisao"),
    "sobrep_ti": ("Sobreposição com terra indígena", "Alertas e sobreposições", "Polygon", None, "conf_sobreposicao_ti", "#e8590c", "revisao"),
    "sobrep_uc": ("Sobreposição com unidade de conservação", "Alertas e sobreposições", "Polygon", None, "conf_sobreposicao_uc", "#f59f00", "revisao"),
    "embargo": ("Área embargada pelo Ibama", "Alertas e sobreposições", "Polygon", None, "conf_embargo_ibama", "#c2255c", "revisao"),
    "desmate_pos_2008": ("Desmatamento PRODES após 2008", "Alertas e sobreposições", "Polygon", None, "conf_prodes_pos_2008", "#d6336c", "revisao"),
    # Análise do CAR inscrito (validacao.analisar): o que está no SICAR e onde diverge da referência.
    "decl_imovel": ("Perímetro declarado no SICAR", "Declarado no SICAR (análise)", "Polygon", None, "anl_declarado_perimetro", "#e599f7", "revisao"),
    "decl_vegetacao": ("Vegetação nativa declarada", "Declarado no SICAR (análise)", "Polygon", None, "anl_declarado_vegetacao_nativa", "#69db7c", "revisao"),
    "decl_consolidada": ("Área consolidada declarada", "Declarado no SICAR (análise)", "Polygon", None, "anl_declarado_area_consolidada", "#fab005", "revisao"),
    "decl_app": ("APP declarada (gerada pelo SICAR)", "Declarado no SICAR (análise)", "Polygon", None, "anl_declarado_app", "#ff8787", "revisao"),
    "decl_rl": ("Reserva Legal declarada", "Declarado no SICAR (análise)", "Polygon", None, "anl_declarado_reserva_legal", "#40c057", "revisao"),
    "decl_agua": ("Hidrografia declarada", "Declarado no SICAR (análise)", "Polygon", None, "anl_declarado_hidrografia", "#4dabf7", "revisao"),
    "decl_nascente": ("Nascentes declaradas", "Declarado no SICAR (análise)", "Point", None, "anl_declarado_nascentes", "#a5d8ff", "revisao"),
    "div_cons_pos2008": ("Consolidada declarada sobre desmatamento após 2008", "Divergências da análise", "Polygon", None, "anl_div_consolidada_pos_2008", "#c2255c", "revisao"),
    "div_veg_x_cons": ("Vegetação e consolidada declaradas no mesmo lugar", "Divergências da análise", "Polygon", None, "anl_div_vegetacao_x_consolidada", "#ae3ec9", "revisao"),
    "div_veg_cons": ("Vegetação de referência declarada como consolidada", "Divergências da análise", "Polygon", None, "anl_div_vegetacao_como_consolidada", "#e8590c", "revisao"),
    "div_veg_omitida": ("Vegetação de referência não declarada", "Divergências da análise", "Polygon", None, "anl_div_vegetacao_nao_declarada", "#f08c00", "revisao"),
    "div_app_omitida": ("APP de referência fora da APP declarada", "Divergências da análise", "Polygon", None, "anl_div_app_nao_declarada", "#e03131", "revisao"),
    "div_hidro_omitida": ("Curso d'água de referência sem feição declarada", "Divergências da análise", "LineString", None, "anl_div_curso_dagua_nao_declarado", "#1971c2", "revisao"),
    "div_rl_sem_veg": ("Reserva Legal declarada sem vegetação nativa", "Divergências da análise", "Polygon", None, "anl_div_rl_sem_vegetacao", "#94d82d", "revisao"),
    "div_rl_fora": ("Reserva Legal declarada fora do perímetro", "Divergências da análise", "Polygon", None, "anl_div_rl_fora_do_imovel", "#862e9c", "revisao"),
}


def nova(id_: str, feicoes=None, nota: str = "", status: str | None = None) -> Camada:
    t, g, tg, s, a, c, st = CATALOGO[id_]
    return Camada(id_, t, g, tg, s, a, c, list(feicoes or []), status or st, nota)
