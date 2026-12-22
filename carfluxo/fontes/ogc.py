"""Clientes mínimos de WFS (GetFeature em GeoJSON) e WMS (GetMap como máscara)."""
from __future__ import annotations

import math

import numpy as np
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from .. import rede

MAX_PX = 3000


def wfs(
    url: str,
    camada: str,
    *,
    bbox: tuple[float, float, float, float] | None = None,
    cql: str | None = None,
    propriedades: list[str] | None = None,
    max_feicoes: int = 5000,
    familia: str = "padrao",
) -> tuple[list[tuple[BaseGeometry | None, dict]], rede.Resposta]:
    """GetFeature WFS 1.0.0 em GeoJSON. Devolve [(geometria, propriedades)]."""
    params = {
        "service": "WFS",
        "version": "1.0.0",
        "request": "GetFeature",
        "typeName": camada,
        "outputFormat": "application/json",
        "maxFeatures": str(max_feicoes),
    }
    if cql:
        params["CQL_FILTER"] = cql
    elif bbox:
        params["BBOX"] = ",".join(f"{v:.6f}" for v in bbox)
    if propriedades:
        params["propertyName"] = ",".join(propriedades)
    dados, resp = rede.buscar_json(url, params, familia=familia)
    feicoes = []
    for f in dados.get("features", []):
        g = shape(f["geometry"]) if f.get("geometry") else None
        feicoes.append((g, f.get("properties") or {}))
    return feicoes, resp


def wms_mascara(
    url: str,
    camada: str,
    bbox: tuple[float, float, float, float],
    *,
    res_m: float = 10.0,
    cql: str | None = None,
    familia: str = "padrao",
) -> tuple[np.ndarray, tuple, str]:
    """Pede a camada renderizada no recorte e devolve uma máscara booleana.

    Usar WMS em vez de WFS evita baixar polígonos enormes (o acumulado do PRODES
    tem feições de milhares de km²): o servidor recorta e rasteriza, e aqui só
    se lê o canal alfa. Pedidos grandes são divididos em ladrilhos.
    Retorna (mascara, transform_afim(x0, dx, y1, dy), consultado_em).
    """
    from rasterio.io import MemoryFile

    x0, y0, x1, y1 = bbox
    lat = (y0 + y1) / 2
    m_lon = 111_320 * math.cos(math.radians(lat))
    m_lat = 110_574
    largura = max(8, math.ceil((x1 - x0) * m_lon / res_m))
    altura = max(8, math.ceil((y1 - y0) * m_lat / res_m))
    dx, dy = (x1 - x0) / largura, (y1 - y0) / altura
    mascara = np.zeros((altura, largura), dtype=bool)
    consultado = None
    for r0 in range(0, altura, MAX_PX):
        for c0 in range(0, largura, MAX_PX):
            h, w = min(MAX_PX, altura - r0), min(MAX_PX, largura - c0)
            bx0, bx1 = x0 + c0 * dx, x0 + (c0 + w) * dx
            by1 = y1 - r0 * dy
            by0 = by1 - h * dy
            params = {
                "service": "WMS",
                "version": "1.1.1",
                "request": "GetMap",
                "layers": camada,
                "styles": "",
                "srs": "EPSG:4326",
                "bbox": f"{bx0:.7f},{by0:.7f},{bx1:.7f},{by1:.7f}",
                "width": str(w),
                "height": str(h),
                "format": "image/png",
                "transparent": "true",
                "format_options": "antialias:none",
            }
            if cql:
                params["CQL_FILTER"] = cql
            resp = rede.buscar(url, params, familia=familia)
            consultado = resp.consultado_em
            if not resp.conteudo.startswith(b"\x89PNG"):
                rede._apagar_cache(url, params, familia, None)
                raise rede.FonteIndisponivel(
                    f"WMS não devolveu imagem ({camada}): {resp.conteudo[:200]!r}"
                )
            import warnings

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                with MemoryFile(resp.conteudo) as mf, mf.open() as ds:
                    a = ds.read()
            if a.shape[0] == 4:
                parte = a[3] > 0
            elif a.shape[0] == 2:
                parte = a[1] > 0
            else:  # sem alfa: tudo que não é branco
                parte = a[:3].min(axis=0) < 250
            mascara[r0 : r0 + h, c0 : c0 + w] = parte[:h, :w]
    return mascara, (x0, dx, y1, dy), consultado or ""


def mascara_para_poligonos(mascara: np.ndarray, afim: tuple) -> list[BaseGeometry]:
    """Polígonos (EPSG:4326/4674) das células verdadeiras da máscara."""
    from rasterio.features import shapes
    from rasterio.transform import Affine

    if not mascara.any():
        return []
    x0, dx, y1, dy = afim
    t = Affine(dx, 0, x0, 0, -dy, y1)
    out = []
    for geom, val in shapes(mascara.astype(np.uint8), mask=mascara, transform=t, connectivity=8):
        if val:
            out.append(shape(geom))
    return out
