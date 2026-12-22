"""Imagens Landsat: a regra do marco, a escolha das cenas e as falhas da fonte, sem rede."""
from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from carfluxo.fontes import imagens as I
from carfluxo.rede import FonteIndisponivel

HOJE = date(2026, 12, 22)
DN = 10_000  # reflectância 0,075


def _item(id_, data, nuvem=5):
    nomes = [*I.BANDAS, "qa_pixel", "qa_radsat"]
    return {"id": f"{id_}_{data}", "properties": {"datetime": f"{data}T00:00:00Z", "eo:cloud_cover": nuvem},
            "assets": {b: {"href": f"{id_}_{data}|{b}"} for b in nomes}}


@pytest.fixture
def inpe(monkeypatch, tmp_path):
    """Catálogo e leitura falsos. `falhas` diz quais linhas da grade cada cena não enxerga."""
    estado = {"itens": [], "falhas": {}, "ilegiveis": set(), "lidos": []}
    monkeypatch.setattr(I, "CACHE", tmp_path)
    monkeypatch.setattr(I, "buscar_json", lambda *a, **k: ({"features": estado["itens"]}, None))

    def ler(href, g):
        cena, banda = href.split("|")
        estado["lidos"].append(cena)
        if cena in estado["ilegiveis"]:
            raise OSError("sem resposta")
        a = np.full((g.altura, g.largura), {"qa_pixel": 64, "qa_radsat": 0}.get(banda, DN), dtype=np.uint16)
        if banda == "qa_pixel" and cena in estado["falhas"]:
            a[estado["falhas"][cena](g)] = 1
        return a

    monkeypatch.setattr(I, "_ler", ler)
    return estado


def test_marco_nunca_usa_cena_posterior(inpe, imovel):
    """Mesmo que o catálogo devolva cena fora do período pedido, ela não entra."""
    inpe["itens"] = [_item("LT05", "2008-07-23"), _item("LT05", "2008-08-30"), _item("LT05", "2007-08-02")]
    r = I.consultar(imovel, HOJE)
    assert [c["data"] for c in r.dados["marco"]["cenas"]] == ["2007-08-02"]
    assert "atual" not in r.dados and "atual" in r.registro.observacao


def test_cena_do_proprio_dia_do_marco_vale(inpe, imovel):
    inpe["itens"] = [_item("LT05", "2008-07-22")]
    assert I.consultar(imovel, HOJE).dados["marco"]["cenas"][0]["data"] == "2008-07-22"


def test_falha_da_principal_e_preenchida_e_registrada(inpe, imovel):
    inpe["itens"] = [_item("LE07", "2008-07-11"), _item("LT05", "2007-08-02")]
    inpe["falhas"]["LE07_2008-07-11"] = lambda g: slice(0, g.altura // 3)
    m = I.consultar(imovel, HOJE).dados["marco"]
    assert [c["data"] for c in m["cenas"]] == ["2008-07-11", "2007-08-02"]
    assert m["cobertura_pct"] == 100
    assert sum(c["pct_imovel"] for c in m["cenas"]) == pytest.approx(100, abs=0.2)
    assert "completada com Landsat 5 de 02/08/2007" in I.descrever(m)
    assert m["descricao"] == I.descrever(m)


def test_prefere_estacao_seca(inpe, imovel):
    inpe["itens"] = [_item("LT05", "2008-02-10"), _item("LT05", "2008-05-24")]
    assert I.consultar(imovel, HOJE).dados["marco"]["cenas"][0]["data"] == "2008-05-24"


def test_fonte_fora_do_ar_e_diferente_de_sem_imagem(inpe, imovel, monkeypatch):
    r = I.consultar(imovel, HOJE)
    assert r.registro.status == "sem_cobertura" and r.dados is None
    inpe["itens"] = [_item("LT05", "2008-05-24"), _item("LC09", "2026-07-21")]
    inpe["ilegiveis"] = {"LT05_2008-05-24", "LC09_2026-07-21"}
    assert I.consultar(imovel, HOJE).registro.status == "indisponivel"

    def cai(*a, **k):
        raise FonteIndisponivel("HTTP 503")

    monkeypatch.setattr(I, "buscar_json", cai)
    r = I.consultar(imovel, HOJE)
    assert r.registro.status == "indisponivel" and r.dados is None and not r.arquivos


def test_leitura_incompleta_nao_vai_para_o_cache(inpe, imovel):
    inpe["itens"] = [_item("LT05", "2008-05-24"), _item("LT05", "2008-06-24")]
    inpe["ilegiveis"] = {"LT05_2008-06-24"}
    assert I.consultar(imovel, HOJE).dados["marco"]["cenas"][0]["data"] == "2008-05-24"
    inpe["ilegiveis"] = set()
    assert I.consultar(imovel, HOJE).dados["marco"]["cenas"][0]["data"] == "2008-06-24"
    n = len(inpe["lidos"])
    assert I.consultar(imovel, HOJE).dados["marco"]["cenas"][0]["data"] == "2008-06-24"
    assert len(inpe["lidos"]) == n  # agora veio do cache


def test_cantos_cercam_o_imovel(imovel):
    c = I.grade_de(imovel).cantos
    x0, y0, x1, y1 = imovel.bounds
    assert c[0][0] < x0 and c[0][1] > y1 and c[2][0] > x1 and c[2][1] < y0


def test_arquivos_abrem_no_lugar_certo(inpe, imovel):
    from pyproj import Transformer
    from rasterio.io import MemoryFile

    inpe["itens"] = [_item("LT05", "2008-05-24"), _item("LC09", "2026-07-21")]
    r = I.consultar(imovel, HOJE)
    assert len(r.arquivos) == 8
    x, y = Transformer.from_crs(4326, 3857, always_xy=True).transform(imovel.centroid.x, imovel.centroid.y)
    with MemoryFile(r.arquivos["landsat_2008_natural.tif"]) as m, m.open() as d:
        lin, col = d.index(x, y)
        assert abs(lin - d.height / 2) < 2 and abs(col - d.width / 2) < 2
        assert d.read(4).min() == 255


def test_rasterio_ja_carregado_antes_das_threads():
    """Importar só dentro das consultas paralelas dava ImportError no primeiro imóvel após ligar o servidor."""
    import subprocess
    import sys
    cod = ("import sys, carfluxo; "
           "assert {'rasterio.features', 'rasterio.io', 'rasterio.merge', 'rasterio.vrt'} <= set(sys.modules)")
    assert subprocess.run([sys.executable, "-c", cod], capture_output=True).returncode == 0
