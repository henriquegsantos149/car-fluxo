"""Pré-análise e análise do CAR inscrito, com geometrias sintéticas de resultado conhecido (sem rede)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box, mapping
from shapely.ops import unary_union

from carfluxo import geo, validacao
from carfluxo.fontes.consulta_car import Declarado
from carfluxo.motor.camadas import nova
from carfluxo.validacao import AnaliseInvalida, Referencia, comparar, tol_hidro

from .conftest import LADO, X0, Y0, em_graus

COD = "GO-5218805-8BD9A35F29C74B7CA320028627B16502"
VIZ = "GO-5218805-58311300F5294DEBA7EAEE4017DC22A1"


def _dec(perimetro, **temas) -> Declarado:
    return Declarado(cod_imovel=COD, tipo="IRU", perimetro=perimetro, atributos={},
                     temas={k: [(g, {})] for k, g in temas.items() if g is not None})


def _ref(imovel, **kw) -> Referencia:
    base = {"imovel": imovel, "cobertura_ok": True, "rl_exigida_ha": 20.0, "rl_percentual": 20.0}
    return Referencia(**{**base, **kw})


def _por_id(itens):
    return {i["id"]: i for i in itens}


def _caixa(x0, y0, x1, y1):
    """Retângulo em metros a partir do canto sudoeste do imóvel de teste."""
    return em_graus(box(X0 + x0, Y0 + y0, X0 + x1, Y0 + y1))


# ----------------------------------------------------------------------------------- tolerâncias


def test_tolerancia_da_hidrografia_cresce_com_a_escala():
    assert tol_hidro("1:250.000") == (125.0, False)
    assert tol_hidro("1:25.000") == (30.0, True)
    assert tol_hidro("1:50.000") == (30.0, True)
    assert tol_hidro(None) == (30.0, False)


def test_limiar_de_area():
    assert validacao.limiar_ha(10) == 0.25
    assert validacao.limiar_ha(1000) == pytest.approx(5.0)


# ----------------------------------------------------------------------------------- comparação


def test_vegetacao_e_consolidada_declaradas_no_mesmo_lugar(imovel, metade_oeste, proj):
    dec = _dec(imovel, vegetacao_nativa=metade_oeste, area_consolidada=imovel)
    itens, _, camadas = comparar(_ref(imovel, remanescente=metade_oeste), dec, proj)
    it = _por_id(itens)["decl_veg_x_cons"]
    assert it["situacao"] == "pendencia" and it["inciso"] == "VII"
    assert geo.area_ha(camadas["div_veg_x_cons"][0][0]) == pytest.approx(50, abs=0.5)


def test_consolidada_declarada_sobre_desmate_depois_de_2008(imovel, metade_oeste, metade_leste, proj):
    pos = _caixa(600, 300, 900, 600)  # 9 ha abertos depois de 2008, na metade leste
    dec = _dec(imovel, vegetacao_nativa=metade_oeste, area_consolidada=metade_leste)
    ref = _ref(imovel, remanescente=metade_oeste, consolidada=geo.menos(metade_leste, pos), pos_2008=pos)
    itens, _, camadas = comparar(ref, dec, proj)
    it = _por_id(itens)["decl_consolidada_pos_2008"]
    assert it["situacao"] == "pendencia"
    # a borda de 15 m é descontada: (300 - 30)² m² = 7,29 ha
    assert geo.area_ha(camadas["div_cons_pos2008"][0][0]) == pytest.approx(7.29, abs=0.1)


def test_vegetacao_omitida_e_vegetacao_declarada_como_consolidada(imovel, metade_oeste, metade_leste, proj):
    norte = _caixa(0, 500, 500, 1000)
    dec = _dec(imovel, area_consolidada=geo.uniao([metade_leste, norte]))
    itens, _, camadas = comparar(_ref(imovel, remanescente=metade_oeste), dec, proj)
    it = _por_id(itens)["decl_vegetacao"]
    assert it["situacao"] == "atencao"
    assert "div_veg_cons" in camadas and "div_veg_omitida" in camadas  # metade norte virou consolidada; a sul ficou sem classe
    assert geo.area_ha(camadas["div_veg_cons"][0][0]) < 25 and geo.area_ha(camadas["div_veg_omitida"][0][0]) < 25


def test_cobertura_igual_a_referencia_nao_aponta(imovel, metade_oeste, metade_leste, proj):
    dec = _dec(imovel, vegetacao_nativa=metade_oeste, area_consolidada=metade_leste)
    itens, _, camadas = comparar(_ref(imovel, remanescente=metade_oeste, consolidada=metade_leste), dec, proj)
    it = _por_id(itens)
    assert it["decl_vegetacao"]["situacao"] == "conforme"
    assert it["decl_veg_x_cons"]["situacao"] == "conforme"
    assert not any(k.startswith("div_") for k in camadas)


def _rio(imovel, rio_central, proj):
    linhas = rio_central.intersection(imovel)
    return linhas, geo.inter(geo.buffer_m(linhas, 30, proj), imovel)


def test_rio_omitido_e_pendencia_em_escala_boa(imovel, rio_central, metade_leste, proj):
    linhas, app = _rio(imovel, rio_central, proj)
    dec = _dec(imovel, area_consolidada=metade_leste)
    ref = _ref(imovel, linhas=linhas, app=app, escala_hidro="1:25.000")
    itens, _, camadas = comparar(ref, dec, proj)
    it = _por_id(itens)["decl_app"]
    assert it["situacao"] == "pendencia" and it["pendencia"] == "hidrografia"
    assert geo.comprimento_m(camadas["div_hidro_omitida"][0][0]) == pytest.approx(LADO, rel=0.01)
    assert "div_app_omitida" in camadas


def test_rio_omitido_em_escala_grosseira_so_pede_conferencia(imovel, rio_central, proj):
    linhas, app = _rio(imovel, rio_central, proj)
    ref = _ref(imovel, linhas=linhas, app=app, escala_hidro="1:250.000")
    itens, _, _ = comparar(ref, _dec(imovel), proj)
    it = _por_id(itens)["decl_app"]
    assert it["situacao"] == "atencao" and "deslocado" in it["detalhe"]


def test_rio_declarado_com_pequeno_deslocamento_e_conforme(imovel, rio_central, proj):
    linhas, app = _rio(imovel, rio_central, proj)
    deslocado = em_graus(geo.Projetor(31983).m(rio_central).parallel_offset(15)).intersection(imovel)
    d_app = geo.inter(geo.buffer_m(deslocado, 30, proj), imovel)
    d_agua = geo.buffer_m(deslocado, 2, proj)
    dec = _dec(imovel, rio_ate_10=d_agua, app_rio_ate_10=d_app)
    itens, _, camadas = comparar(_ref(imovel, linhas=linhas, app=app, escala_hidro="1:25.000"), dec, proj)
    assert _por_id(itens)["decl_app"]["situacao"] == "conforme"
    assert "div_hidro_omitida" not in camadas


def test_reserva_legal_abaixo_do_minimo_e_fora_do_imovel(imovel, metade_oeste, proj):
    rl = _caixa(-100, 0, 200, 300)  # 9 ha, 3 deles fora do imóvel
    dec = _dec(imovel, vegetacao_nativa=metade_oeste, arl_proposta=rl)
    itens, quadro, camadas = comparar(_ref(imovel, remanescente=metade_oeste, rl_exigida_ha=20), dec, proj)
    it = _por_id(itens)
    assert it["decl_rl_percentual"]["situacao"] == "atencao"
    assert it["decl_rl_local"]["situacao"] == "pendencia"
    assert geo.area_ha(camadas["div_rl_fora"][0][0]) == pytest.approx(3, abs=0.2)
    linha = next(q for q in quadro if q["item"].startswith("Reserva Legal"))
    assert linha["declarado"] == pytest.approx(9, abs=0.1) and linha["referencia"] == 20


def test_reserva_legal_sobre_servidao_e_pendencia(imovel, metade_oeste, proj):
    rl = _caixa(0, 0, 400, 500)
    serv = _caixa(0, 200, 1000, 230)
    dec = _dec(imovel, vegetacao_nativa=metade_oeste, arl_proposta=rl, area_servidao_administrativa_total=serv)
    itens, _, _ = comparar(_ref(imovel, remanescente=metade_oeste, rl_exigida_ha=20), dec, proj)
    it = _por_id(itens)["decl_rl_local"]
    assert it["situacao"] == "pendencia" and "servidão" in it["detalhe"]


def test_servidao_nao_declarada(imovel, proj):
    serv = _caixa(0, 480, 1000, 520)
    itens, _, _ = comparar(_ref(imovel, servidao=serv), _dec(imovel), proj)
    assert _por_id(itens)["decl_servidao"]["situacao"] == "atencao"


def test_perimetro_diferente_compara_so_a_parte_comum(imovel, metade_oeste, proj):
    maior = _caixa(0, 0, 1200, 1000)  # o CAR inscrito tem 20 ha a mais a leste
    dec = _dec(maior, vegetacao_nativa=metade_oeste)
    itens, quadro, camadas = comparar(_ref(imovel, remanescente=metade_oeste), dec, proj, perimetro_proposto=imovel)
    it = _por_id(itens)["perimetro"]
    assert it["situacao"] == "atencao"
    assert it["valores"]["exclui_ha"] == pytest.approx(19.5, abs=0.3)  # 20 ha menos a tolerância de 5 m na divisa
    assert "decl_imovel" in camadas
    assert quadro[0]["declarado"] == pytest.approx(120, abs=0.5)


def test_quadro_comparativo(imovel, metade_oeste, metade_leste, proj):
    dec = _dec(imovel, vegetacao_nativa=metade_oeste, area_consolidada=metade_leste)
    _, quadro, _ = comparar(_ref(imovel, remanescente=metade_oeste, consolidada=metade_leste), dec, proj)
    q = {x["item"]: x for x in quadro}
    assert q["Área do imóvel"]["diferenca"] == pytest.approx(0, abs=0.01)
    assert q["Remanescente de vegetação nativa"]["declarado"] == pytest.approx(50, abs=0.2)
    assert q["Área aberta depois de 22/07/2008"]["declarado"] is None
    assert q["Nascentes"]["unidade"] == "n"


# ----------------------------------------------------------------------------------- situação, histórico


@pytest.mark.parametrize("status,condicao,esperado", [
    ("Ativo", "Aguardando análise", "conforme"),
    ("Ativo", "Analisado sem pendências", "conforme"),
    ("Ativo", "Analisado, aguardando atendimento a notificação", "pendencia"),
    ("Ativo", "Em análise", "atencao"),
    ("Ativo", "Analisado, aguardando regularização ambiental (Lei nº 12.651/2012)", "atencao"),
    ("Cancelado", None, "pendencia"),
    ("Suspenso", "Aguardando análise", "pendencia"),
    ("Ativo", None, "nao_verificavel"),
])
def test_situacao_do_car(status, condicao, esperado):
    assert validacao.item_situacao(status, condicao, COD)["situacao"] == esperado


def test_historico_com_mudanca_de_area():
    versoes = [{"data": "2016-01-01", "area_ha": 240.0}, {"data": "2023-01-01", "area_ha": 188.0}]
    assert validacao.item_historico(versoes, 188.0)["situacao"] == "atencao"
    assert validacao.item_historico([{"data": "2016-01-01", "area_ha": 100.0}], 101.0)["situacao"] == "conforme"
    assert validacao.item_historico([], 100.0) is None


def test_sobreposicoes_calculadas_pelo_sicar():
    nada = {"terra indígena": 0.0, "unidade de conservação": 0.0}
    assert validacao.item_sobreposicoes_sicar(nada)["situacao"] == "conforme"
    assert validacao.item_sobreposicoes_sicar({**nada, "unidade de conservação": 3.2})["situacao"] == "atencao"
    assert validacao.item_sobreposicoes_sicar({**nada, "terra indígena": 0.5})["situacao"] == "pendencia"


# ----------------------------------------------------------------------------------- pré-análise


def _res(imovel, **mudar):
    """Resultado mínimo com a forma de gerador.gerar, para a pré-análise e a análise."""
    fontes = [{"id": i, "status": "ok"} for i in ("sicar", "ucs", "funai_ti", "ibama_embargos")]
    dados = {
        "entrada": {"cod_imovel": None, "atributos_sicar": {}},
        "imovel": {"area_ha": 100.0, "municipio": "Brasília", "uf": "DF",
                   "municipios": [{"nome": "Brasília", "pct": 100.0}], "escala_hidrografia": "1:25.000"},
        "cobertura_classificada": True,
        "reserva_legal": {"rl_proposta_ha": 20.0, "rl_minima_ha": 20.0, "percentual": 20.0, "deficit_final_ha": 0.0,
                          "excedente_ha": 30.0, "usa_art67": False, "usa_art15": False, "app_computavel_ha": 0.0},
        "app": {"total_ha": 0.0, "recompor_61a_ha": 0.0, "recompor_pos_2008_ha": 0.0},
        "sobreposicoes": {"car": [], "terras_indigenas": [], "unidades_conservacao": [], "embargos_ibama": [],
                          "prodes_pos_2008": []},
        "fontes": fontes,
        "servidao_sugerida": [],
    }
    for k, v in mudar.items():
        dados[k] = v
    return SimpleNamespace(dados=dados, camadas={}, parametros={},
                           entrada=SimpleNamespace(geom=imovel, cod_imovel=dados["entrada"]["cod_imovel"]))


def test_pre_analise_cobre_os_onze_incisos(imovel):
    pa = validacao.pre_analise(_res(imovel))
    incisos = [i["inciso"] for i in pa["itens"] if i["inciso"]]
    assert incisos == ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"]
    assert sum(pa["resumo"].values()) == len(pa["itens"])
    assert pa["cod_sugerido"] is None


def test_pre_analise_car_coincidente_sugere_retificar(imovel):
    car = [{"cod_imovel": VIZ, "status": "Ativo", "tipo": "Imóvel rural", "area_sobreposta_ha": 99.0,
            "pct_do_imovel": 99.0, "pct_do_vizinho": 97.0}]
    res = _res(imovel, sobreposicoes={**_res(imovel).dados["sobreposicoes"], "car": car})
    pa = validacao.pre_analise(res)
    it = _por_id(pa["itens"])["car_existente"]
    assert it["situacao"] == "pendencia" and it["pendencia"] == "car_existente"
    assert pa["cod_sugerido"] == VIZ


def test_pre_analise_fonte_fora_do_ar_nao_vira_conforme(imovel):
    fontes = [{"id": "sicar", "status": "indisponivel"}, {"id": "ucs", "status": "ok"},
              {"id": "funai_ti", "status": "indisponivel"}, {"id": "ibama_embargos", "status": "ok"}]
    pa = validacao.pre_analise(_res(imovel, fontes=fontes))
    it = _por_id(pa["itens"])
    assert it["sobreposicao_car"]["situacao"] == "nao_verificavel"
    assert it["terra_indigena"]["situacao"] == "nao_verificavel"
    assert it["embargo"]["situacao"] == "conforme"


def test_pre_analise_area_do_documento(imovel):
    res = _res(imovel)
    res.parametros["cadastro"] = {"area_documento_ha": "100,5"}
    assert _por_id(validacao.pre_analise(res)["itens"])["area_documental"]["situacao"] == "conforme"
    res.parametros["cadastro"] = {"area_documento_ha": "80"}
    it = _por_id(validacao.pre_analise(res)["itens"])["area_documental"]
    assert it["situacao"] == "atencao" and it["valores"]["diferenca_pct"] == pytest.approx(25)


def test_pre_analise_deficit_de_rl_e_consolidado_em_app_de_uc(imovel, metade_oeste, metade_leste):
    rl = {**_res(imovel).dados["reserva_legal"], "rl_proposta_ha": 12.0, "deficit_final_ha": 8.0}
    ucs = [{"nome": "Parque X", "grupo": "Proteção Integral", "area_sobreposta_ha": 50.0}]
    sob = {**_res(imovel).dados["sobreposicoes"], "unidades_conservacao": ucs}
    res = _res(imovel, reserva_legal=rl, sobreposicoes=sob)
    res.camadas["consolidada"] = nova("consolidada", [(metade_leste, {})])
    res.camadas["remanescente"] = nova("remanescente", [(metade_oeste, {})])
    res.camadas["app_total"] = nova("app_total", [(_caixa(450, 0, 550, 1000), {})])
    res.camadas["sobrep_uc"] = nova("sobrep_uc", [(imovel, {"rotulo": "Parque X"})])
    it = _por_id(validacao.pre_analise(res)["itens"])
    assert it["rl_percentual"]["situacao"] == "atencao"
    assert it["consolidada_app_uc"]["situacao"] == "pendencia"
    assert it["vegetacao_x_consolidada"]["situacao"] == "conforme"


# ----------------------------------------------------------------------------------- análise completa


def test_analisar_recusa_car_de_outro_lugar(imovel):
    longe = _caixa(5000, 5000, 6000, 6000)
    with pytest.raises(AnaliseInvalida):
        validacao.analisar(_res(imovel), COD, dec=_dec(longe), historico=[])


def test_analisar_troca_as_camadas_da_analise_anterior(imovel, metade_oeste):
    res = _res(imovel)
    res.entrada.cod_imovel = COD
    res.camadas["remanescente"] = nova("remanescente", [(metade_oeste, {})])
    res.camadas["div_rl_fora"] = nova("div_rl_fora", [(metade_oeste, {})])  # sobra de uma análise antiga
    dec = _dec(imovel, vegetacao_nativa=metade_oeste, area_consolidada=imovel)
    an = validacao.analisar(res, COD, dec=dec, historico=[{"data": "2015-01-01", "area_ha": 100.0}])
    assert an["mesmo_perimetro"] and an["cod_imovel"] == COD
    assert "div_rl_fora" not in res.camadas and "div_veg_x_cons" in res.camadas and "decl_vegetacao" in res.camadas
    assert an["resumo"]["pendencia"] >= 1
    assert an["itens"][0]["id"] == "situacao_car"
    assert json.dumps(an, default=str)  # vai para o resultado.json


def test_executar_transforma_erro_em_mensagem(imovel, monkeypatch):
    def falha(*a, **k):
        raise AnaliseInvalida("fora do perímetro")

    monkeypatch.setattr(validacao, "analisar", falha)
    assert validacao.executar(_res(imovel), COD) == {"cod_imovel": COD, "erro": "fora do perímetro"}


# ----------------------------------------------------------------------------------- API


@pytest.fixture
def processo(tmp_path, monkeypatch, imovel):
    import api.app as api_app

    monkeypatch.setattr(api_app, "PROCESSOS", tmp_path)
    pasta = tmp_path / "proc_teste_val"
    pasta.mkdir()
    (pasta / "entrada.json").write_text(json.dumps({"geom": mapping(imovel), "origem": "desenho"}), encoding="utf-8")
    dados = {"parametros": {}, "entrada": {"cod_imovel": None}, "sobreposicoes": {"car": []}}
    (pasta / "resultado.json").write_text(json.dumps(dados), encoding="utf-8")
    yield TestClient(api_app.app), "proc_teste_val"
    api_app._jobs.pop("proc_teste_val", None)


def test_api_analisar_processo_inexistente():
    from api.app import app

    assert TestClient(app).post("/v1/processos/nao_existe_456/analisar", json={}).status_code == 404


def test_api_analisar_sem_codigo_pede_o_codigo(processo):
    cliente, id_ = processo
    r = cliente.post(f"/v1/processos/{id_}/analisar", json={})
    assert r.status_code == 422 and "código" in r.json()["detail"]


def test_api_analisar_codigo_invalido(processo):
    cliente, id_ = processo
    r = cliente.post(f"/v1/processos/{id_}/analisar", json={"cod_imovel": "XX-123"})
    assert r.status_code == 422 and "inválido" in r.json()["detail"]


def test_api_analisar_codigo_de_outro_lugar(processo, monkeypatch):
    from carfluxo.fontes import consulta_car

    longe = _caixa(5000, 5000, 6000, 6000)
    monkeypatch.setattr(consulta_car, "perimetro", lambda cod: (longe, {}, "IRU", None))
    cliente, id_ = processo
    r = cliente.post(f"/v1/processos/{id_}/analisar", json={"cod_imovel": COD})
    assert r.status_code == 422 and "dentro do perímetro" in r.json()["detail"]


def test_api_analisar_fonte_fora_do_ar(processo, monkeypatch):
    from carfluxo.fontes import consulta_car
    from carfluxo.rede import FonteIndisponivel

    def fora(cod):
        raise FonteIndisponivel("timeout")

    monkeypatch.setattr(consulta_car, "perimetro", fora)
    cliente, id_ = processo
    r = cliente.post(f"/v1/processos/{id_}/analisar", json={"cod_imovel": COD})
    assert r.status_code == 503


def test_camadas_da_analise_estao_no_catalogo():
    from carfluxo.motor.camadas import CATALOGO

    for id_ in ("decl_imovel", "decl_vegetacao", "div_veg_x_cons", "div_cons_pos2008", "div_hidro_omitida",
                "div_rl_fora", "div_rl_sem_veg", "div_app_omitida", "div_veg_cons", "div_veg_omitida"):
        assert id_ in CATALOGO
    assert unary_union  # import usado nos testes de geometria
