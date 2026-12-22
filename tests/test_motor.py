"""APP, recomposição do art. 61-A e Reserva Legal com geometrias de resultado conhecido."""
from __future__ import annotations

import math

import pytest
from shapely.geometry import Point, box

from carfluxo import geo
from carfluxo.motor import app as m_app
from carfluxo.motor import reserva as m_rl
from carfluxo.motor.cobertura import Cobertura
from carfluxo.motor.hidro import FeicoesHidro

from .conftest import LADO, X0, Y0, em_graus

TOL = 0.02  # ha (buffer com 8 segmentos por quarto de círculo)


def _hidro(**por_tipo) -> FeicoesHidro:
    h = FeicoesHidro(escala="teste")
    for tipo, feicoes in por_tipo.items():
        for g, p in feicoes:
            h.add(tipo, g, p)
    return h


def _app(hidro, imovel, proj, n_mf, consolidada=None, remanescente=None):
    return m_app.calcular(hidro, None, imovel, proj, n_mf,
                          consolidada if consolidada is not None else imovel, geo.VAZIO,
                          remanescente if remanescente is not None else geo.VAZIO, geo.VAZIO)


# ------------------------------------------------------------------ geometria básica


def test_area_geodesica_do_quadrado(imovel):
    assert geo.area_ha(imovel) == pytest.approx(100, rel=0.002)


@pytest.mark.parametrize("lon,lat,epsg", [(-47.9, -15.8, 31983), (-54.3, -15.5, 31981), (-61.0, 2.8, 31974),
                                          (-35.0, -8.0, 31985)])
def test_zona_utm(lon, lat, epsg):
    assert geo.epsg_utm_sirgas(lon, lat) == epsg


# ------------------------------------------------------------------ APP (art. 4º)


def test_app_curso_ate_10m_e_faixa_de_30m(imovel, proj, rio_central):
    r = _app(_hidro(curso_ate_10m=[(rio_central, {})]), imovel, proj, n_mf=10)
    assert geo.area_ha(r.total) == pytest.approx(60 * LADO / 10_000, abs=TOL)  # 6 ha


def test_app_nascente_raio_50m(imovel, proj, nascente_central):
    r = _app(_hidro(nascente=[(nascente_central, {})]), imovel, proj, n_mf=10)
    assert geo.area_ha(r.total) == pytest.approx(math.pi * 50**2 / 10_000, abs=TOL)


def test_lago_menor_que_1ha_nao_gera_app(imovel, proj):
    lago = em_graus(Point(X0 + 500, Y0 + 500).buffer(40))  # ~0,5 ha
    r = _app(_hidro(lago_natural=[(lago, {"nome": "Lagoa"})]), imovel, proj, n_mf=10)
    assert r.total.is_empty
    assert r.dispensadas and "1 ha" in r.dispensadas[0]["motivo"]


def test_lago_rural_ate_20ha_faixa_50m(imovel, proj):
    lago = em_graus(box(X0 + 400, Y0 + 400, X0 + 600, Y0 + 600))  # 4 ha
    r = _app(_hidro(lago_natural=[(lago, {})]), imovel, proj, n_mf=10)
    anel = (300 * 300 - 200 * 200 - (4 - math.pi) * 50**2) / 10_000  # quadrado de 200 m com faixa de 50 m
    assert geo.area_ha(r.total) == pytest.approx(anel, abs=TOL)


# ------------------------------------------------------------------ art. 61-A


@pytest.mark.parametrize(
    "n_mf,largura,faixa",
    [
        (0.8, None, 5),     # até 1 módulo fiscal: 5 m (art. 61-A, §1º)
        (1.5, None, 8),     # 1 a 2 MF: 8 m (§2º)
        (3.0, None, 15),    # 2 a 4 MF: 15 m (§3º)
        (6.0, 8.0, 20),     # 4 a 10 MF, rio até 10 m: 20 m (Decreto 7.830, art. 19, §4º, I)
        (12.0, 8.0, 30),    # acima de 10 MF: metade da largura, mínimo 30 m (§4º, II)
    ],
)
def test_faixa_de_recomposicao_curso(imovel, proj, rio_central, n_mf, largura, faixa):
    p = {"largura_estimada_m": largura} if largura else {}
    r = _app(_hidro(curso_ate_10m=[(rio_central, p)]), imovel, proj, n_mf=n_mf)
    assert geo.area_ha(r.recompor_61a) == pytest.approx(2 * faixa * LADO / 10_000, abs=TOL)


