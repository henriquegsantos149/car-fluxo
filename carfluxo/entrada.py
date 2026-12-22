"""Leitura do perímetro do imóvel: código do CAR, GeoJSON, KML/KMZ, shapefile (.zip), GeoPackage ou WKT.

Tudo sai como (Multi)Polygon em SIRGAS 2000 geográfico (EPSG:4674). Os avisos
registram cada correção feita no desenho, para o analista saber o que mudou.
"""
from __future__ import annotations

import io
import json
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import shapely
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from shapely import wkt as shp_wkt
from shapely.geometry import Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from . import geo

RE_CODIGO_CAR = re.compile(r"^([A-Z]{2})-(\d{7})-([0-9A-F]{32})$")
BBOX_BRASIL = (-74.2, -34.0, -28.6, 5.5)
_MAX_DESCOMPACTADO = 200 * 1024 * 1024  # 200 MB: perímetro de imóvel nunca chega perto disso
_PARTES_SHP = (".shp", ".shx", ".dbf", ".prj", ".cpg")


class EntradaInvalida(ValueError):
    pass


@dataclass
class Entrada:
    geom: BaseGeometry  # EPSG:4674
    origem: str  # "codigo_car", "geojson", "kml", "shapefile", "gpkg", "wkt", "desenho"
    nome_arquivo: str | None = None
    cod_imovel: str | None = None
    atributos_sicar: dict = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)


def normalizar_codigo(texto: str) -> str | None:
    t = texto.strip().upper().replace(" ", "")
    t = t.replace(".", "")
    return t if RE_CODIGO_CAR.match(t) else None


# ---------------------------------------------------------------- leitura


def de_texto(texto: str) -> Entrada:
    """Código do CAR, GeoJSON ou WKT colado num campo de texto."""
    t = texto.strip()
    cod = normalizar_codigo(t)
    if cod:
        from .fontes import sicar

        return sicar.entrada_por_codigo(cod)
    if t.startswith("{"):
        try:
            av: list[str] = []
            return _finalizar(_geojson_para_geom(json.loads(t), av), "geojson", avisos_leitura=av)
        except json.JSONDecodeError as e:
            raise EntradaInvalida(f"GeoJSON inválido: {e}") from e
    if re.match(r"^\s*(MULTI)?POLYGON", t, re.IGNORECASE):
        return _finalizar(shp_wkt.loads(t), "wkt")
    raise EntradaInvalida(
        "Não reconheci o texto. Use um código do CAR (ex.: RJ-3305406-77E7693004F54E9498DEBFF9D43E11D9), "
        "um GeoJSON ou um WKT de polígono."
    )


