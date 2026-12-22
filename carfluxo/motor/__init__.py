"""Motor de regras do CAR Fluxo (Código Florestal aplicado ao perímetro)."""
from __future__ import annotations

from functools import lru_cache

import yaml

from ..config import REGRAS


@lru_cache(maxsize=1)
def regras() -> dict:
    return yaml.safe_load((REGRAS / "codigo_florestal.yaml").read_text(encoding="utf-8"))