def test_recomposicao_so_em_area_consolidada(imovel, proj, rio_central, metade_oeste, metade_leste):
    r = _app(_hidro(curso_ate_10m=[(rio_central, {})]), imovel, proj, n_mf=3.0,
             consolidada=metade_oeste, remanescente=metade_leste)
    assert geo.area_ha(r.vegetada) == pytest.approx(3.0, abs=TOL)
    assert geo.area_ha(r.recompor_61a) == pytest.approx(15 * LADO / 10_000, abs=TOL)  # só a margem oeste


def test_nascente_recompoe_15m(imovel, proj, nascente_central):
    r = _app(_hidro(nascente=[(nascente_central, {})]), imovel, proj, n_mf=6)
    assert geo.area_ha(r.recompor_61a) == pytest.approx(math.pi * 15**2 / 10_000, abs=TOL)


@pytest.mark.parametrize("n_mf,teto", [(1.5, 10.0), (3.0, 20.0), (6.0, None)])
def test_teto_do_61b(imovel, proj, rio_central, n_mf, teto):
    r = _app(_hidro(curso_ate_10m=[(rio_central, {})]), imovel, proj, n_mf=n_mf)
    if teto is None:
        assert r.teto_61b_ha is None
    else:
        assert r.teto_61b_ha == pytest.approx(teto, rel=0.01)


# ------------------------------------------------------------------ Reserva Legal


def _cob(remanescente, consolidada, pos=None) -> Cobertura:
    pos = pos if pos is not None else geo.VAZIO
    return Cobertura(classificada=True, remanescente=remanescente, consolidada=consolidada,
                     antropizada_pos_2008=pos, vegetacao_2008=geo.uniao([remanescente, pos]))


@pytest.mark.parametrize(
    "bioma,dentro_al,pct",
    [("Cerrado", False, 20), ("Mata Atlântica", False, 20), ("Amazônia", True, 80), ("Cerrado", True, 35)],
)
def test_percentual_da_rl(imovel, bioma, dentro_al, pct):
    amz = {"dentro": dentro_al, "geom": imovel} if dentro_al else {"dentro": False}
    p, _ = m_rl.percentuais(imovel, [{"nome": bioma, "geom": imovel}], amz, _cob(geo.VAZIO, imovel))
    assert p == pytest.approx(pct)


def test_rl_sem_deficit_escolhe_20_por_cento(imovel, proj, metade_oeste, metade_leste):
    cob = _cob(metade_oeste, metade_leste)
    rl = m_rl.calcular(imovel, [{"nome": "Cerrado", "geom": imovel}], {"dentro": False}, cob,
                       m_app.ResultadoAPP(), 10.0, proj)
    assert rl.rl_minima_ha == pytest.approx(20, rel=0.005)
    assert rl.rl_proposta_ha == pytest.approx(20, rel=0.01)
    assert rl.excedente_ha == pytest.approx(30, rel=0.02)
    assert rl.deficit_final_ha == 0


def test_rl_art15_conta_so_app_conservada_ou_em_recuperacao(imovel, proj, rio_central):
    # Imóvel todo consolidado, 5 MF: APP de 6 ha, mas só a faixa de 20 m do art. 61-A (4 ha) será recomposta.
    hidro = _hidro(curso_ate_10m=[(rio_central, {})])
    app = _app(hidro, imovel, proj, n_mf=5.0)
    rl = m_rl.calcular(imovel, [{"nome": "Cerrado", "geom": imovel}], {"dentro": False}, _cob(geo.VAZIO, imovel),
                       app, 5.0, proj)
    assert rl.usa_art15
    assert rl.app_computavel_ha == pytest.approx(4.0, abs=TOL)
    assert rl.deficit_final_ha == pytest.approx(20 - 4.0, abs=0.1)


def test_rl_art67_ate_4_modulos_sem_deficit(imovel, proj, metade_leste):
    veg = em_graus(box(X0, Y0, X0 + 100, Y0 + LADO))  # 10 ha
    cob = _cob(veg, geo.menos(imovel, veg))
    rl = m_rl.calcular(imovel, [{"nome": "Cerrado", "geom": imovel}], {"dentro": False}, cob,
                       m_app.ResultadoAPP(), 3.0, proj)
    assert rl.usa_art67
    assert rl.deficit_final_ha == 0
    assert rl.rl_proposta_ha == pytest.approx(10, rel=0.01)


def test_rl_servidao_sai_da_base_de_calculo(imovel, proj, metade_oeste, metade_leste):
    rl = m_rl.calcular(imovel, [{"nome": "Cerrado", "geom": imovel}], {"dentro": False},
                       _cob(metade_oeste, metade_leste), m_app.ResultadoAPP(), 10.0, proj, servidao_ha=10.0)
    assert rl.base_calculo_ha == pytest.approx(90, rel=0.005)
    assert rl.rl_minima_ha == pytest.approx(18, rel=0.005)
