"""Sugestão de servidão administrativa (infraestrutura pública) a partir da base cartográfica.

A largura real é a faixa de domínio ou de servidão do documento do DNIT, DER,
concessionária ou do decreto de utilidade pública. Aqui só se desenha uma faixa
típica para o analista não esquecer de declarar.
"""
from __future__ import annotations

from shapely.geometry.base import BaseGeometry

from .. import geo
from . import regras


def _classe(p: dict) -> tuple[str, str] | None:
    t = p.get("_tipo")
    if t == "rodovia":
        adm = f"{p.get('administracao', '')} {p.get('jurisdicao', '')}"
        tipo = p.get("tipotrechorod", "")
        if "Federal" in adm:
            return "rodovia_federal_m", f"Rodovia federal {p.get('codtrechorodov') or ''}".strip()
        if "Estadual" in adm or "Concession" in adm or tipo in ("Rodovia", "Auto-estrada"):
            return "rodovia_estadual_m", f"Rodovia {p.get('codtrechorodov') or ''}".strip()
        return None  # estradas vicinais e caminhos: não são servidão declarada
    if t == "ferrovia":
        return "ferrovia_m", p.get("nome") or "Ferrovia"
    if t == "energia":
        if (p.get("especie") or "").startswith("Transmiss"):
            return "linha_transmissao_m", "Linha de transmissão de energia"
        return None
    if t == "duto":
        return "duto_m", f"Duto ({p.get('mattransp') or 'material não informado'})"
    return None


def sugerir(infra: list[tuple[BaseGeometry, dict]], imovel: BaseGeometry, proj: geo.Projetor):
    S = regras()["servidao_estimada"]
    feicoes = []
    for g, p in infra:
        c = _classe(p)
        if not c:
            continue
        chave, rotulo = c
        faixa = S[chave]
        pol = geo.limpar(geo.inter(geo.buffer_m(g, faixa, proj), imovel), proj, 50)
        if pol.is_empty:
            continue
        feicoes.append((pol, {
            "descricao": rotulo,
            "faixa_estimada_por_lado_m": faixa,
            "fonte": "IBGE (base cartográfica) + faixa típica",
            "obs": "largura estimada: substituir pela faixa do documento oficial",
        }))
    return feicoes
