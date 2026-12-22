"""Leitura do perímetro: formatos, correções e recusas."""
from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pyogrio
import pytest
import shapely
from shapely.geometry import box, mapping

from carfluxo import entrada, geo
from carfluxo.entrada import EntradaInvalida

from .conftest import LADO, X0, Y0, em_graus


def test_codigo_do_car_normalizado():
    assert entrada.normalizar_codigo(" rj-3305406-77e7693004f54e9498debff9d43e11d9 ") == \
        "RJ-3305406-77E7693004F54E9498DEBFF9D43E11D9"
    assert entrada.normalizar_codigo("RJ-3305406-123") is None


def test_wkt(imovel):
    e = entrada.de_texto(imovel.wkt)
    assert e.origem == "wkt"
    assert geo.area_ha(e.geom) == pytest.approx(100, rel=0.002)


def test_geojson_desenho(imovel):
    e = entrada.de_geojson_desenho(mapping(imovel))
    assert e.origem == "desenho" and not e.avisos


def test_poligono_invalido_e_corrigido_com_aviso():
    gravata = em_graus(shapely.Polygon([(X0, Y0), (X0 + LADO, Y0 + LADO), (X0 + LADO, Y0), (X0, Y0 + LADO)]))
    e = entrada.de_geojson_desenho(mapping(gravata))
    assert e.geom.is_valid
    assert any("corrigido" in a for a in e.avisos)


def test_coordenadas_invertidas_sao_recusadas(imovel):
    invertido = shapely.transform(imovel, lambda c: c[:, ::-1])
    with pytest.raises(EntradaInvalida, match="invertidas"):
        entrada.de_geojson_desenho(mapping(invertido))


def test_fora_do_brasil():
    with pytest.raises(EntradaInvalida, match="fora do território"):
        entrada.de_geojson_desenho(mapping(box(2.0, 48.0, 2.01, 48.01)))


def test_kml_com_poligono(imovel):
    coords = " ".join(f"{x},{y},0" for x, y in imovel.exterior.coords)
    kml = f"""<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark>
      <Polygon><outerBoundaryIs><LinearRing><coordinates>{coords}</coordinates></LinearRing></outerBoundaryIs></Polygon>
      </Placemark></Document></kml>"""
    e = entrada.de_arquivo("fazenda.kml", kml.encode())
    assert e.origem == "kml"
    assert geo.area_ha(e.geom) == pytest.approx(100, rel=0.002)


def _shp_zip(geom, crs: str | None) -> bytes:
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        shp = Path(tmp) / "perimetro.shp"
        pyogrio.raw.write(str(shp), np.array([shapely.to_wkb(geom)], dtype=object), [np.array([1])], ["id"],
                          driver="ESRI Shapefile", geometry_type="Polygon", crs=crs)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for f in Path(tmp).iterdir():
                z.write(f, f.name)
        return buf.getvalue()


def test_shapefile_utm_sem_prj_pede_epsg():
    utm = box(X0, Y0, X0 + LADO, Y0 + LADO)
    conteudo = _shp_zip(utm, None)
    with pytest.raises(EntradaInvalida, match="EPSG"):
        entrada.de_arquivo("perimetro.zip", conteudo)
    e = entrada.de_arquivo("perimetro.zip", conteudo, epsg=31983)
    assert geo.area_ha(e.geom) == pytest.approx(100, rel=0.002)


def test_shapefile_com_prj_e_reprojetado():
    utm = box(X0, Y0, X0 + LADO, Y0 + LADO)
    e = entrada.de_arquivo("perimetro.zip", _shp_zip(utm, "EPSG:31983"))
    x0, y0, _, _ = e.geom.bounds
    assert -48.5 < x0 < -47 and -16.5 < y0 < -15  # graus, perto de Brasília


def test_shapefile_incompleto():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("perimetro.shp", b"x")
    with pytest.raises(EntradaInvalida, match="incompleto"):
        entrada.de_arquivo("perimetro.zip", buf.getvalue())


@pytest.mark.parametrize("nome", ["perimetro.zip", "perimetro.kmz", "perimetro.gpkg"])
def test_arquivo_corrompido_vira_mensagem_clara(nome):
    with pytest.raises(EntradaInvalida) as erro:
        entrada.de_arquivo(nome, b"isto nao e um arquivo compactado nem um GeoPackage")
    assert "\\" not in str(erro.value) and "/tmp" not in str(erro.value)  # sem caminho temporário na mensagem


def test_shapefile_ilegivel_vira_mensagem_clara():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for ext in (".shp", ".shx", ".dbf"):
            z.writestr("perimetro" + ext, b"lixo")
    with pytest.raises(EntradaInvalida, match="Não consegui ler"):
        entrada.de_arquivo("perimetro.zip", buf.getvalue())


def test_shapefile_em_subpasta_do_zip_e_so_as_partes_dele():
    utm = box(X0, Y0, X0 + LADO, Y0 + LADO)
    original = zipfile.ZipFile(io.BytesIO(_shp_zip(utm, "EPSG:31983")))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for info in original.infolist():
            z.writestr("../../entregas/" + info.filename, original.read(info))  # nome hostil não sai do temporário
        z.writestr("leia-me.txt", b"outro arquivo que nao deve ser extraido")
    e = entrada.de_arquivo("perimetro.zip", buf.getvalue())
    assert geo.area_ha(e.geom) == pytest.approx(100, rel=0.002)


def test_epsg_desconhecido():
    utm = box(X0, Y0, X0 + LADO, Y0 + LADO)
    with pytest.raises(EntradaInvalida, match="não reconhecido"):
        entrada.de_arquivo("perimetro.zip", _shp_zip(utm, None), epsg=999999)


def test_geojson_feature_collection_com_duas_glebas(imovel):
    outra = em_graus(box(X0 + 2000, Y0, X0 + 2500, Y0 + 500))
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": mapping(imovel), "properties": {}},
        {"type": "Feature", "geometry": mapping(outra), "properties": {}},
    ]}
    e = entrada.de_arquivo("glebas.geojson", json.dumps(fc).encode())
    assert len(geo.poligonos(e.geom)) == 2
    assert any("2 partes" in a for a in e.avisos)
