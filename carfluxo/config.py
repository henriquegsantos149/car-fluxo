"""Caminhos, endpoints e parâmetros gerais do CAR Fluxo."""
from __future__ import annotations

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DADOS = Path(os.environ.get("CARFLUXO_DADOS", RAIZ / "dados"))
CACHE = DADOS / "cache"
REF = DADOS / "ref"
PROCESSOS = DADOS / "processos"
REGRAS = RAIZ / "carfluxo" / "regras"

for _p in (CACHE, REF, PROCESSOS):
    _p.mkdir(parents=True, exist_ok=True)

# Alguns servidores públicos recusam clientes sem User-Agent de navegador.
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CAR-Fluxo/0.1"
TIMEOUT = float(os.environ.get("CARFLUXO_TIMEOUT", "90"))

# Sistema de referência oficial do CAR (SIRGAS 2000, coordenadas geográficas).
CRS_SICAR = "EPSG:4674"

ENDPOINTS = {
    "sicar_wfs": "https://geoserver.car.gov.br/geoserver/sicar/wfs",
    # Consulta pública do CAR (MGI/SFB, maio/2026): feições declaradas de cada imóvel.
    "consulta_car_wfs": "https://consulta.car.gov.br/geoserver/consulta_publica/wfs",
    "ibge_wfs": "https://geoservicos.ibge.gov.br/geoserver/ows",
    "terrabrasilis": "https://terrabrasilis.dpi.inpe.br/geoserver",
    "funai_wfs": "https://geoserver.funai.gov.br/geoserver/Funai/ows",
    "ibama_embargos": (
        "https://pamgia.ibama.gov.br/server/rest/services/01_Publicacoes_Bases/"
        "adm_embargos_ibama_a/MapServer/0/query"
    ),
    "inpe_stac": "https://data.inpe.br/bdc/stac/v1/search",
    "copernicus_dem": "https://copernicus-dem-30m.s3.amazonaws.com",
}

# Validade do cache em disco, em dias, por família de fonte.
VALIDADE_CACHE = {
    "sicar": 7,
    "ibge": 365,
    "prodes": 90,
    "restricoes": 30,
    "relevo": 3650,
    "imagens": 30,
    "padrao": 30,
}
