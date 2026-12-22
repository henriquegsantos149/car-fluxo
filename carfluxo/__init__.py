"""CAR Fluxo: do perímetro (ou do código do CAR) ao pré-cadastro do CAR, com a lista do que falta."""
import importlib.util as _iu
import os as _os
from pathlib import Path as _Path

__version__ = "0.1.0"

# Instalações de PostGIS e QGIS no Windows definem PROJ_LIB/PROJ_DATA apontando para uma base de
# projeções de outra versão, e o rasterio passa a não reconhecer nem o EPSG:4326. Aqui o processo
# usa sempre a base que vem com o próprio rasterio (o pyproj já prefere a dele).
_spec = _iu.find_spec("rasterio")
if _spec and _spec.origin and (_Path(_spec.origin).parent / "proj_data" / "proj.db").exists():
    _os.environ["PROJ_LIB"] = _os.environ["PROJ_DATA"] = str(_Path(_spec.origin).parent / "proj_data")

# As fontes são consultadas em paralelo. Se o primeiro import do rasterio acontecer dentro das
# threads, duas o carregam ao mesmo tempo e uma recebe o módulo pela metade (ImportError).
import rasterio  # noqa: E402
import rasterio.features  # noqa: E402
import rasterio.io  # noqa: E402
import rasterio.merge  # noqa: E402
import rasterio.vrt  # noqa: E402,F401
