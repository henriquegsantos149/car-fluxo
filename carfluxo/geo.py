"""Utilitários geométricos: projeção métrica local, área geodésica e limpeza.

Convenção do sistema: toda geometria que entra e sai está em SIRGAS 2000
geográfico (EPSG:4674), como pede o SICAR. Buffers e recortes são feitos na
zona UTM SIRGAS 2000 do centroide do imóvel; áreas são geodésicas (elipsoide
GRS80), o que independe de projeção.
"""
from __future__ import annotations

from dataclasses import dataclass

import shapely
from pyproj import CRS, Geod, Transformer
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

GEOD = Geod(ellps="GRS80")
VAZIO = GeometryCollection()


def epsg_utm_sirgas(lon: float, lat: float) -> int:
    """EPSG da zona UTM SIRGAS 2000 que contém o ponto (zonas 18 a 25)."""
    zona = int((lon + 180) // 6) + 1
    zona = min(max(zona, 18), 25)
    if lat < 0:
        return 31960 + zona  # 31978 = 18S ... 31985 = 25S
    return 31954 + min(zona, 22)  # 31972 = 18N ... 31976 = 22N


@dataclass
class Projetor:
    """Leva geometrias de EPSG:4674 para a UTM local e de volta."""

    epsg: int

    def __post_init__(self):
        geo, utm = CRS.from_epsg(4674), CRS.from_epsg(self.epsg)
        self._ida = Transformer.from_crs(geo, utm, always_xy=True).transform
        self._volta = Transformer.from_crs(utm, geo, always_xy=True).transform

    @classmethod
    def para(cls, geom: BaseGeometry) -> Projetor:
        c = geom.centroid
        return cls(epsg_utm_sirgas(c.x, c.y))

    def m(self, geom: BaseGeometry) -> BaseGeometry:
        return shapely.transform(geom, self._ida, interleaved=False) if not geom.is_empty else geom

    def g(self, geom: BaseGeometry) -> BaseGeometry:
        return shapely.transform(geom, self._volta, interleaved=False) if not geom.is_empty else geom


def area_ha(geom: BaseGeometry) -> float:
    """Área geodésica em hectares de uma geometria em graus (EPSG:4674)."""
    if geom is None or geom.is_empty:
        return 0.0
    total = 0.0
    for p in poligonos(geom):
        a, _ = GEOD.geometry_area_perimeter(shapely.geometry.polygon.orient(p, 1.0))
        total += abs(a)
    return total / 10_000


def perimetro_m(geom: BaseGeometry) -> float:
    total = 0.0
    for p in poligonos(geom):
        _, per = GEOD.geometry_area_perimeter(p)
        total += abs(per)
    return total


def comprimento_m(geom: BaseGeometry) -> float:
    if geom is None or geom.is_empty:
        return 0.0
    return float(GEOD.geometry_length(geom))


def poligonos(geom: BaseGeometry) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    if hasattr(geom, "geoms"):
        out: list[Polygon] = []
        for g in geom.geoms:
            out.extend(poligonos(g))
        return out
    return []


def so_poligonal(geom: BaseGeometry) -> BaseGeometry:
    """Descarta pontos e linhas que sobram de interseções."""
    ps = poligonos(geom)
    if not ps:
        return VAZIO
    return ps[0] if len(ps) == 1 else MultiPolygon(ps)


def valida(geom: BaseGeometry) -> BaseGeometry:
    if geom is None or geom.is_empty:
        return VAZIO
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    return geom


def limpar(geom: BaseGeometry, proj: Projetor, min_m2: float = 1.0) -> BaseGeometry:
    """Valida, mantém só a parte poligonal e remove fragmentos menores que min_m2."""
    geom = so_poligonal(valida(geom))
    if geom.is_empty:
        return VAZIO
    partes = [p for p in poligonos(geom) if proj.m(p).area >= min_m2]
    if not partes:
        return VAZIO
    return so_poligonal(unary_union(partes))


def uniao(geoms) -> BaseGeometry:
    geoms = [g for g in geoms if g is not None and not g.is_empty]
    if not geoms:
        return VAZIO
    return unary_union([valida(g) for g in geoms])


def inter(a: BaseGeometry, b: BaseGeometry) -> BaseGeometry:
    if a.is_empty or b.is_empty:
        return VAZIO
    return so_poligonal(valida(a).intersection(valida(b)))


def menos(a: BaseGeometry, b: BaseGeometry) -> BaseGeometry:
    if a.is_empty:
        return VAZIO
    if b.is_empty:
        return a
    return so_poligonal(valida(a).difference(valida(b)))


def buffer_m(geom: BaseGeometry, metros: float, proj: Projetor) -> BaseGeometry:
    if geom.is_empty or metros <= 0:
        return VAZIO
    return proj.g(proj.m(geom).buffer(metros, quad_segs=8))


def como_multi(geom: BaseGeometry) -> BaseGeometry:
    if isinstance(geom, Polygon):
        return MultiPolygon([geom])
    return geom


def para_geojson(geom: BaseGeometry) -> dict | None:
    if geom is None or geom.is_empty:
        return None
    return mapping(geom)


def de_geojson(obj: dict) -> BaseGeometry:
    return shape(obj)


def arredondar(geom: BaseGeometry, casas: int = 8) -> BaseGeometry:
    """8 casas decimais em graus ~ 1 mm; evita arquivos inchados."""
    return shapely.set_precision(geom, 10 ** -casas) if not geom.is_empty else geom
