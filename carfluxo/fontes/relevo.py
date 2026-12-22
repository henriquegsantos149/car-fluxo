"""Relevo a partir do Copernicus DEM GLO-30 (30 m, aberto, lido direto da AWS).

Gera declividade e altitude para:
- APP de encosta com declividade > 45° (Lei 12.651, art. 4º, V);
- APP de altitude > 1.800 m (art. 4º, X);
- área de uso restrito com declividade de 25° a 45° (art. 11);
- triagem de topo de morro (art. 4º, IX): amplitude e declividade do entorno.

O Copernicus é um modelo de superfície (inclui a altura do dossel e de
construções). Bordas de mata produzem degraus falsos: por isso manchas pequenas
são descartadas e tudo vai para conferência do analista.
"""
from __future__ import annotations

import hashlib
import math
import os
from dataclasses import dataclass, field
from datetime import UTC

import numpy as np
from shapely.geometry.base import BaseGeometry

from .. import geo
from ..config import CACHE, ENDPOINTS
from . import RegistroFonte, ogc

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "3")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "1")


@dataclass
class Relevo:
    ok: bool = False
    registro: RegistroFonte | None = None
    alt_min: float | None = None
    alt_max: float | None = None
    amplitude_entorno: float | None = None
    decl_max: float | None = None
    decl_25_45: BaseGeometry = geo.VAZIO
    decl_45: BaseGeometry = geo.VAZIO
    alt_1800: BaseGeometry = geo.VAZIO
    pct_area_acima_25: float | None = None
    dem: np.ndarray | None = field(default=None, repr=False)
    afim: tuple | None = None  # (x0, dx, y1, dy)


def _nome_tile(lat: int, lon: int) -> str:
    ns = f"N{lat:02d}" if lat >= 0 else f"S{-lat:02d}"
    ew = f"E{lon:03d}" if lon >= 0 else f"W{-lon:03d}"
    n = f"Copernicus_DSM_COG_10_{ns}_00_{ew}_00_DEM"
    return f"{ENDPOINTS['copernicus_dem']}/{n}/{n}.tif"


def ler_dem(bbox: tuple[float, float, float, float]) -> tuple[np.ndarray, tuple] | None:
    """Mosaico do MDE no recorte, em graus (1 arco-segundo), com cache em disco."""
    import rasterio
    from rasterio.merge import merge

    x0, y0, x1, y1 = bbox
    chave = hashlib.sha1(f"{x0:.5f},{y0:.5f},{x1:.5f},{y1:.5f}".encode()).hexdigest()
    arq = CACHE / "relevo" / f"{chave}.npz"
    if arq.exists():
        z = np.load(arq)
        return z["dem"], tuple(z["afim"])
    arq.parent.mkdir(parents=True, exist_ok=True)
    fontes = []
    for lat in range(math.floor(y0), math.floor(y1) + 1):
        for lon in range(math.floor(x0), math.floor(x1) + 1):
            try:
                fontes.append(rasterio.open("/vsicurl/" + _nome_tile(lat, lon)))
            except rasterio.errors.RasterioIOError:
                continue  # mar: não há ladrilho
    if not fontes:
        return None
    try:
        dem, t = merge(fontes, bounds=(x0, y0, x1, y1), nodata=-9999)
    finally:
        for f in fontes:
            f.close()
    dem = dem[0].astype("float32")
    dem[dem <= -1000] = np.nan
    afim = (t.c, t.a, t.f, -t.e)
    np.savez_compressed(arq, dem=dem, afim=np.array(afim))
    return dem, afim


def declividade_graus(dem: np.ndarray, afim: tuple) -> np.ndarray:
    _x0, dx, y1, dy = afim
    lat = y1 - dy * dem.shape[0] / 2
    dx_m = dx * 111_320 * math.cos(math.radians(lat))
    dy_m = dy * 110_574
    dz_lin, dz_col = np.gradient(dem, dy_m, dx_m)
    return np.degrees(np.arctan(np.hypot(dz_lin, dz_col)))


def consultar(imovel: BaseGeometry, proj: geo.Projetor) -> Relevo:
    reg = RegistroFonte(
        id="copernicus_dem",
        titulo="Copernicus DEM GLO-30 (modelo digital de superfície, 30 m)",
        orgao="ESA / Copernicus (dados abertos na AWS)",
        url=ENDPOINTS["copernicus_dem"],
        escala="30 m (1 arco-segundo)",
    )
    out = Relevo(registro=reg)
    margem = 0.012  # ~1,3 km: o entorno entra na triagem de topo de morro
    x0, y0, x1, y1 = imovel.bounds
    bbox = (x0 - margem, y0 - margem, x1 + margem, y1 + margem)
    try:
        lido = ler_dem(bbox)
    except Exception as e:
        reg.status, reg.observacao = "indisponivel", str(e)[:200]
        return out
    if lido is None:
        reg.status, reg.observacao = "sem_cobertura", "sem ladrilho do MDE para a área"
        return out
    dem, afim = lido
    from datetime import datetime

    reg.consultado_em = datetime.now(UTC).isoformat(timespec="seconds")
    decl = declividade_graus(dem, afim)
    out.dem, out.afim = dem, afim

    from rasterio.features import geometry_mask
    from rasterio.transform import Affine

    t = Affine(afim[1], 0, afim[0], 0, -afim[3], afim[2])
    dentro = ~geometry_mask([imovel.__geo_interface__], out_shape=dem.shape, transform=t, all_touched=True)
    if not dentro.any():
        reg.status, reg.observacao = "sem_cobertura", "imóvel menor que um pixel do MDE"
        return out
    out.ok = True
    out.alt_min = float(np.nanmin(dem[dentro]))
    out.alt_max = float(np.nanmax(dem[dentro]))
    out.amplitude_entorno = float(np.nanmax(dem) - np.nanmin(dem))
    out.decl_max = float(np.nanmax(decl[dentro]))
    out.pct_area_acima_25 = round(100 * float(np.mean(decl[dentro] >= 25)), 2)

    def poligonos(mascara: np.ndarray, min_m2: float) -> BaseGeometry:
        polis = ogc.mascara_para_poligonos(mascara & dentro, afim)
        u = geo.inter(geo.uniao(polis), imovel)
        return geo.limpar(u, proj, min_m2=min_m2)

    # Manchas menores que ~3 pixels são quase sempre degrau de dossel ou ruído do MDS.
    out.decl_45 = poligonos(decl > 45, 2700)
    out.decl_25_45 = poligonos((decl >= 25) & (decl <= 45), 2700)
    out.alt_1800 = poligonos(dem > 1800, 900)
    return out