def de_arquivo(nome: str, conteudo: bytes, epsg: int | None = None) -> Entrada:
    ext = Path(nome).suffix.lower()
    av: list[str] = []  # correções feitas na leitura, para o analista saber
    if ext in (".geojson", ".json"):
        try:
            obj = json.loads(conteudo.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise EntradaInvalida(f"Arquivo GeoJSON inválido: {e}") from e
        g = _geojson_para_geom(obj, av)
        crs = (obj.get("crs") or {}).get("properties", {}).get("name") if isinstance(obj, dict) else None
        if crs and not any(c in crs for c in ("4674", "4326", "CRS84")):
            g = _reprojetar(g, CRS.from_user_input(crs))
        return _finalizar(g, "geojson", nome, avisos_leitura=av)
    if ext == ".kml":
        return _finalizar(_kml_para_geom(conteudo, av), "kml", nome, avisos_leitura=av)
    if ext == ".kmz":
        try:
            with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
                kmls = [i for i in z.infolist() if i.filename.lower().endswith(".kml")]
                if not kmls:
                    raise EntradaInvalida("O KMZ não tem arquivo .kml dentro.")
                if kmls[0].file_size > _MAX_DESCOMPACTADO:
                    raise EntradaInvalida("O KML dentro do KMZ é grande demais para um perímetro de imóvel.")
                kml = z.read(kmls[0])
        except zipfile.BadZipFile as e:
            raise EntradaInvalida("O KMZ está corrompido ou não é um arquivo compactado.") from e
        return _finalizar(_kml_para_geom(kml, av), "kml", nome, avisos_leitura=av)
    if ext in (".zip", ".gpkg", ".shp"):
        return _finalizar(_ogr_para_geom(nome, conteudo, epsg, av), "gpkg" if ext == ".gpkg" else "shapefile", nome,
                          avisos_leitura=av)
    raise EntradaInvalida(f"Formato {ext} não suportado. Envie .geojson, .kml, .kmz, .zip (shapefile) ou .gpkg.")


def de_geojson_desenho(obj: dict) -> Entrada:
    av: list[str] = []
    return _finalizar(_geojson_para_geom(obj, av), "desenho", avisos_leitura=av)


# ---------------------------------------------------------------- formatos


def _geojson_para_geom(obj, avisos: list[str] | None = None) -> BaseGeometry:
    if isinstance(obj, dict) and obj.get("type") == "FeatureCollection":
        geoms = [shape(f["geometry"]) for f in obj.get("features", []) if f.get("geometry")]
    elif isinstance(obj, dict) and obj.get("type") == "Feature":
        geoms = [shape(obj["geometry"])]
    elif isinstance(obj, dict) and "type" in obj:
        geoms = [shape(obj)]
    else:
        raise EntradaInvalida("GeoJSON sem geometria.")
    return _juntar(geoms, avisos)


def _kml_para_geom(conteudo: bytes, avisos: list[str] | None = None) -> BaseGeometry:
    try:
        raiz = ET.fromstring(conteudo)
    except ET.ParseError as e:
        raise EntradaInvalida(f"KML inválido: {e}") from e

    def coords(el) -> list[tuple[float, float]]:
        txt = (el.text or "").strip()
        pts = []
        for tok in txt.split():
            partes = tok.split(",")
            if len(partes) >= 2:
                pts.append((float(partes[0]), float(partes[1])))
        return pts

    polis = []
    for pol in raiz.iter():
        if not pol.tag.endswith("Polygon"):
            continue
        ext, furos = None, []
        for el in pol.iter():
            if el.tag.endswith("outerBoundaryIs"):
                c = next((x for x in el.iter() if x.tag.endswith("coordinates")), None)
                ext = coords(c) if c is not None else None
            elif el.tag.endswith("innerBoundaryIs"):
                c = next((x for x in el.iter() if x.tag.endswith("coordinates")), None)
                if c is not None:
                    furos.append(coords(c))
        if ext and len(ext) >= 3:
            polis.append(Polygon(ext, [f for f in furos if len(f) >= 3]))
    if not polis:
        # Perímetro desenhado como linha fechada (comum no Google Earth).
        for ls in raiz.iter():
            if ls.tag.endswith("LineString") or ls.tag.endswith("LinearRing"):
                c = next((x for x in ls.iter() if x.tag.endswith("coordinates")), None)
                pts = coords(c) if c is not None else []
                if len(pts) >= 4 and shapely.Point(pts[0]).distance(shapely.Point(pts[-1])) < 1e-4:
                    polis.append(Polygon(pts))
    if not polis:
        raise EntradaInvalida("O KML não tem polígono (nem linha fechada) com o perímetro do imóvel.")
    return _juntar(polis, avisos)


def _ogr_para_geom(nome: str, conteudo: bytes, epsg: int | None, avisos: list[str] | None = None) -> BaseGeometry:
    import pyogrio

    with tempfile.TemporaryDirectory() as tmp:
        caminho = Path(tmp) / ("entrada" + Path(nome).suffix.lower())
        caminho.write_bytes(conteudo)
        if caminho.suffix == ".zip":
            alvo = _extrair_shapefile(caminho, Path(tmp) / "shp")
        else:
            alvo = caminho
        try:
            info = pyogrio.read_info(alvo)
            _meta, geoms_wkb = _ler_ogr(alvo)
        except Exception as e:  # erro do GDAL traz o caminho temporário; a mensagem fica genérica
            raise EntradaInvalida(
                "Não consegui ler o arquivo. Confira se ele abre no QGIS e se o shapefile foi compactado com "
                ".shp, .shx, .dbf e .prj juntos."
            ) from e
        crs_txt = info.get("crs")
    geoms = [shapely.from_wkb(w) for w in geoms_wkb if w is not None]
    if not geoms:
        raise EntradaInvalida("O arquivo não tem feições com geometria.")
    g = _juntar(geoms, avisos)
    if crs_txt:
        try:
            crs = CRS.from_user_input(crs_txt)
        except CRSError as e:
            raise EntradaInvalida("O sistema de coordenadas do arquivo (.prj) não foi reconhecido.") from e
    elif epsg:
        try:
            crs = CRS.from_epsg(epsg)
        except CRSError as e:
            raise EntradaInvalida(f"EPSG {epsg} não reconhecido. Ex.: 31983 para SIRGAS 2000 / UTM 23S.") from e
    else:
        x0, y0, x1, y1 = g.bounds
        if -180 <= x0 <= 180 and -90 <= y0 <= 90 and -180 <= x1 <= 180 and -90 <= y1 <= 90:
            crs = CRS.from_epsg(4674)
        else:
            raise EntradaInvalida(
                "O shapefile não tem .prj e as coordenadas parecem projetadas (UTM). "
                "Informe o EPSG (ex.: 31983 para SIRGAS 2000 / UTM 23S)."
            )
    return _reprojetar(g, crs)


def _extrair_shapefile(zip_: Path, destino: Path) -> Path:
    """Extrai só as partes do primeiro shapefile do .zip, com nomes fixos (sem caminhos vindos do arquivo)."""
    try:
        with zipfile.ZipFile(zip_) as z:
            membros = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
            shps = [i for i in membros if i.filename.lower().endswith(".shp")]
            if not shps:
                raise EntradaInvalida("O .zip não tem shapefile (.shp).")
            raiz = shps[0].filename[:-4].lower()
            partes = {i.filename[-4:].lower(): i for i in membros
                      if i.filename[:-4].lower() == raiz and i.filename[-4:].lower() in _PARTES_SHP}
            faltando = [e for e in (".shx", ".dbf") if e not in partes]
            if faltando:
                raise EntradaInvalida(f"O shapefile está incompleto: faltam {', '.join(faltando)} no .zip.")
            if sum(i.file_size for i in partes.values()) > _MAX_DESCOMPACTADO:
                raise EntradaInvalida("O shapefile é grande demais para um perímetro de imóvel.")
            destino.mkdir(parents=True, exist_ok=True)
            for ext, info in partes.items():
                (destino / f"imovel{ext}").write_bytes(z.read(info))
    except zipfile.BadZipFile as e:
        raise EntradaInvalida("O .zip está corrompido ou não é um arquivo compactado.") from e
    return destino / "imovel.shp"


def _ler_ogr(alvo: Path):
    import pyogrio

    res = pyogrio.raw.read(alvo, read_geometry=True)
    meta, _fids, geometria = res[0], res[1], res[2]
    return meta, geometria


def _reprojetar(g: BaseGeometry, crs: CRS) -> BaseGeometry:
    alvo = CRS.from_epsg(4674)
    if crs.equals(alvo) or crs.equals(CRS.from_epsg(4326)):
        return g  # WGS 84 e SIRGAS 2000 diferem em centímetros: o SICAR aceita os dois.
    t = Transformer.from_crs(crs, alvo, always_xy=True).transform
    return shapely.transform(g, t, interleaved=False)


def _juntar(geoms: list[BaseGeometry], avisos: list[str] | None = None) -> BaseGeometry:
    polis = []
    for g in geoms:
        if avisos is not None and g is not None and not g.is_empty and not g.is_valid:
            avisos.append(f"Perímetro corrigido automaticamente ({shapely.is_valid_reason(g)}). Confira o desenho no mapa.")
        g = geo.valida(g)
        if g.geom_type in ("LineString", "LinearRing") and g.is_ring:
            g = Polygon(g.coords)
        polis.extend(geo.poligonos(g))
    if not polis:
        raise EntradaInvalida("Não há polígono na entrada (só pontos ou linhas).")
    return unary_union(polis)


# ---------------------------------------------------------------- conferência


def _finalizar(g: BaseGeometry, origem: str, nome: str | None = None, avisos_leitura: list[str] | None = None,
               **kw) -> Entrada:
    avisos: list[str] = list(avisos_leitura or [])
    if shapely.get_coordinate_dimension(g) == 3:
        g = shapely.force_2d(g)
        avisos.append("Coordenada Z (altitude) descartada: o SICAR usa só latitude e longitude.")
    if not g.is_valid:
        motivo = shapely.is_valid_reason(g)
        g = geo.so_poligonal(shapely.make_valid(g))
        avisos.append(f"Perímetro corrigido automaticamente ({motivo}). Confira o desenho no mapa.")
    g = geo.so_poligonal(g)
    if g.is_empty:
        raise EntradaInvalida("O perímetro ficou vazio depois da validação.")
    x0, y0, x1, y1 = g.bounds
    bx0, by0, bx1, by1 = BBOX_BRASIL
    if x0 < bx0 or x1 > bx1 or y0 < by0 or y1 > by1:
        if -90 <= x0 <= 90 and -180 <= y0 <= 180 and bx0 <= y0 <= bx1:
            raise EntradaInvalida("As coordenadas parecem invertidas (latitude no lugar da longitude).")
        raise EntradaInvalida("O perímetro está fora do território brasileiro.")
    n_partes = len(geo.poligonos(g))
    if n_partes > 1:
        avisos.append(
            f"O perímetro tem {n_partes} partes separadas. O SICAR aceita imóvel com mais de uma gleba, "
            "mas confira se todas pertencem ao mesmo imóvel (mesma matrícula ou posse)."
        )
    area = geo.area_ha(g)
    if area < 0.01:
        raise EntradaInvalida(f"Área de {area:.4f} ha: pequena demais para um imóvel rural. Confira as unidades.")
    n_vert = shapely.get_num_coordinates(g)
    if n_vert < 4:
        raise EntradaInvalida("O perímetro precisa de pelo menos três vértices.")
    return Entrada(geom=g, origem=origem, nome_arquivo=nome, avisos=avisos, **kw)
