"""Exporta o pré-cadastro: shapefiles para o SICAR, KML, GeoPackage, GeoJSON, ficha e pacote .zip.

Estrutura de dados/processos/<id>/:
    sicar/NN_<feicao>.zip        um shapefile por feição do Módulo de Cadastro (EPSG:4674)
    kml/NN_<feicao>.kml          as mesmas feições em KML (o módulo web importa KML ou SHP)
    conferencia/conf_*.zip       camadas só para revisão (APP calculada, sobreposições ...)
    revisao.gpkg                 tudo num GeoPackage para abrir no QGIS
    camadas.geojson              tudo num GeoJSON (usado pelo mapa)
    resultado.json               números, fontes, pendências e ficha
    ficha.html                   ficha para imprimir ou salvar em PDF
    car_fluxo_<id>.zip           pacote com tudo acima
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unicodedata
import zipfile
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, mapping
from shapely.geometry.base import BaseGeometry

from . import geo
from .config import PROCESSOS
from .gerador import Resultado
from .motor.camadas import Camada


def _ascii(v) -> str:
    s = "" if v is None else str(v)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return s[:250]


def _explodir(cam: Camada) -> list[tuple[BaseGeometry, dict]]:
    """Uma feição por parte, com o tipo de geometria da camada."""
    out = []
    for g, p in cam.feicoes:
        if g is None or g.is_empty:
            continue
        if cam.tipo_geom == "Polygon":
            partes = geo.poligonos(g)
            if cam.id == "area_imovel":
                partes = [MultiPolygon(partes)] if len(partes) > 1 else partes
        elif cam.tipo_geom == "LineString":
            partes = [x for x in (g.geoms if hasattr(g, "geoms") else [g]) if isinstance(x, LineString)]
        else:
            partes = [x for x in (g.geoms if hasattr(g, "geoms") else [g]) if isinstance(x, Point)]
        for parte in partes:
            out.append((geo.arredondar(parte, 8), p))
    return out


def _campos(cam: Camada, feicoes) -> tuple[list[str], list[np.ndarray]]:
    nomes = ["id", "feicao", "area_ha", "comp_m", "fonte", "obs"]
    ids, feic, area, comp, fonte, obs = [], [], [], [], [], []
    for i, (g, p) in enumerate(feicoes, 1):
        ids.append(i)
        feic.append(_ascii(cam.sicar or cam.titulo))
        area.append(round(geo.area_ha(g), 4) if cam.tipo_geom == "Polygon" else 0.0)
        comp.append(round(geo.comprimento_m(g), 1) if cam.tipo_geom == "LineString" else 0.0)
        fonte.append(_ascii(p.get("fonte") or p.get("descricao")))
        obs.append(_ascii(p.get("obs") or p.get("nome") or p.get("rotulo") or p.get("situacao")))
    return nomes, [np.array(ids, dtype=np.int32), np.array(feic, dtype=object), np.array(area),
                   np.array(comp), np.array(fonte, dtype=object), np.array(obs, dtype=object)]


def _escrever(caminho: Path, cam: Camada, driver: str, layer: str | None = None, **opcoes) -> bool:
    import pyogrio

    feicoes = _explodir(cam)
    if not feicoes:
        return False
    nomes, dados = _campos(cam, feicoes)
    wkb = np.array([shapely.to_wkb(g) for g, _ in feicoes], dtype=object)
    tipo = {"Polygon": "MultiPolygon" if cam.id == "area_imovel" else "Polygon", "LineString": "LineString",
            "Point": "Point"}[cam.tipo_geom]
    if cam.id == "area_imovel":
        wkb = np.array([shapely.to_wkb(MultiPolygon(geo.poligonos(g))) for g, _ in feicoes], dtype=object)
    pyogrio.raw.write(str(caminho), wkb, dados, nomes, layer=layer or caminho.stem, driver=driver,
                      geometry_type=tipo, crs="EPSG:4674", **opcoes)
    return True


def _zip_shp(cam: Camada, destino: Path) -> Path | None:
    with tempfile.TemporaryDirectory() as tmp:
        shp = Path(tmp) / f"{cam.arquivo}.shp"
        if not _escrever(shp, cam, "ESRI Shapefile", encoding="UTF-8"):
            return None
        zp = destino / f"{cam.arquivo}.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(Path(tmp).iterdir()):
                z.write(f, f.name)
        return zp


def _nome_kml(t: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9]+", "_", _ascii(t)).strip("_")


def geojson(res: Resultado) -> dict:
    feats = []
    for cam in res.camadas.values():
        for g, p in cam.feicoes:
            if g is None or g.is_empty:
                continue
            props = {k: v for k, v in p.items() if isinstance(v, (str, int, float, bool)) or v is None}
            props.update({"camada": cam.id, "titulo": cam.titulo})
            feats.append({"type": "Feature", "geometry": mapping(geo.arredondar(g, 7)), "properties": props})
    return {"type": "FeatureCollection", "features": feats}


def catalogo_camadas(res: Resultado) -> list[dict]:
    return [
        {"id": c.id, "titulo": c.titulo, "grupo": c.grupo, "tipo": c.tipo_geom, "sicar": c.sicar,
         "arquivo": c.arquivo, "cor": c.cor, "status": c.status, "nota": c.nota, "n": len(c.feicoes),
         "area_ha": round(c.area_ha, 4), "comprimento_m": round(sum(geo.comprimento_m(g) for g, _ in c.feicoes), 1)
         if c.tipo_geom == "LineString" else None}
        for c in res.camadas.values() if not c.vazia
    ]


def exportar(res: Resultado, pasta: Path | None = None) -> Path:
    pasta = pasta or (PROCESSOS / res.id)
    for sub in ("sicar", "kml", "conferencia", "imagens"):
        if (pasta / sub).exists():
            shutil.rmtree(pasta / sub)
        (pasta / sub).mkdir(parents=True, exist_ok=True)

    arquivos = {"sicar": [], "kml": [], "conferencia": [], "imagens": sorted(n for n in res.imagens if n.endswith(".tif"))}
    for nome, conteudo in res.imagens.items():
        (pasta / "imagens" / nome).write_bytes(conteudo)
    gpkg = pasta / "revisao.gpkg"
    gpkg.unlink(missing_ok=True)
    for cam in res.camadas.values():
        if cam.vazia or not cam.arquivo:
            continue
        if cam.sicar:
            zp = _zip_shp(cam, pasta / "sicar")
            if zp:
                arquivos["sicar"].append(zp.name)
            kml = pasta / "kml" / f"{cam.arquivo}.kml"
            if _escrever(kml, cam, "KML", layer=_nome_kml(cam.titulo)):
                arquivos["kml"].append(kml.name)
        else:
            zp = _zip_shp(cam, pasta / "conferencia")
            if zp:
                arquivos["conferencia"].append(zp.name)
        _escrever(gpkg, cam, "GPKG", layer=cam.arquivo, append=gpkg.exists())

    (pasta / "camadas.geojson").write_text(json.dumps(geojson(res), ensure_ascii=False), encoding="utf-8")
    salvar_entrada(res.entrada, pasta)
    res.dados["camadas"] = catalogo_camadas(res)
    res.dados["arquivos"] = arquivos
    (pasta / "resultado.json").write_text(json.dumps(res.dados, ensure_ascii=False, indent=1, default=str),
                                          encoding="utf-8")
    from .ficha import html_ficha

    (pasta / "ficha.html").write_text(html_ficha(res), encoding="utf-8")
    (pasta / "LEIA-ME.txt").write_text(_leiame(res), encoding="utf-8")

    pacote = pasta / f"car_fluxo_{res.id}.zip"
    pacote.unlink(missing_ok=True)
    with zipfile.ZipFile(pacote, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(pasta.rglob("*")):
            if f.is_file() and f != pacote and f.suffix != ".tmp":
                z.write(f, f.relative_to(pasta).as_posix())
    return pasta


def salvar_entrada(ent, pasta: Path) -> None:
    """Perímetro e metadados de entrada: permitem recalcular o processo depois (API ou linha de comando)."""
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "entrada.json").write_text(json.dumps({
        "geom": mapping(ent.geom), "origem": ent.origem, "nome_arquivo": ent.nome_arquivo,
        "cod_imovel": ent.cod_imovel, "atributos_sicar": ent.atributos_sicar, "avisos": ent.avisos,
    }, ensure_ascii=False), encoding="utf-8")


def _leiame(res: Resultado) -> str:
    d = res.dados
    return f"""CAR Fluxo - pré-cadastro do imóvel ({d['imovel']['municipio']}/{d['imovel']['uf']}, {d['imovel']['area_ha']:.2f} ha)
Gerado em {d['gerado_em']} (versão {d['versao']}, regras {d['regras']}).

sicar/        um shapefile (.zip) por feição do Módulo de Cadastro do SICAR, em SIRGAS 2000
              geográfico (EPSG:4674). Importe cada um na feição de mesmo nome, na ordem dos números.
kml/          as mesmas feições em KML (o módulo web aceita KML ou SHP).
conferencia/  camadas só para revisão (APP calculada, recomposição, sobreposições, desmatamento).
              Não importe no SICAR: o sistema calcula a APP a partir das feições de água.
imagens/      Landsat de 2008 (só cenas até 22/07/2008) e atual, em cor natural e falsa cor, 30 m.
              O .tif abre no QGIS no lugar certo. Evidência visual: não entra no cálculo de áreas.
revisao.gpkg  todas as camadas para abrir no QGIS.
ficha.html    ficha do cadastro, quadro de áreas e a lista do analista com o passo a passo.
resultado.json números, fontes consultadas (com data) e pendências em formato de máquina.

Este material é uma proposta técnica gerada de bases públicas. Não substitui a vistoria,
a responsabilidade técnica do analista nem a análise do órgão ambiental estadual.
"""
