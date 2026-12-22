"""Reserva Legal: percentual mínimo, saldo (déficit ou excedente) e proposta de localização.

- Percentual (art. 12): 80% floresta, 35% cerrado, 20% campos gerais na Amazônia
  Legal; 20% no resto do país. Base: área do imóvel menos servidão administrativa
  (IN MMA 2/2014, art. 43).
- Cômputo da APP (art. 15) quando o remanescente fora da APP não basta.
- Imóvel de até 4 módulos fiscais em 22/07/2008 (art. 67): a RL é a vegetação
  nativa existente naquela data, sem déficit a compensar.
- Localização proposta: remanescente fora de APP, começando pelas manchas que
  encostam na APP (corredor, art. 14) e pelas maiores; a última mancha é cortada
  na medida exata, crescendo a partir do que já foi escolhido.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from shapely.geometry.base import BaseGeometry

from .. import geo
from . import regras
from .app import ResultadoAPP
from .cobertura import Cobertura

TOL = 0.005


@dataclass
class ReservaLegal:
    base_calculo_ha: float
    percentual: float
    composicao_percentual: list[dict]
    rl_minima_ha: float
    remanescente_ha: float
    remanescente_fora_app_ha: float
    app_ha: float
    app_computavel_ha: float = 0.0  # APP conservada ou em recuperação (art. 15, II)
    rl_proposta: BaseGeometry = geo.VAZIO
    rl_recompor: BaseGeometry = geo.VAZIO
    rl_proposta_ha: float = 0.0
    excedente_ha: float = 0.0
    deficit_sem_art15_ha: float = 0.0
    deficit_com_art15_ha: float = 0.0
    deficit_final_ha: float = 0.0
    usa_art15: bool = False
    usa_art67: bool = False
    situacao: str = ""
    notas: list[str] = field(default_factory=list)


def percentuais(
    imovel: BaseGeometry,
    biomas: list[dict],
    amz: dict,
    cobertura: Cobertura,
) -> tuple[float, list[dict]]:
    """Percentual ponderado pela área de cada situação (bioma x Amazônia Legal)."""
    R = regras()["reserva_legal"]
    area_total = geo.area_ha(imovel)
    if area_total == 0:
        return 0.0, []
    comp = []
    al_geom = amz.get("geom", geo.VAZIO) if amz.get("dentro") else geo.VAZIO
    for b in biomas or [{"nome": None, "geom": imovel}]:
        g = b["geom"]
        dentro = geo.inter(g, al_geom) if not al_geom.is_empty else geo.VAZIO
        fora = geo.menos(g, dentro)
        a_fora = geo.area_ha(fora)
        if a_fora > 0:
            comp.append({"situacao": f"{b['nome'] or 'bioma não identificado'}, fora da Amazônia Legal",
                         "area_ha": a_fora, "pct": R["demais_regioes"]})
        a_dentro = geo.area_ha(dentro)
        if a_dentro <= 0:
            continue
        if b["nome"] == "Amazônia":
            nf = geo.area_ha(geo.inter(dentro, cobertura.remanescente_nao_florestal))
            if nf > 0:
                comp.append({"situacao": "Amazônia Legal, vegetação não florestal (PRODES); tratada como cerrado",
                             "area_ha": nf, "pct": R["amazonia_legal"]["cerrado"], "conferir": True})
            comp.append({"situacao": "Amazônia Legal, área de floresta", "area_ha": a_dentro - nf,
                         "pct": R["amazonia_legal"]["floresta"]})
        elif b["nome"] in ("Cerrado", "Pantanal"):
            comp.append({"situacao": f"Amazônia Legal, {b['nome'].lower()} (área de cerrado)", "area_ha": a_dentro,
                         "pct": R["amazonia_legal"]["cerrado"], "conferir": b["nome"] == "Pantanal"})
        else:
            comp.append({"situacao": f"Amazônia Legal, {b['nome']}", "area_ha": a_dentro,
                         "pct": R["amazonia_legal"]["campos_gerais"], "conferir": True})
    soma = sum(c["area_ha"] for c in comp) or area_total
    pct = sum(c["area_ha"] * c["pct"] for c in comp) / soma
    for c in comp:
        c["area_ha"] = round(c["area_ha"], 4)
    return round(pct, 4), comp


def _cortar(mancha: BaseGeometry, alvo_ha: float, semente: BaseGeometry, proj: geo.Projetor) -> BaseGeometry:
    """Parte da mancha com `alvo_ha`, crescendo a partir da semente (busca binária na distância)."""
    mm = proj.m(mancha)
    sm = proj.m(semente) if not semente.is_empty else mm.representative_point()
    lo, hi = 0.0, max(mm.bounds[2] - mm.bounds[0], mm.bounds[3] - mm.bounds[1]) * 1.5 + 1
    melhor = geo.VAZIO
    for _ in range(30):
        d = (lo + hi) / 2
        peca = geo.so_poligonal(mm.intersection(sm.buffer(d, quad_segs=8)))
        a = geo.area_ha(proj.g(peca))
        if a > alvo_ha:
            hi = d
        else:
            lo, melhor = d, peca
        if abs(a - alvo_ha) <= max(alvo_ha * TOL, 0.0005):
            melhor = peca
            break
    return proj.g(melhor) if not melhor.is_empty else geo.VAZIO


def _escolher(disponivel: BaseGeometry, alvo_ha: float, app: BaseGeometry, proj: geo.Projetor) -> BaseGeometry:
    perto_app = geo.buffer_m(app, 5, proj) if not app.is_empty else geo.VAZIO
    manchas = geo.poligonos(disponivel)
    manchas.sort(key=lambda p: (0 if (not perto_app.is_empty and p.intersects(perto_app)) else 1, -geo.area_ha(p)))
    escolhidas: list[BaseGeometry] = []
    total = 0.0
    for p in manchas:
        a = geo.area_ha(p)
        if total + a <= alvo_ha * (1 + TOL):
            escolhidas.append(p)
            total += a
        else:
            semente = geo.uniao(escolhidas + ([app] if not app.is_empty else []))
            semente = geo.inter(geo.buffer_m(p, 2, proj), semente) if not semente.is_empty else geo.VAZIO
            escolhidas.append(_cortar(p, alvo_ha - total, semente, proj))
            total = alvo_ha
        if total >= alvo_ha * (1 - TOL):
            break
    return geo.limpar(geo.uniao(escolhidas), proj, 10)


def _crescer(alvo_ha: float, origem: BaseGeometry, permitido: BaseGeometry, proj: geo.Projetor) -> BaseGeometry:
    """Área a recompor encostada na vegetação existente, dentro do permitido."""
    if alvo_ha <= 0 or permitido.is_empty:
        return geo.VAZIO
    if geo.area_ha(permitido) <= alvo_ha:
        return permitido
    pm = proj.m(permitido)
    om = proj.m(origem) if not origem.is_empty else pm.representative_point()
    lo, hi = 0.0, max(pm.bounds[2] - pm.bounds[0], pm.bounds[3] - pm.bounds[1]) * 2 + 1
    melhor = geo.VAZIO
    for _ in range(30):
        d = (lo + hi) / 2
        peca = geo.so_poligonal(pm.intersection(om.buffer(d, quad_segs=8)))
        a = geo.area_ha(proj.g(peca))
        if a > alvo_ha:
            hi = d
        else:
            lo, melhor = d, peca
        if abs(a - alvo_ha) <= max(alvo_ha * TOL, 0.0005):
            melhor = peca
            break
    return geo.limpar(proj.g(melhor), proj, 10) if not melhor.is_empty else geo.VAZIO


def calcular(
    imovel: BaseGeometry,
    biomas: list[dict],
    amz: dict,
    cobertura: Cobertura,
    app: ResultadoAPP,
    n_mf_2008: float,
    proj: geo.Projetor,
    servidao_ha: float = 0.0,
    permitir_art15: bool = True,
) -> ReservaLegal:
    R = regras()["reserva_legal"]
    area = geo.area_ha(imovel)
    base = max(area - servidao_ha, 0.0)
    pct, comp = percentuais(imovel, biomas, amz, cobertura)
    rl_min = base * pct / 100
    disponivel = geo.limpar(geo.menos(cobertura.remanescente, app.total), proj, 100)
    disp_ha = geo.area_ha(disponivel)
    rem_ha = geo.area_ha(cobertura.remanescente)
    app_ha = geo.area_ha(app.total)
    # Art. 15, II: só entra no cômputo a APP conservada ou em processo de recuperação. A APP em
    # área consolidada fora da faixa de recomposição do art. 61-A continua em uso e não conta.
    app_comput = geo.uniao([app.vegetada, app.recompor_61a, app.recompor_pos_2008])
    app_comput_ha = geo.area_ha(app_comput)
    rl = ReservaLegal(
        base_calculo_ha=round(base, 4),
        percentual=pct,
        composicao_percentual=comp,
        rl_minima_ha=round(rl_min, 4),
        remanescente_ha=round(rem_ha, 4),
        remanescente_fora_app_ha=round(disp_ha, 4),
        app_ha=round(app_ha, 4),
        app_computavel_ha=round(app_comput_ha, 4),
    )
    if not cobertura.classificada:
        rl.situacao = "não calculada: a cobertura do solo não foi classificada (PRODES indisponível)"
        return rl

    rl.deficit_sem_art15_ha = round(max(rl_min - disp_ha, 0.0), 4)
    rl.deficit_com_art15_ha = round(max(rl_min - disp_ha - app_comput_ha, 0.0), 4)

    if disp_ha >= rl_min * (1 - TOL):
        rl.rl_proposta = _escolher(disponivel, rl_min, app.total, proj)
        rl.excedente_ha = round(max(disp_ha - geo.area_ha(rl.rl_proposta), 0.0), 4)
        rl.situacao = "remanescente fora de APP suficiente: RL proposta sem déficit"
        if rl.excedente_ha > 0.01:
            rl.notas.append(
                f"Há {rl.excedente_ha:.2f} ha de vegetação nativa além da RL mínima: pode virar Cota de Reserva "
                "Ambiental, servidão ambiental ou compensação para outro imóvel (art. 15, §2º, e art. 44)."
            )
    else:
        rl.rl_proposta = disponivel
        veg2008_fora_app = geo.limpar(geo.menos(cobertura.vegetacao_2008, app.total), proj, 100)
        if n_mf_2008 <= R["limite_mf_art67"]:
            rl.usa_art67 = True
            rl.rl_proposta = veg2008_fora_app
            rl.deficit_final_ha = 0.0
            pos = geo.inter(veg2008_fora_app, cobertura.antropizada_pos_2008)
            rl.rl_recompor = pos
            rl.situacao = (
                "imóvel de até 4 módulos fiscais: a RL é a vegetação nativa existente em 22/07/2008 (art. 67), "
                "sem déficit a compensar"
            )
            if not pos.is_empty:
                rl.notas.append(
                    f"{geo.area_ha(pos):.2f} ha da RL foram desmatados depois de 22/07/2008 e precisam ser recompostos: "
                    "o art. 67 só alcança a vegetação que existia naquela data."
                )
        elif permitir_art15 and app_comput_ha > 0:
            rl.usa_art15 = True
            rl.deficit_final_ha = rl.deficit_com_art15_ha
            rl.situacao = (
                "remanescente fora de APP insuficiente: proposta usa o cômputo da APP na RL (art. 15)"
                + (f"; ainda faltam {rl.deficit_final_ha:.2f} ha" if rl.deficit_final_ha > 0 else "")
            )
            em_recuperacao = app_comput_ha - geo.area_ha(app.vegetada)
            rl.notas.append(
                f"Cômputo da APP na RL: {app_comput_ha:.2f} ha, dos quais {geo.area_ha(app.vegetada):.2f} ha com "
                f"vegetação nativa e {em_recuperacao:.2f} ha a recompor. Só vale se a APP estiver conservada ou em "
                "recuperação comprovada, se não houver conversão de novas áreas e se o proprietário pedir no CAR "
                "(art. 15, I a III)."
            )
        else:
            rl.deficit_final_ha = rl.deficit_sem_art15_ha
            rl.situacao = f"déficit de RL de {rl.deficit_final_ha:.2f} ha"
        if rl.deficit_final_ha > 0:
            permitido = geo.menos(
                geo.uniao([cobertura.consolidada, cobertura.antropizada_pos_2008]), geo.uniao([app.total, cobertura.agua])
            )
            origem = geo.uniao([rl.rl_proposta, app.total])
            rl.rl_recompor = geo.uniao([rl.rl_recompor, _crescer(rl.deficit_final_ha, origem, permitido, proj)])
            rl.notas.append(
                "A área 'RL a recompor' é uma sugestão encostada na vegetação existente. Alternativas: "
                "regeneração natural, plantio ou compensação fora do imóvel no mesmo bioma (art. 66)."
            )
    rl.rl_proposta_ha = round(geo.area_ha(rl.rl_proposta), 4)
    if any(c.get("conferir") for c in comp):
        rl.notas.append("O percentual depende da fitofisionomia original (floresta, cerrado ou campos gerais): confira.")
    return rl
