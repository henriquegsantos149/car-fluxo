"""Classifica a hidrografia do IBGE nas feições de corpo d'água do SICAR.

- Polígono de rio: a largura média sai de 2 × área / perímetro (vale para
  trechos alongados) e define a classe (até 10 m, 10–50 m ...).
- Linha de drenagem fora de polígono: curso d'água até 10 m.
- Nascente: ponta solta de drenagem (sem ligação com outra linha nem com
  massa d'água). Com o relevo disponível, só a ponta mais alta do trecho conta.
- Lago natural, reservatório, vereda, manguezal, restinga e banhado vêm dos
  tipos da base cartográfica.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import LineString, MultiLineString, Point
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

from .. import geo
from ..fontes.ibge import Hidrografia
from . import regras

COSTEIROS = ("Oceano", "Baía", "Enseada")


@dataclass
class FeicoesHidro:
    escala: str
    por_tipo: dict[str, list[tuple[BaseGeometry, dict]]] = field(default_factory=dict)
    agua: BaseGeometry = geo.VAZIO  # superfície d'água (polígonos), no entorno
    costeiro: bool = False
    avisos: list[str] = field(default_factory=list)

    def add(self, tipo: str, g: BaseGeometry, props: dict) -> None:
        self.por_tipo.setdefault(tipo, []).append((g, props))


def _classe_largura(w: float) -> str:
    for f in regras()["app"]["cursos_dagua"]["faixas"]:
        if w <= f["ate_m"]:
            return f["feicao"]
    return "curso_acima_600m"


def _linhas(g: BaseGeometry) -> list[LineString]:
    if isinstance(g, LineString):
        return [g]
    if isinstance(g, MultiLineString):
        return list(g.geoms)
    if hasattr(g, "geoms"):
        return [x for x in g.geoms if isinstance(x, LineString)]
    return []


def classificar(
    h: Hidrografia,
    imovel: BaseGeometry,
    area_busca: BaseGeometry,
    biomas: list[str],
    proj: geo.Projetor,
    relevo=None,
) -> FeicoesHidro:
    out = FeicoesHidro(escala=h.escala)
    escala_txt = f"IBGE {h.escala}"
    agua = []

    # ---------------------------------------------------------- massas d'água
    for g, p in h.massas:
        tipo = p.get("tipomassadagua") or p.get("tipotrechomassa") or "Desconhecido"
        nome = p.get("nome")
        if tipo in COSTEIROS:
            if g.intersects(area_busca):
                out.costeiro = True
            continue
        g = geo.so_poligonal(g)
        if g.is_empty or not g.intersects(area_busca):
            continue
        agua.append(g)
        base = {"nome": nome, "tipo_ibge": tipo, "regime": p.get("regime"), "fonte": escala_txt}
        if tipo in ("Rio", "Canal"):
            if tipo == "Canal":
                out.avisos.append(
                    f"Canal mapeado ({nome or 'sem nome'}): canal artificial não gera APP de curso d'água; "
                    "confira se não é um rio retificado."
                )
                continue
            recorte = geo.inter(g, geo.buffer_m(area_busca, 200, proj))
            gm = proj.m(recorte)
            largura = 2 * gm.area / gm.length if gm.length else 0
            classe = _classe_largura(largura)
            if classe == "curso_ate_10m":
                classe = "curso_ate_10m_pol"
            out.add(classe, g, {**base, "largura_estimada_m": round(largura, 1)})
        elif tipo in ("Lago/Lagoa", "Laguna", "Meandro abandonado"):
            out.add("lago_natural", g, {**base, "area_espelho_ha": round(geo.area_ha(g), 3)})
        elif tipo in ("Represa/Açude",):
            out.add("reservatorio", g, {**base, "area_espelho_ha": round(geo.area_ha(g), 3)})
        else:
            out.add("lago_natural", g, {**base, "area_espelho_ha": round(geo.area_ha(g), 3),
                                        "obs": f"tipo IBGE '{tipo}': confirmar se é natural"})
    out.agua = geo.uniao(agua)

    # ---------------------------------------------------------- drenagem
    linhas: list[tuple[LineString, dict]] = []
    for g, p in h.drenagem:
        for ln in _linhas(g):
            linhas.append((ln, p))
    soltas = []
    for ln, p in linhas:
        if p.get("dentrodepoligono") == "Sim":
            continue  # eixo de rio já representado como polígono
        trecho_fora = ln.difference(out.agua) if not out.agua.is_empty else ln
        if trecho_fora.is_empty or not trecho_fora.intersects(area_busca):
            continue
        soltas.append((ln, p))
        out.add(
            "curso_ate_10m",
            trecho_fora,
            {
                "nome": p.get("nome"),
                "regime": p.get("regime"),
                "fonte": escala_txt,
                "largura_estimada_m": None,
                "obs": "largura não mapeada: assumida até 10 m pela representação em linha",
            },
        )

    # ---------------------------------------------------------- nascentes
    _nascentes(out, linhas, imovel, proj, relevo, escala_txt)

    # ---------------------------------------------------------- áreas úmidas, mangue, restinga
    cerrado = "Cerrado" in biomas
    for g, p in h.brejos:
        g = geo.so_poligonal(g)
        if g.is_empty or not g.intersects(area_busca):
            continue
        tipo = p.get("tipobrejopantano") or p.get("_camada")
        if cerrado:
            out.add("vereda", g, {"tipo_ibge": tipo, "fonte": escala_txt,
                                  "obs": "brejo em área de Cerrado: possível vereda (confirmar presença de buritis e solo encharcado)"})
        else:
            out.add("banhado", g, {"tipo_ibge": tipo, "fonte": escala_txt})
    for g, p in h.mangues:
        g = geo.so_poligonal(g)
        if not g.is_empty and g.intersects(area_busca):
            out.add("manguezal", g, {"fonte": escala_txt})
    for g, p in h.restingas:
        g = geo.so_poligonal(g)
        if not g.is_empty and g.intersects(area_busca):
            out.add("restinga", g, {"fonte": escala_txt})
    return out


def _nascentes(out: FeicoesHidro, linhas, imovel, proj, relevo, escala_txt) -> None:
    if not linhas:
        return
    # A APP de nascente (50 m) que cai no imóvel pode vir de nascente vizinha.
    zona = geo.buffer_m(imovel, 55, proj)
    lm = [proj.m(ln) for ln, _ in linhas]
    arvore = STRtree(lm)
    agua_m = proj.m(out.agua).buffer(5) if not out.agua.is_empty else None
    vistos = set()
    for i, (ln, p) in enumerate(linhas):
        if p.get("dentrodepoligono") == "Sim":
            continue
        coords = list(ln.coords)
        if len(coords) < 2:
            continue
        pontas = [Point(coords[0][:2]), Point(coords[-1][:2])]
        cotas = [_cota(relevo, pt) for pt in pontas]
        for k, pt in enumerate(pontas):
            if not zona.contains(pt):
                continue
            ptm = proj.m(pt)
            chave = (round(ptm.x), round(ptm.y))
            if chave in vistos:
                continue
            vizinhos = [j for j in arvore.query(ptm.buffer(1.0)) if j != i and lm[j].distance(ptm) < 1.0]
            if vizinhos:
                continue
            if agua_m is not None and agua_m.contains(ptm):
                continue
            outra = cotas[1 - k]
            if cotas[k] is not None and outra is not None and cotas[k] < outra:
                continue  # ponta mais baixa: é foz ou saída, não cabeceira
            vistos.add(chave)
            out.add(
                "nascente",
                pt,
                {
                    "regime": p.get("regime"),
                    "curso": p.get("nome"),
                    "fonte": f"{escala_txt} (cabeceira de drenagem)",
                    "cota_m": round(cotas[k], 1) if cotas[k] is not None else None,
                    "obs": "posição deduzida da cabeceira do traçado; confirmar em campo ou imagem",
                },
            )


def _cota(relevo, pt: Point) -> float | None:
    if relevo is None or getattr(relevo, "dem", None) is None:
        return None
    x0, dx, y1, dy = relevo.afim
    c = int((pt.x - x0) / dx)
    r = int((y1 - pt.y) / dy)
    dem = relevo.dem
    if 0 <= r < dem.shape[0] and 0 <= c < dem.shape[1]:
        janela = dem[max(r - 1, 0) : r + 2, max(c - 1, 0) : c + 2]
        v = float(np.nanmean(janela)) if np.isfinite(janela).any() else math.nan
        return None if math.isnan(v) else v
    return None
