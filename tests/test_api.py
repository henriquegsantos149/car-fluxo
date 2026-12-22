"""API: rotas que não dependem das bases externas."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import app

cliente = TestClient(app)


def test_saude():
    r = cliente.get("/v1/saude")
    assert r.status_code == 200 and r.json()["ok"]


def test_interface_servida():
    r = cliente.get("/app/")
    assert r.status_code == 200 and "CAR Fluxo" in r.text


def test_entrada_vazia_ou_invalida():
    assert cliente.post("/v1/processos", data={}).status_code == 422
    r = cliente.post("/v1/processos", data={"texto": "isto não é um perímetro"})
    assert r.status_code == 422 and "código do CAR" in r.json()["detail"]


def test_processo_inexistente():
    assert cliente.get("/v1/processos/nao_existe_123").status_code == 404


@pytest.mark.parametrize("rel", ["../../carfluxo/config.py", "..%2F..%2Fcarfluxo%2Fconfig.py", "/etc/passwd",
                                 "..%5C..%5Ccarfluxo%5Cconfig.py"])
def test_arquivo_nao_sai_da_pasta_do_processo(rel):
    r = cliente.get(f"/v1/processos/qualquer/arquivos/{rel}")
    assert r.status_code == 404


@pytest.mark.parametrize("id_", ["..%5C..%5Ccarfluxo", "..%5C..", "..", "a%5C..%5C..%5Capi", "%2E%2E"])
@pytest.mark.parametrize("sufixo", ["", "/camadas.geojson", "/arquivos/config.py", "/arquivos/app.py"])
def test_id_do_processo_nao_sai_da_pasta(id_, sufixo):
    """O id vem da URL: com barra invertida, '..%5C..%5Ccarfluxo' apontava para a pasta do código no Windows."""
    r = cliente.get(f"/v1/processos/{id_}{sufixo}")
    assert r.status_code == 404
    assert "import" not in r.text


def test_reprocessar_e_atualizar_com_id_invalido():
    assert cliente.post("/v1/processos/..%5C..%5Capi/reprocessar", json={}).status_code == 404
    assert cliente.post("/v1/processos/..%5C..%5Capi/atualizar", json={}).status_code == 404


def test_zip_corrompido_e_parametros_invalidos_dao_422():
    r = cliente.post("/v1/processos", files={"arquivo": ("perimetro.zip", b"nao e zip", "application/zip")})
    assert r.status_code == 422 and "corrompido" in r.json()["detail"]
    r = cliente.post("/v1/processos", data={"texto": "x", "parametros": "{quebrado"})
    assert r.status_code == 422
    r = cliente.post("/v1/processos", data={"texto": "x", "parametros": "[1, 2]"})
    assert r.status_code == 422
