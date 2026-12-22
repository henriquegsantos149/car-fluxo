"""Geometrias sintéticas com resultado conhecido de cabeça.

O imóvel de teste é um quadrado de 1 km x 1 km (100 ha) perto de Brasília, desenhado em
SIRGAS 2000 / UTM 23S e convertido para EPSG:4674, como chega do usuário.
"""
from __future__ import annotations

import pytest
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, Point, box

from carfluxo import geo

EPSG_UTM = 31983
X0, Y0 = 190_000.0, 8_250_000.0  # perto de Brasília (zona 23S)
LADO = 1000.0

_para_geo = Transformer.from_crs(EPSG_UTM, 4674, always_xy=True).transform


def em_graus(g):
    return shapely.transform(g, _para_geo, interleaved=False)


@pytest.fixture
def proj():
    return geo.Projetor(EPSG_UTM)


@pytest.fixture
def imovel():
    return em_graus(box(X0, Y0, X0 + LADO, Y0 + LADO))


@pytest.fixture
def metade_oeste():
    return em_graus(box(X0, Y0, X0 + LADO / 2, Y0 + LADO))


@pytest.fixture
def metade_leste():
    return em_graus(box(X0 + LADO / 2, Y0, X0 + LADO, Y0 + LADO))


@pytest.fixture
def rio_central():
    """Rio de até 10 m cortando o imóvel de norte a sul pelo meio, passando 200 m de cada lado."""
    meio = X0 + LADO / 2
    return em_graus(LineString([(meio, Y0 - 200), (meio, Y0 + LADO + 200)]))


@pytest.fixture
def nascente_central():
    return em_graus(Point(X0 + LADO / 2, Y0 + LADO / 2))
