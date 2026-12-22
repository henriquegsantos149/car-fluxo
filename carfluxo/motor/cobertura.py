"""Cobertura do solo no imóvel: remanescente, área consolidada e área antropizada após 22/07/2008.

Regra (Lei 12.651, art. 3º, IV): área consolidada é ocupação antrópica anterior a
22/07/2008. Com o PRODES:
- desmatado até o ano PRODES 2008 (inclui o acumulado)    -> área consolidada (candidata)
- desmatado a partir do ano PRODES 2009                    -> antropizada após 2008
- o resto, fora d'água                                     -> remanescente de vegetação nativa
O PRODES não mapeia regeneração: área desmatada antes de 2008 que voltou a ser
mata aparece como consolidada. Isso vai para a lista do analista.
"""
from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry.base import BaseGeometry

from .. import geo
from ..fontes.prodes import Prodes
from . import regras


@dataclass
class Cobertura:
    classificada: bool
    agua: BaseGeometry = geo.VAZIO
    remanescente: BaseGeometry = geo.VAZIO
    remanescente_nao_florestal: BaseGeometry = geo.VAZIO
    consolidada: BaseGeometry = geo.VAZIO
    antropizada_pos_2008: BaseGeometry = geo.VAZIO
    vegetacao_2008: BaseGeometry = geo.VAZIO  # remanescente + o que foi suprimido depois de 2008


def classificar(imovel: BaseGeometry, agua_hidro: BaseGeometry, prodes: Prodes | None, proj: geo.Projetor) -> Cobertura:
    minimo = regras()["limpeza"]["min_feicao_m2"]
    agua = geo.limpar(geo.inter(imovel, geo.uniao([agua_hidro, prodes.agua if prodes else geo.VAZIO])), proj, minimo)
    if prodes is None or prodes.registro is None or prodes.registro.status != "ok":
        return Cobertura(classificada=False, agua=agua)
    base = geo.menos(imovel, agua)
    pos = geo.limpar(geo.inter(base, prodes.pos_2008), proj, minimo)
    cons = geo.limpar(geo.menos(geo.inter(base, prodes.ate_2008), pos), proj, minimo)
    rem = geo.limpar(geo.menos(geo.menos(base, cons), pos), proj, minimo)
    nao_flo = geo.limpar(geo.inter(rem, prodes.nao_floresta), proj, minimo) if not prodes.nao_floresta.is_empty else geo.VAZIO
    return Cobertura(
        classificada=True,
        agua=agua,
        remanescente=rem,
        remanescente_nao_florestal=nao_flo,
        consolidada=cons,
        antropizada_pos_2008=pos,
        vegetacao_2008=geo.uniao([rem, pos]),
    )
