"""Validação com o que já está no SICAR: pré-análise do pré-cadastro e análise do CAR inscrito.

Pré-análise (sempre): aplica ao pré-cadastro gerado aqui as verificações da análise automática do
SICAR listadas na IN MMA 2/2014, art. 43, I a XI, e cruza o perímetro com a base de imóveis já
inscritos. Diz, antes do envio, o que a análise do órgão estadual vai apontar.

Análise (quando pedida): com o código de um CAR inscrito, baixa da consulta pública do CAR o que o
proprietário declarou e compara com a referência calculada aqui (bases públicas e Lei 12.651/2012),
como faz a análise dinamizada: vegetação nativa x uso consolidado, consolidado aberto depois de
22/07/2008, APP e hidrografia omitidas, Reserva Legal abaixo do mínimo, fora do imóvel ou sem
vegetação, servidão, situação da análise e histórico de retificações.

Situação de cada item:
- pendencia: a análise deve apontar; o cadastro fica pendente ou o proprietário é notificado;
- atencao: gera passivo a regularizar ou depende de conferência na imagem ou em campo;
- conforme: nada a apontar com os dados disponíveis;
- nao_verificavel: falta um dado do analista ou a fonte não respondeu.

As tolerâncias de TOL são técnicas, não legais: absorvem a diferença entre o desenho à mão e bases de
30 m (PRODES, Copernicus). Vão no resultado para o analista saber o que foi ignorado.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from shapely.geometry import LineString, MultiLineString
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from . import geo
from .motor.camadas import nova
from .pendencias import _ha

SITUACOES = ("pendencia", "atencao", "conforme", "nao_verificavel")
ROTULO = {"pendencia": "Pendência", "atencao": "Atenção", "conforme": "Conforme", "nao_verificavel": "Não verificável"}

TOL = {
    "cobertura_m": 30.0,  # um pixel Landsat: borda do PRODES contra o desenho do proprietário
    "app_m": 20.0,  # deslocamento entre o traçado do IBGE e o rio desenhado
    "hidro_m": 30.0,  # mínimo; cresce com a escala da base do IBGE (PEC planimétrico classe A: 0,5 mm na escala)
    "pec_mm": 0.5,
    "escala_pendencia": 50000,  # hidrografia omitida só vira pendência com base de 1:50.000 ou melhor
    "perimetro_m": 5.0,
    "linha_min_m": 100.0,  # trecho de curso d'água omitido abaixo disso é ignorado
    "area_doc_pct": 5.0,  # área do documento x área desenhada (a IN não fixa tolerância)
    "conflito_ha": 0.1,  # sobreposição entre duas camadas declaradas
    "area_min_ha": 0.25,  # divergência de cobertura ignorada abaixo de max(0,25 ha; 0,5% do imóvel)
    "area_min_pct": 0.5,
    "coincidencia_min_pct": 50.0,  # parte do CAR analisado que precisa estar dentro do perímetro do processo
}
BASE_43 = "IN MMA 2/2014, art. 43"


class AnaliseInvalida(ValueError):
    """O CAR pedido não serve para comparar com este processo."""


def limiar_ha(area_ha: float) -> float:
    return max(TOL["area_min_ha"], area_ha * TOL["area_min_pct"] / 100)


def _m(v: float) -> str:
    return f"{v:,.0f} m".replace(",", ".")


def _pct(v: float, casas: int = 1) -> str:
    return f"{v:.{casas}f}%".replace(".", ",")


def _item(id_, titulo, situacao, detalhe, *, inciso=None, grupo="art43", passos=None, base_legal=None,
          camada=None, pendencia=None, valores=None) -> dict:
    assert situacao in SITUACOES, situacao
    return {"id": id_, "grupo": grupo, "inciso": inciso, "titulo": titulo, "situacao": situacao,
            "detalhe": detalhe, "passos": passos or [], "base_legal": base_legal, "camada": camada,
            "pendencia": pendencia, "valores": valores or {}}


def _resumo(itens: list[dict]) -> dict:
    return {s: sum(1 for i in itens if i["situacao"] == s) for s in SITUACOES}


def _n(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def _conclusao(itens: list[dict], sujeito: str) -> str:
    r = _resumo(itens)
    pend = [i["titulo"] for i in itens if i["situacao"] == "pendencia"]
    aten = [i["titulo"] for i in itens if i["situacao"] == "atencao"]
    if pend:
        txt = (f"{sujeito} deve ficar pendente ou receber notificação por {_n(len(pend), 'motivo', 'motivos')}: "
               + "; ".join(pend) + ".")
        if aten:
            txt += f" Há ainda {_n(len(aten), 'ponto', 'pontos')} de atenção."
    elif aten:
        vao = "vai" if len(aten) == 1 else "vão"
        txt = (f"{sujeito} não deve ficar pendente, mas {_n(len(aten), 'ponto', 'pontos')} {vao} gerar passivo ou "
               "pedir conferência: " + "; ".join(aten) + ".")
    else:
        txt = f"Com os dados disponíveis, {sujeito.lower()} não deve receber apontamento."
    if r["nao_verificavel"]:
        nv = r["nao_verificavel"]
        txt += (f" {_n(nv, 'item não pôde', 'itens não puderam')} ser verificado{'s' if nv != 1 else ''} "
                "(falta dado ou fonte).")
    return txt


def _float(v) -> float | None:
    try:
        f = float(str(v).replace(",", "."))
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def _geom(C, id_) -> BaseGeometry:
    return C[id_].geom if id_ in C and not C[id_].vazia else geo.VAZIO


# =============================================================================== situação no SICAR


def item_situacao(status: str | None, condicao: str | None, cod: str) -> dict:
    """O que a situação do cadastro no SICAR permite fazer agora (IN MMA 2/2014, art. 45)."""
    c = (condicao or "").lower()
    titulo = "Situação do CAR inscrito"
    base = "IN MMA 2/2014, art. 45"
    rotulo = f"{cod}: {status or 'situação ?'}" + (f", {condicao}" if condicao else "")
    if status in ("Cancelado", "Suspenso"):
        return _item("situacao_car", titulo, "pendencia",
                     f"{rotulo}. Cadastro {status.lower()} não regulariza o imóvel.",
                     grupo="sicar", base_legal=base,
                     passos=[("Veja na Central do Proprietário/Possuidor (car.gov.br) o motivo do "
                             f"{'cancelamento' if status == 'Cancelado' else 'suspensão'}."),
                             ("Se o motivo foi resolvido, peça ao órgão estadual a reativação ou faça nova inscrição "
                             "com o pacote gerado aqui.")])
    if "notifica" in c and "aguardando atendimento" in c:
        return _item("situacao_car", titulo, "pendencia",
                     f"{rotulo}. O órgão já analisou e notificou o proprietário: a retificação precisa responder "
                     "ao que foi notificado. Fora disso, o cadastro não pode ser alterado durante a análise.",
                     grupo="sicar", base_legal=base,
                     passos=[("Peça ao proprietário a notificação (Central do Proprietário/Possuidor em car.gov.br "
                             "ou a correspondência do órgão estadual)."),
                             ("Compare cada item notificado com a análise do CAR Fluxo e corrija o que foi pedido, "
                             "com os documentos."),
                             "Responda dentro do prazo da notificação."])
    if c.startswith("em análise"):
        return _item("situacao_car", titulo, "atencao",
                     f"{rotulo}. Com a análise em andamento, o proprietário só pode retificar para atender "
                     "notificação.", grupo="sicar", base_legal=base,
                     passos=["Aguarde o resultado ou a notificação do órgão antes de retificar.",
                             "Guarde este pré-cadastro: ele serve de base para a resposta."])
    if "aguardando regulariza" in c:
        return _item("situacao_car", titulo, "atencao",
                     f"{rotulo}. Analisado, com passivo ambiental a regularizar (PRA, recomposição ou "
                     "compensação).", grupo="sicar", base_legal="Lei 12.651/2012, art. 59; Decreto 7.830/2012",
                     passos=["Confira com o órgão estadual o termo de compromisso do PRA e os prazos.",
                             "Uma retificação agora pode reabrir a análise: só retifique o que estiver errado."])
    if "sem pend" in c:
        return _item("situacao_car", titulo, "conforme",
                     f"{rotulo}. Uma retificação faz o cadastro voltar para a fila de análise.", grupo="sicar")
    if "aguardando análise" in c:
        return _item("situacao_car", titulo, "conforme",
                     f"{rotulo}. Ainda não analisado: corrigir agora evita notificação depois.", grupo="sicar")
    if status == "Pendente":
        return _item("situacao_car", titulo, "atencao", f"{rotulo}. O cadastro tem pendência registrada no SICAR.",
                     grupo="sicar", base_legal="IN MMA 2/2014, art. 46")
    if not condicao:
        return _item("situacao_car", titulo, "nao_verificavel", f"{rotulo}. A situação da análise não veio na consulta.",
                     grupo="sicar")
    return _item("situacao_car", titulo, "atencao", f"{rotulo}.", grupo="sicar")


# =============================================================================== pré-análise


def pre_analise(res) -> dict:
    """Verificações da análise automática do SICAR aplicadas ao pré-cadastro gerado aqui."""
    d, C, par = res.dados, res.camadas, res.parametros
    im, rl, ap, sob = d["imovel"], d["reserva_legal"], d["app"], d["sobreposicoes"]
    fontes = {f["id"]: f.get("status") for f in d["fontes"]}
    cad = par.get("cadastro") or {}
    cob_ok = bool(d["cobertura_classificada"])
    area = im["area_ha"]
    I: list[dict] = []

    # --------------------------------------------------------------- situação do CAR de origem
    cod = d["entrada"].get("cod_imovel")
    if cod:
        a = d["entrada"].get("atributos_sicar") or {}
        I.append(item_situacao(a.get("status"), a.get("condicao"), cod))

    # --------------------------------------------------------------- I. município
    muns = im.get("municipios") or []
    if not muns:
        I.append(_item("municipio", "Vértices no município informado", "nao_verificavel",
                       "O município não foi identificado (IBGE não respondeu).", inciso="I",
                       base_legal=f"{BASE_43}, I"))
    elif len(muns) == 1:
        I.append(_item("municipio", "Vértices no município informado", "conforme",
                       f"Todo o perímetro está em {im.get('municipio')}/{im.get('uf')}.", inciso="I",
                       base_legal=f"{BASE_43}, I"))
    else:
        partes = "; ".join(f"{m['nome']} {_pct(m['pct'])}" for m in muns)
        I.append(_item("municipio", "Vértices no município informado", "atencao",
                       f"O perímetro cai em {len(muns)} municípios ({partes}). Os vértices fora do município "
                       "informado aparecem na análise.", inciso="I", base_legal=f"{BASE_43}, I",
                       pendencia="varios_municipios", camada="area_imovel"))

    # --------------------------------------------------------------- II. área documental
    area_doc = _float(cad.get("area_documento_ha"))
    if not area_doc:
        I.append(_item("area_documental", "Área do documento x área desenhada", "nao_verificavel",
                       "Informe a área do documento de propriedade ou posse na ficha (aba Documentação).",
                       inciso="II", base_legal=f"{BASE_43}, II", pendencia="documentos"))
    else:
        dif = 100 * (area - area_doc) / area_doc
        ok = abs(dif) <= TOL["area_doc_pct"]
        I.append(_item("area_documental", "Área do documento x área desenhada", "conforme" if ok else "atencao",
                       f"Desenho {_ha(area)}; documento {_ha(area_doc)} ({dif:+.1f}%). "
                       + ("Dentro da tolerância de 5% adotada aqui." if ok else
                          "Acima da tolerância de 5% adotada aqui (a IN não fixa um valor): a análise vai "
                          "comparar as duas áreas."), inciso="II", base_legal=f"{BASE_43}, II",
                       pendencia=None if ok else "area_documental", camada="area_imovel",
                       valores={"area_desenho_ha": area, "area_documento_ha": area_doc, "diferenca_pct": round(dif, 2)}))

    # --------------------------------------------------------------- III. percentual da RL
    base_rl = "Lei 12.651/2012, art. 12, 66 e 67; " + f"{BASE_43}, III"
    if not cob_ok:
        I.append(_item("rl_percentual", "Reserva Legal no percentual mínimo", "nao_verificavel",
                       "A cobertura do solo não foi classificada: sem vegetação nativa não há como medir a RL.",
                       inciso="III", base_legal=base_rl, pendencia="cobertura_manual"))
    elif rl.get("usa_art67"):
        I.append(_item("rl_percentual", "Reserva Legal no percentual mínimo", "conforme",
                       f"Imóvel de até 4 módulos fiscais em 22/07/2008: a RL é a vegetação nativa daquela data "
                       f"({_ha(rl['rl_proposta_ha'])}), sem déficit a compensar (art. 67).", inciso="III",
                       base_legal=base_rl, camada="rl_proposta", pendencia="reserva_legal"))
    elif (rl.get("deficit_final_ha") or 0) > 0.01:
        I.append(_item("rl_percentual", "Reserva Legal no percentual mínimo", "atencao",
                       f"RL proposta de {_ha(rl['rl_proposta_ha'])} para um mínimo de {_ha(rl['rl_minima_ha'])} "
                       f"({rl['percentual']:.0f}%). Déficit de {_ha(rl['deficit_final_ha'])} a regularizar: "
                       "recompor, deixar regenerar ou compensar, com adesão ao PRA.", inciso="III",
                       base_legal=base_rl, camada="rl_proposta", pendencia="reserva_legal",
                       valores={"deficit_ha": rl["deficit_final_ha"]}))
    else:
        exc = rl.get("excedente_ha") or 0
        I.append(_item("rl_percentual", "Reserva Legal no percentual mínimo", "conforme",
                       f"RL proposta de {_ha(rl['rl_proposta_ha'])} cobre o mínimo de {_ha(rl['rl_minima_ha'])} "
                       f"({rl['percentual']:.0f}%)." + (f" Sobram {_ha(exc)} de vegetação nativa (excedente)."
                                                       if exc > 0.01 else ""), inciso="III", base_legal=base_rl,
                       camada="rl_proposta"))

    # --------------------------------------------------------------- IV. APP
    rec = (ap.get("recompor_61a_ha") or 0) + (ap.get("recompor_pos_2008_ha") or 0)
    base_app = "Lei 12.651/2012, art. 4º e 61-A; " + f"{BASE_43}, IV"
    if ap["total_ha"] <= 0:
        I.append(_item("app", "Áreas de Preservação Permanente", "atencao",
                       "Nenhuma APP nas bases públicas. O SICAR gera a APP a partir das feições de água desenhadas: "
                       "confira a hidrografia na imagem antes de concluir que não há.", inciso="IV",
                       base_legal=base_app, pendencia="hidrografia"))
    elif rec > 0.01:
        I.append(_item("app", "Áreas de Preservação Permanente", "atencao",
                       f"APP de {_ha(ap['total_ha'])}, com {_ha(rec)} a recompor ({_ha(ap['recompor_61a_ha'])} pela "
                       f"faixa do art. 61-A e {_ha(ap['recompor_pos_2008_ha'])} de uso aberto depois de 2008). "
                       "Vira passivo a regularizar.", inciso="IV", base_legal=base_app,
                       camada="app_recompor" if "app_recompor" in C else "app_total", pendencia="app_conferir",
                       valores={"app_ha": ap["total_ha"], "recompor_ha": round(rec, 4)}))
    else:
        I.append(_item("app", "Áreas de Preservação Permanente", "conforme",
                       f"APP de {_ha(ap['total_ha'])}, sem área a recompor.", inciso="IV", base_legal=base_app,
                       camada="app_total"))

    # --------------------------------------------------------------- V. APP no cálculo da RL
    base_15 = "Lei 12.651/2012, art. 15; " + f"{BASE_43}, V"
    if not cob_ok:
        I.append(_item("app_na_rl", "APP computada na Reserva Legal", "nao_verificavel",
                       "Sem cobertura do solo classificada.", inciso="V", base_legal=base_15))
    elif not rl.get("usa_art15"):
        I.append(_item("app_na_rl", "APP computada na Reserva Legal", "conforme",
                       "A proposta não computa APP na Reserva Legal.", inciso="V", base_legal=base_15))
    else:
        pos = C["antropizada_pos_2008"].area_ha if "antropizada_pos_2008" in C else 0.0
        comp = rl.get("app_computavel_ha") or 0
        if pos > 0.01:
            I.append(_item("app_na_rl", "APP computada na Reserva Legal", "atencao",
                           f"A proposta computa {_ha(comp)} de APP na RL, mas há {_ha(pos)} abertos depois de "
                           "22/07/2008. O cômputo só vale se não implicar conversão de novas áreas (art. 15, I): "
                           "o órgão pode recusar.", inciso="V", base_legal=base_15, camada="antropizada_pos_2008",
                           pendencia="reserva_legal"))
        else:
            I.append(_item("app_na_rl", "APP computada na Reserva Legal", "conforme",
                           f"A proposta computa {_ha(comp)} de APP na RL. Declare no cadastro que essa APP está "
                           "conservada ou em recuperação e peça o cômputo (art. 15, II e III).", inciso="V",
                           base_legal=base_15, pendencia="reserva_legal"))

    # --------------------------------------------------------------- VI. sobreposição com outros imóveis
    base_vi = f"{BASE_43}, VI, e art. 46"
    car = sob["car"]
    if fontes.get("sicar") != "ok":
        I.append(_item("sobreposicao_car", "Sobreposição com outros imóveis do CAR", "nao_verificavel",
                       "A base de imóveis do SICAR não respondeu na geração.", inciso="VI", base_legal=base_vi,
                       pendencia="sobreposicao_car_nao_avaliada"))
    elif not car:
        I.append(_item("sobreposicao_car", "Sobreposição com outros imóveis do CAR", "conforme",
                       "Nenhum imóvel inscrito no SICAR se sobrepõe ao perímetro.", inciso="VI", base_legal=base_vi))
    else:
        iguais = [s for s in car if s["pct_do_imovel"] >= 90 and (s.get("pct_do_vizinho") or 0) >= 90]
        outros = [s for s in car if s not in iguais]
        for s in iguais:
            I.append(_item("car_existente", "Perímetro já inscrito no CAR", "pendencia",
                           f"{s['cod_imovel']} ({s.get('status') or '?'}) cobre {s['pct_do_imovel']:.0f}% deste "
                           f"perímetro e {s['pct_do_vizinho']:.0f}% dele está aqui dentro. Inscrição nova vira "
                           "duplicidade: o caminho é retificar o CAR existente. Use a análise do CAR inscrito para "
                           "ver o que está declarado nele.", inciso="VI", base_legal=base_vi, camada="sobrep_car",
                           pendencia="car_existente", valores={"cod_imovel": s["cod_imovel"]}))
        if outros:
            especiais = [s for s in outros if (s.get("tipo") or "").startswith(("Assentamento", "Território"))]
            grandes = [s for s in outros if s["pct_do_imovel"] >= 5 or s["area_sobreposta_ha"] >= 1]
            soma = sum(s["area_sobreposta_ha"] for s in outros)
            lista = "; ".join(f"{s['cod_imovel']} ({_ha(s['area_sobreposta_ha'])}, {_pct(s['pct_do_imovel'])})"
                              for s in outros[:4]) + (f" e mais {len(outros) - 4}" if len(outros) > 4 else "")
            if especiais or grandes:
                det = (f"{_n(len(outros), 'imóvel inscrito', 'imóveis inscritos')} sobre o perímetro, {_ha(soma)} somados: {lista}. "
                       "Constatada a sobreposição, os cadastros ficam pendentes até a retificação.")
                if especiais:
                    det += f" Inclui {_n(len(especiais), 'assentamento ou território tradicional', 'assentamentos ou territórios tradicionais')}."
                I.append(_item("sobreposicao_car", "Sobreposição com outros imóveis do CAR", "pendencia", det,
                               inciso="VI", base_legal=base_vi, camada="sobrep_car", pendencia="sobreposicao_car"))
            else:
                I.append(_item("sobreposicao_car", "Sobreposição com outros imóveis do CAR", "atencao",
                               f"Só faixas finas na divisa ({_ha(soma)} somados: {lista}). A IN deixa pendente "
                               "qualquer sobreposição e a tolerância do SICAR não é pública: ajuste a divisa.",
                               inciso="VI", base_legal=base_vi, camada="sobrep_car", pendencia="sobreposicao_car"))

    # --------------------------------------------------------------- VII. vegetação x consolidado
    base_vii = "Lei 12.651/2012, art. 3º, IV; " + f"{BASE_43}, VII"
    if not cob_ok:
        I.append(_item("vegetacao_x_consolidada", "Vegetação nativa x uso consolidado", "nao_verificavel",
                       "Sem cobertura do solo classificada.", inciso="VII", base_legal=base_vii,
                       pendencia="cobertura_manual"))
    else:
        conflito = geo.area_ha(geo.inter(_geom(C, "remanescente"), _geom(C, "consolidada")))
        if conflito >= TOL["conflito_ha"]:
            I.append(_item("vegetacao_x_consolidada", "Vegetação nativa x uso consolidado", "pendencia",
                           f"{_ha(conflito)} aparecem como vegetação nativa e como área consolidada ao mesmo tempo.",
                           inciso="VII", base_legal=base_vii, camada="consolidada", pendencia="cobertura"))
        else:
            I.append(_item("vegetacao_x_consolidada", "Vegetação nativa x uso consolidado", "conforme",
                           "Remanescente, área consolidada e área aberta depois de 2008 não se sobrepõem.",
                           inciso="VII", base_legal=base_vii))

    # --------------------------------------------------------------- VIII. consolidado em APP x UC
    base_viii = "Lei 12.651/2012, art. 61-A, §16; " + f"{BASE_43}, VIII"
    ucs = sob["unidades_conservacao"]
    if fontes.get("ucs") != "ok":
        I.append(_item("consolidada_app_uc", "Uso consolidado em APP dentro de unidade de conservação",
                       "nao_verificavel", "A base de unidades de conservação não respondeu.", inciso="VIII",
                       base_legal=base_viii))
    elif not ucs:
        I.append(_item("consolidada_app_uc", "Uso consolidado em APP dentro de unidade de conservação", "conforme",
                       "O imóvel não está em unidade de conservação.", inciso="VIII", base_legal=base_viii))
    else:
        pi, us = _ucs_por_grupo(C, ucs)
        cons_app = geo.inter(_geom(C, "consolidada"), _geom(C, "app_total"))
        a_pi, a_us = geo.area_ha(geo.inter(cons_app, pi)), geo.area_ha(geo.inter(cons_app, us))
        if a_pi >= TOL["conflito_ha"]:
            I.append(_item("consolidada_app_uc", "Uso consolidado em APP dentro de unidade de conservação",
                           "pendencia", f"{_ha(a_pi)} de uso consolidado em APP dentro de UC de proteção integral: "
                           "ali a atividade não é considerada consolidada e a APP precisa ser recomposta.",
                           inciso="VIII", base_legal=base_viii, camada="sobrep_uc", pendencia="sobreposicao_uc"))
        elif a_us >= TOL["conflito_ha"]:
            I.append(_item("consolidada_app_uc", "Uso consolidado em APP dentro de unidade de conservação",
                           "atencao", f"{_ha(a_us)} de uso consolidado em APP dentro de UC de uso sustentável: "
                           "confira o plano de manejo.", inciso="VIII", base_legal=base_viii, camada="sobrep_uc",
                           pendencia="sobreposicao_uc"))
        else:
            I.append(_item("consolidada_app_uc", "Uso consolidado em APP dentro de unidade de conservação",
                           "conforme", "Há unidade de conservação no imóvel, mas sem uso consolidado em APP dentro dela.",
                           inciso="VIII", base_legal=base_viii, camada="sobrep_uc"))

    # --------------------------------------------------------------- IX. terra indígena / X. embargo
    for id_, inciso, titulo, chave, fonte, rot, camada, pend, base in (
        ("terra_indigena", "IX", "Sobreposição com terra indígena", "terras_indigenas", "funai_ti",
         lambda t: f"{t['nome']} ({t.get('fase') or 'fase ?'}, {_ha(t['area_sobreposta_ha'])})", "sobrep_ti",
         "sobreposicao_ti", f"{BASE_43}, IX"),
        ("embargo", "X", "Sobreposição com área embargada", "embargos_ibama", "ibama_embargos",
         lambda e: f"termo {e.get('termo') or '?'} ({_ha(e['area_sobreposta_ha'])})", "embargo", "embargo",
         f"{BASE_43}, X"),
    ):
        itens = sob[chave]
        if itens:
            I.append(_item(id_, titulo, "pendencia", "; ".join(rot(x) for x in itens) + ".", inciso=inciso,
                           base_legal=base, camada=camada, pendencia=pend))
        elif fontes.get(fonte) != "ok":
            I.append(_item(id_, titulo, "nao_verificavel", "A fonte não respondeu na geração.", inciso=inciso,
                           base_legal=base))
        else:
            I.append(_item(id_, titulo, "conforme", "Nenhuma encontrada.", inciso=inciso, base_legal=base))

    # --------------------------------------------------------------- XI. servidão fora da base da RL
    base_xi = "IN MMA 2/2014, art. 2º, V, e art. 43, XI"
    serv_conf = float(par.get("servidao_confirmada_ha") or 0)
    sug = d.get("servidao_sugerida") or []
    a_sug = C["servidao"].area_ha if "servidao" in C else 0.0
    if serv_conf > 0:
        I.append(_item("servidao", "Servidão administrativa fora da base da RL", "conforme",
                       f"{_ha(serv_conf)} de servidão confirmados e descontados da base de cálculo da RL.",
                       inciso="XI", base_legal=base_xi, camada="servidao"))
    elif sug:
        I.append(_item("servidao", "Servidão administrativa fora da base da RL", "atencao",
                       f"Infraestrutura cruza o imóvel (faixa estimada de {_ha(a_sug)}), mas a servidão não foi "
                       "confirmada: a base de cálculo da RL ainda inclui a faixa.", inciso="XI", base_legal=base_xi,
                       camada="servidao", pendencia="servidao"))
    else:
        I.append(_item("servidao", "Servidão administrativa fora da base da RL", "conforme",
                       "Nenhuma infraestrutura pública identificada no imóvel.", inciso="XI", base_legal=base_xi))

    # --------------------------------------------------------------- complementares
    if cob_ok:
        pos = C["antropizada_pos_2008"].area_ha if "antropizada_pos_2008" in C else 0.0
        anos = sorted({e["ano_prodes"] for e in sob.get("prodes_pos_2008") or []})
        if pos > 0.01:
            I.append(_item("desmate_pos_2008", "Desmatamento depois de 22/07/2008", "atencao",
                           f"{_ha(pos)} abertos depois de 22/07/2008 segundo o PRODES"
                           + (f" (anos {', '.join(map(str, anos))})" if anos else "")
                           + ". Não é área consolidada; sem autorização, vira recomposição em APP e RL.",
                           grupo="complementar", base_legal="Lei 12.651/2012, art. 3º, IV, e art. 7º, §3º",
                           camada="antropizada_pos_2008", pendencia="desmate_pos_2008"))
        else:
            I.append(_item("desmate_pos_2008", "Desmatamento depois de 22/07/2008", "conforme",
                           "O PRODES não registra desmatamento no imóvel depois de 22/07/2008.", grupo="complementar",
                           base_legal="Lei 12.651/2012, art. 3º, IV"))
    I.append(_item("terras_uniao", "Terras da União, quilombos e assentamentos fora do CAR", "nao_verificavel",
                   "O SICAR calcula essas sobreposições (os valores aparecem na consulta pública de cada CAR "
                   "inscrito), mas as bases não têm serviço aberto para um perímetro novo.", grupo="complementar",
                   base_legal=BASE_43, pendencia="assentamentos",
                   passos=["Consulte o acervo fundiário do Incra (acervofundiario.incra.gov.br) pela localização.",
                           "Depois de inscrito, a análise do CAR inscrito mostra os valores que o SICAR calculou."]))

    return {"gerada_em": datetime.now(UTC).isoformat(timespec="seconds"), "itens": I, "resumo": _resumo(I),
            "conclusao": _conclusao(I, "O cadastro"), "tolerancias": TOL, "cod_sugerido": cod_sugerido(d)}


def _ucs_por_grupo(C, ucs: list[dict]) -> tuple[BaseGeometry, BaseGeometry]:
    grupo = {u.get("nome"): (u.get("grupo") or "") for u in ucs}
    feicoes = C["sobrep_uc"].feicoes if "sobrep_uc" in C else []
    pi = geo.uniao([g for g, p in feicoes if grupo.get(p.get("rotulo"), "").startswith("Prote")])
    us = geo.uniao([g for g, p in feicoes if not grupo.get(p.get("rotulo"), "").startswith("Prote")])
    return pi, us


# =============================================================================== análise do CAR inscrito


@dataclass
class Referencia:
    """O que o CAR Fluxo calculou para o perímetro do processo, nos termos da análise."""

    imovel: BaseGeometry
    cobertura_ok: bool
    remanescente: BaseGeometry = geo.VAZIO
    consolidada: BaseGeometry = geo.VAZIO
    pos_2008: BaseGeometry = geo.VAZIO
    agua: BaseGeometry = geo.VAZIO
    app: BaseGeometry = geo.VAZIO
    app_recompor: BaseGeometry = geo.VAZIO
    uso_restrito: BaseGeometry = geo.VAZIO
    servidao: BaseGeometry = geo.VAZIO
    linhas: BaseGeometry = geo.VAZIO
    nascentes: list = field(default_factory=list)
    rl_exigida_ha: float = 0.0
    rl_percentual: float = 0.0
    usa_art67: bool = False
    app_computavel_ha: float = 0.0
    uc_pi: BaseGeometry = geo.VAZIO
    escala_hidro: str | None = None


def referencia(res) -> Referencia:
    C, d = res.camadas, res.dados
    im = res.entrada.geom
    rl = d["reserva_legal"]
    linhas = [g for g, _ in C["curso_ate_10m"].feicoes] if "curso_ate_10m" in C else []
    pi, _ = _ucs_por_grupo(C, d["sobreposicoes"]["unidades_conservacao"])
    return Referencia(
        imovel=im,
        cobertura_ok=bool(d["cobertura_classificada"]),
        remanescente=_geom(C, "remanescente"),
        consolidada=_geom(C, "consolidada"),
        pos_2008=_geom(C, "antropizada_pos_2008"),
        agua=_geom(C, "agua"),
        app=_geom(C, "app_total"),
        app_recompor=geo.uniao([_geom(C, "app_recompor"), _geom(C, "app_recompor_pos_2008")]),
        uso_restrito=_geom(C, "uso_restrito_25_45"),
        servidao=_geom(C, "servidao"),
        linhas=_so_linhas(unary_union(linhas).intersection(im)) if linhas else geo.VAZIO,
        nascentes=[g for g, _ in C["nascente"].feicoes if im.contains(g)] if "nascente" in C else [],
        rl_exigida_ha=float(rl["rl_proposta_ha"] if rl.get("usa_art67") else rl["rl_minima_ha"]),
        rl_percentual=float(rl["percentual"]),
        usa_art67=bool(rl.get("usa_art67")),
        app_computavel_ha=float(rl.get("app_computavel_ha") or 0),
        uc_pi=pi,
        escala_hidro=d["imovel"].get("escala_hidrografia"),
    )


def _so_linhas(g: BaseGeometry) -> BaseGeometry:
    partes = []
    for x in getattr(g, "geoms", [g]):
        if isinstance(x, LineString):
            partes.append(x)
        elif isinstance(x, MultiLineString):
            partes.extend(x.geoms)
    if not partes:
        return geo.VAZIO
    return partes[0] if len(partes) == 1 else MultiLineString(partes)


def tol_hidro(escala: str | None) -> tuple[float, bool]:
    """Tolerância de posição da hidrografia de referência (m) e se a escala basta para apontar pendência.

    O erro de posição admitido numa carta é 0,5 mm na escala dela (PEC classe A, Decreto 89.817/1984):
    12,5 m em 1:25.000, 125 m em 1:250.000. Abaixo de TOL["hidro_m"] vale o mínimo.
    """
    digitos = "".join(ch for ch in (escala or "").split(":")[-1] if ch.isdigit())
    den = int(digitos) if digitos else 0
    if not den:
        return TOL["hidro_m"], False
    return max(TOL["hidro_m"], den * TOL["pec_mm"] / 1000), den <= TOL["escala_pendencia"]


def _nucleo(g: BaseGeometry, metros: float, proj: geo.Projetor) -> BaseGeometry:
    """Erosão em metros: tira as bordas onde fonte de 30 m e desenho à mão nunca coincidem."""
    if g.is_empty:
        return geo.VAZIO
    r = proj.m(geo.valida(g)).buffer(-metros)
    return geo.so_poligonal(proj.g(r)) if not r.is_empty else geo.VAZIO


def comparar(ref: Referencia, dec, proj: geo.Projetor, perimetro_proposto: BaseGeometry | None = None):
    """Compara o declarado com a referência. Devolve (itens, quadro, camadas {id: feições})."""
    I: list[dict] = []
    L: dict[str, list] = {}
    a = geo.area_ha
    buf = lambda g, m: geo.buffer_m(g, m, proj)
    area_dec = a(dec.perimetro)
    lim = limiar_ha(area_dec)

    d_veg, d_cons, d_app, d_rec = dec.geom("vegetacao"), dec.geom("consolidada"), dec.geom("app"), dec.geom("app_recompor")
    d_rl, d_agua, d_ur, d_serv = dec.geom("rl"), dec.geom("agua"), dec.geom("uso_restrito"), dec.geom("servidao")
    d_nasc_pts = [g for g in dec.pontos("nascente") if g.geom_type == "Point"]
    n_app_nasc = len(dec.temas.get("app_nascente_olho_dagua", []))

    # Onde a referência vale: o perímetro declarado inteiro, ou só a parte dele dentro do perímetro do processo.
    zona = dec.perimetro if perimetro_proposto is None else geo.inter(dec.perimetro, ref.imovel)

    def camada(id_, g, obs, **extra):
        if g is None or g.is_empty:
            return
        L[id_] = [(g, {"area_ha": round(a(g), 4), "obs": obs, **extra})]

    for id_, g, obs in (("decl_vegetacao", d_veg, "Remanescente de vegetação nativa"),
                        ("decl_consolidada", d_cons, "Área consolidada"), ("decl_app", d_app, "APP"),
                        ("decl_rl", d_rl, "Reserva Legal"), ("decl_agua", d_agua, "Hidrografia")):
        camada(id_, g, f"Declarado no SICAR: {obs}", fonte=f"consulta.car.gov.br {dec.cod_imovel}")
    if d_nasc_pts:
        L["decl_nascente"] = [(p, {"obs": "Nascente declarada"}) for p in d_nasc_pts]

    # --------------------------------------------------------------- perímetro
    if perimetro_proposto is not None:
        inc = geo.menos(perimetro_proposto, buf(dec.perimetro, TOL["perimetro_m"]))
        exc = geo.menos(dec.perimetro, buf(perimetro_proposto, TOL["perimetro_m"]))
        a_inc, a_exc = a(inc), a(exc)
        camada("decl_imovel", dec.perimetro, "Perímetro declarado no SICAR")
        if a_inc + a_exc >= TOL["conflito_ha"]:
            I.append(_item("perimetro", "Perímetro proposto x perímetro declarado", "atencao",
                           f"O perímetro deste processo acrescenta {_ha(a_inc)} e deixa de fora {_ha(a_exc)} em relação "
                           f"ao CAR inscrito ({_ha(area_dec)}). A retificação muda o limite do imóvel: guarde o "
                           "documento que justifica a mudança. A comparação abaixo vale para a parte comum.",
                           grupo="analise", base_legal="IN MMA 2/2014, art. 43, II, e art. 44", camada="decl_imovel",
                           valores={"acrescenta_ha": round(a_inc, 4), "exclui_ha": round(a_exc, 4)}))
        else:
            I.append(_item("perimetro", "Perímetro proposto x perímetro declarado", "conforme",
                           "Os dois perímetros coincidem.", grupo="analise", camada="decl_imovel"))

    # --------------------------------------------------------------- VII. vegetação x consolidado declarados
    base_vii = f"{BASE_43}, VII"
    vxc = geo.inter(d_veg, d_cons)
    if a(vxc) >= TOL["conflito_ha"]:
        camada("div_veg_x_cons", vxc, "Declarado como vegetação nativa e como área consolidada")
        I.append(_item("decl_veg_x_cons", "Vegetação nativa e uso consolidado no mesmo lugar", "pendencia",
                       f"{_ha(a(vxc))} foram declarados como remanescente de vegetação nativa e como área consolidada.",
                       inciso="VII", grupo="analise", base_legal=base_vii, camada="div_veg_x_cons"))
    else:
        I.append(_item("decl_veg_x_cons", "Vegetação nativa e uso consolidado no mesmo lugar", "conforme",
                       "As duas camadas declaradas não se sobrepõem.", inciso="VII", grupo="analise",
                       base_legal=base_vii))

    # --------------------------------------------------------------- cobertura x referência (PRODES)
    base_cons = "Lei 12.651/2012, art. 3º, IV"
    if not ref.cobertura_ok:
        I.append(_item("decl_consolidada_pos_2008", "Área consolidada declarada x desmatamento após 2008",
                       "nao_verificavel", "Sem cobertura do solo de referência (PRODES indisponível).", grupo="analise",
                       base_legal=base_cons))
        I.append(_item("decl_vegetacao", "Vegetação nativa declarada x referência", "nao_verificavel",
                       "Sem cobertura do solo de referência (PRODES indisponível).", grupo="analise"))
    else:
        cp = geo.inter(geo.inter(d_cons, _nucleo(ref.pos_2008, TOL["cobertura_m"] / 2, proj)), zona)
        if a(cp) >= TOL["conflito_ha"]:
            camada("div_cons_pos2008", cp, "Consolidada declarada sobre desmatamento do PRODES após 22/07/2008")
            I.append(_item("decl_consolidada_pos_2008", "Área consolidada declarada x desmatamento após 2008",
                           "pendencia", f"{_ha(a(cp))} declarados como área consolidada foram desmatados depois de "
                           "22/07/2008, segundo o PRODES. Consolidada é só a ocupação anterior a essa data: esse trecho "
                           "é área antropizada após 2008 e, dentro de APP ou de RL, recomposição integral.",
                           grupo="analise", base_legal=base_cons + ", e art. 7º, §3º", camada="div_cons_pos2008",
                           passos=[("Confira na imagem de julho de 2008 (Google Earth histórico ou Landsat 5) se a área "
                                   "já estava aberta."),
                                   "Se estava, guarde a imagem como prova: o PRODES pode ter registrado uma reabertura.",
                                   ("Se não estava, redesenhe como 'Área antropizada após 2008' e veja se há autorização "
                                   "de supressão.")]))
        else:
            I.append(_item("decl_consolidada_pos_2008", "Área consolidada declarada x desmatamento após 2008",
                           "conforme", "Nada declarado como consolidado coincide com desmatamento do PRODES depois de "
                           "22/07/2008.", grupo="analise", base_legal=base_cons))

        nucleo_veg = geo.inter(_nucleo(ref.remanescente, TOL["cobertura_m"], proj), zona)
        omit = geo.menos(geo.menos(nucleo_veg, buf(d_veg, TOL["cobertura_m"])), d_agua)
        como_cons = geo.inter(omit, d_cons)
        sem_classe = geo.menos(omit, d_cons)
        extra = geo.inter(geo.menos(d_veg, buf(ref.remanescente, TOL["cobertura_m"])), zona)
        partes, sit, cam = [], "conforme", None
        if a(como_cons) >= lim:
            camada("div_veg_cons", como_cons, "Vegetação nativa na referência, declarada como área consolidada")
            partes.append(f"{_ha(a(como_cons))} com vegetação nativa na referência foram declarados como área "
                          "consolidada")
            sit, cam = "atencao", "div_veg_cons"
        if a(sem_classe) >= lim:
            camada("div_veg_omitida", sem_classe, "Vegetação nativa na referência, sem classe declarada")
            partes.append(f"{_ha(a(sem_classe))} de vegetação nativa na referência não foram declarados")
            sit, cam = "atencao", cam or "div_veg_omitida"
        if a(extra) >= lim:
            partes.append(f"{_ha(a(extra))} declarados como vegetação estão abertos na referência (pode ser "
                          "regeneração, que o PRODES não registra)")
            sit = "atencao"
        I.append(_item("decl_vegetacao", "Vegetação nativa declarada x referência", sit,
                       ("; ".join(partes) + ". Confira na imagem atual e na de 2008.") if partes else
                       f"Declarado {_ha(a(d_veg))}; referência {_ha(a(geo.inter(ref.remanescente, zona)))}, sem "
                       "diferença acima da tolerância.", grupo="analise",
                       base_legal="Lei 12.651/2012, art. 3º, IV; Decreto 7.830/2012, art. 2º", camada=cam,
                       passos=["Abra as camadas da análise sobre a imagem de satélite.",
                               "Capoeira e mata regenerada são vegetação nativa; eucalipto e pinus são uso consolidado.",
                               "Use a imagem de julho de 2008 para decidir o que já estava aberto."] if partes else []))

    # --------------------------------------------------------------- IV. APP e hidrografia
    base_iv = "Lei 12.651/2012, art. 4º; " + f"{BASE_43}, IV"
    app_ref = geo.inter(ref.app, zona)
    if app_ref.is_empty:
        I.append(_item("decl_app", "APP e hidrografia declaradas", "conforme",
                       f"A referência não tem APP no imóvel; declarado {_ha(a(d_app))} de APP."
                       + (" A hidrografia declarada é mais detalhada que a base do IBGE." if a(d_app) > 0 else ""),
                       inciso="IV", grupo="analise", base_legal=base_iv))
    else:
        tol_h, escala_boa = tol_hidro(ref.escala_hidro)
        linha_min = max(TOL["linha_min_m"], 2 * tol_h)
        declarada = geo.uniao([d_app, d_agua])
        cobre = buf(declarada, max(TOL["app_m"], tol_h))
        app_omit = geo.menos(app_ref, cobre)
        linhas_omit = geo.VAZIO
        if not ref.linhas.is_empty:
            zona_h = buf(declarada, tol_h)
            linhas_omit = _so_linhas(ref.linhas.intersection(zona).difference(zona_h) if not zona_h.is_empty
                                     else ref.linhas.intersection(zona))
        comp = geo.comprimento_m(linhas_omit) if not linhas_omit.is_empty else 0.0
        nasc_fora = [p for p in ref.nascentes if zona.contains(p) and not cobre.contains(p)]
        partes = []
        if a(app_omit) >= lim:
            camada("div_app_omitida", app_omit, "APP de referência sem APP ou água declarada")
            partes.append(f"{_ha(a(app_omit))} de APP de referência estão fora da APP declarada")
        if comp >= linha_min:
            L["div_hidro_omitida"] = [(linhas_omit, {"obs": "Curso d'água do IBGE sem feição declarada",
                                                     "fonte": f"IBGE {ref.escala_hidro or ''}".strip()})]
            partes.append(f"{_m(comp)} de curso d'água da base do IBGE ({ref.escala_hidro or 'escala ?'}) não têm "
                          "feição de água declarada")
        if nasc_fora:
            partes.append(f"{_n(len(nasc_fora), 'nascente deduzida', 'nascentes deduzidas')} da base sem APP declarada em volta")
        forte = a(app_omit) >= lim or comp >= linha_min
        if partes and forte and escala_boa:
            sit = "pendencia"
        elif partes:
            sit = "atencao"
        else:
            sit = "conforme"
        aviso_escala = (f" Na escala {ref.escala_hidro or '?'} o traçado do IBGE pode estar deslocado até {_m(tol_h)}: "
                        "confirme na imagem antes de apontar." if partes and not escala_boa else "")
        I.append(_item("decl_app", "APP e hidrografia declaradas", sit,
                       ("; ".join(partes) + ". O SICAR só gera APP das feições de água desenhadas: curso d'água "
                        "omitido é APP que some." + aviso_escala) if partes else
                       f"APP declarada de {_ha(a(d_app))} cobre a APP de referência ({_ha(a(app_ref))}).",
                       inciso="IV", grupo="analise", base_legal=base_iv,
                       camada="div_app_omitida" if "div_app_omitida" in L else
                       ("div_hidro_omitida" if "div_hidro_omitida" in L else None),
                       pendencia="hidrografia" if partes else None,
                       passos=["Siga na imagem cada trecho marcado: mata ciliar, vale ou leito indicam curso d'água.",
                               "Curso d'água efêmero (só corre na chuva) não gera APP; perene e intermitente geram.",
                               "Na retificação, desenhe o curso d'água na feição da largura certa; o SICAR refaz a APP."]
                       if partes else []))
        rec_ref = a(geo.inter(ref.app_recompor, zona))
        if rec_ref - a(d_rec) >= lim:
            I.append(_item("decl_app_recompor", "APP a recompor", "atencao",
                           f"Declarado {_ha(a(d_rec))} de APP a recompor; a referência indica {_ha(rec_ref)} (uso "
                           "consolidado ou aberto depois de 2008 dentro da APP).", grupo="analise",
                           base_legal="Lei 12.651/2012, art. 61-A", camada="app_recompor"))

    # --------------------------------------------------------------- VIII. consolidado em APP x UC
    cons_app_uc = geo.inter(geo.inter(d_cons, d_app), ref.uc_pi)
    if a(cons_app_uc) >= TOL["conflito_ha"]:
        I.append(_item("decl_consolidada_app_uc", "Uso consolidado em APP dentro de UC de proteção integral",
                       "pendencia", f"{_ha(a(cons_app_uc))} declarados como consolidados em APP dentro de UC de "
                       "proteção integral: ali o uso não é considerado consolidado.", inciso="VIII", grupo="analise",
                       base_legal="Lei 12.651/2012, art. 61-A, §16; " + f"{BASE_43}, VIII", camada="sobrep_uc"))

    # --------------------------------------------------------------- III. Reserva Legal: percentual
    a_rl = a(d_rl)
    base_iii = "Lei 12.651/2012, art. 12, 66 e 67; " + f"{BASE_43}, III"
    escala = area_dec / a(ref.imovel) if perimetro_proposto is not None and a(ref.imovel) > 0 else 1.0
    exigida = ref.rl_exigida_ha * escala
    regra = ("vegetação nativa de 22/07/2008 fora de APP, art. 67" if ref.usa_art67
             else f"{ref.rl_percentual:.0f}% da área")
    if a_rl + 0.01 < exigida * 0.98:
        falta = exigida - a_rl
        det = (f"Declarado {_ha(a_rl)} de Reserva Legal; o mínimo é {_ha(exigida)} ({regra}). Faltam {_ha(falta)}: "
               "o proprietário precisa indicar como regulariza (recompor, regenerar ou compensar).")
        if ref.app_computavel_ha > 0 and not ref.usa_art67:
            det += f" Se pediu o cômputo da APP (art. 15), até {_ha(ref.app_computavel_ha)} de APP podem cobrir a diferença."
        I.append(_item("decl_rl_percentual", "Reserva Legal declarada no mínimo legal", "atencao", det, inciso="III",
                       grupo="analise", base_legal=base_iii, camada="decl_rl" if "decl_rl" in L else None,
                       pendencia="reserva_legal", valores={"declarada_ha": round(a_rl, 4), "minima_ha": round(exigida, 4)}))
    else:
        I.append(_item("decl_rl_percentual", "Reserva Legal declarada no mínimo legal", "conforme",
                       f"Declarado {_ha(a_rl)} de Reserva Legal; o mínimo é {_ha(exigida)} ({regra}).", inciso="III",
                       grupo="analise", base_legal=base_iii, camada="decl_rl" if "decl_rl" in L else None))

    # --------------------------------------------------------------- Reserva Legal: localização
    if not d_rl.is_empty:
        fora = geo.menos(d_rl, buf(dec.perimetro, TOL["perimetro_m"]))
        em_serv = geo.inter(d_rl, d_serv)
        partes, sit = [], "conforme"
        if a(fora) >= 0.05:
            camada("div_rl_fora", fora, "Reserva Legal declarada fora do perímetro")
            partes.append(f"{_ha(a(fora))} da RL estão fora do perímetro do imóvel")
            sit = "pendencia"
        if a(em_serv) >= TOL["conflito_ha"]:
            partes.append(f"{_ha(a(em_serv))} da RL estão sobre servidão administrativa, que não compõe a RL")
            sit = "pendencia"
        if ref.cobertura_ok:
            sem_veg = geo.inter(geo.menos(d_rl, buf(ref.remanescente, TOL["cobertura_m"])), zona)
            if a(sem_veg) >= lim:
                camada("div_rl_sem_veg", sem_veg, "Reserva Legal declarada sem vegetação nativa na referência")
                partes.append(f"{_ha(a(sem_veg))} da RL estão onde a referência não mostra vegetação nativa: ou a área "
                              "regenerou (o PRODES não registra regeneração) ou essa parte da RL terá de ser recomposta")
                sit = "atencao" if sit == "conforme" else sit
        rl_app = geo.inter(d_rl, d_app)
        if a(rl_app) >= lim and not ref.pos_2008.is_empty:
            partes.append(f"{_ha(a(rl_app))} de APP dentro da RL num imóvel com desmatamento depois de 2008: o "
                          "cômputo do art. 15 pode ser negado (art. 15, I)")
            sit = "atencao" if sit == "conforme" else sit
        cam = next((c for c in ("div_rl_fora", "div_rl_sem_veg") if c in L), "decl_rl")
        I.append(_item("decl_rl_local", "Localização da Reserva Legal declarada", sit,
                       ("; ".join(partes) + ".") if partes else
                       "A RL declarada está dentro do imóvel, sobre vegetação nativa e fora de servidão.",
                       grupo="analise", base_legal="Lei 12.651/2012, art. 14, 15 e 66; " + f"{BASE_43}, V e XI",
                       camada=cam))

    # --------------------------------------------------------------- uso restrito
    a_ur_ref = a(geo.inter(ref.uso_restrito, zona))
    if a_ur_ref >= max(lim, 1.0) and a(d_ur) < 0.2 * a_ur_ref:
        I.append(_item("decl_uso_restrito", "Uso restrito (declividade de 25° a 45°)", "atencao",
                       f"Declarado {_ha(a(d_ur))}; o relevo (Copernicus 30 m) indica {_ha(a_ur_ref)}. Nessas áreas só "
                       "cabe manejo sustentável e atividade agrossilvipastoril, sem conversão nova.", grupo="analise",
                       base_legal="Lei 12.651/2012, art. 11", camada="uso_restrito_25_45", pendencia="declividade"))

    # --------------------------------------------------------------- XI. servidão
    base_xi = "IN MMA 2/2014, art. 2º, V, e art. 43, XI"
    a_serv_ref = a(geo.inter(ref.servidao, zona))
    if a_serv_ref >= 0.05 and a(d_serv) < 0.01:
        I.append(_item("decl_servidao", "Servidão administrativa declarada", "atencao",
                       f"Infraestrutura pública cruza o imóvel (faixa estimada de {_ha(a_serv_ref)}) e nenhuma servidão "
                       "foi declarada: a base de cálculo da RL fica maior do que deveria.", inciso="XI",
                       grupo="analise", base_legal=base_xi, camada="servidao", pendencia="servidao"))
    else:
        I.append(_item("decl_servidao", "Servidão administrativa declarada", "conforme",
                       f"Declarado {_ha(a(d_serv))} de servidão" + (" (sai da base de cálculo da RL)." if a(d_serv) else "."),
                       inciso="XI", grupo="analise", base_legal=base_xi))

    # --------------------------------------------------------------- quadro comparativo
    def linha(item, dec_v, ref_v, unidade="ha", nota=None):
        dif = None if dec_v is None or ref_v is None else round(dec_v - ref_v, 4)
        return {"item": item, "declarado": None if dec_v is None else round(dec_v, 4),
                "referencia": None if ref_v is None else round(ref_v, 4), "diferenca": dif, "unidade": unidade,
                "nota": nota}

    cob = ref.cobertura_ok
    Q = [
        linha("Área do imóvel", area_dec, a(ref.imovel)),
        linha("Remanescente de vegetação nativa", a(d_veg), a(geo.inter(ref.remanescente, zona)) if cob else None),
        linha("Área consolidada", a(d_cons), a(geo.inter(ref.consolidada, zona)) if cob else None),
        linha("Área aberta depois de 22/07/2008", None, a(geo.inter(ref.pos_2008, zona)) if cob else None,
              nota="a consulta pública não publica essa camada declarada"),
        linha("Corpos d'água (polígonos)", a(d_agua), a(geo.inter(ref.agua, zona))),
        linha("APP total", a(d_app), a(app_ref)),
        linha("APP a recompor", a(d_rec), a(geo.inter(ref.app_recompor, zona))),
        linha("Reserva Legal (declarada x mínimo)", a_rl, exigida, nota=regra),
        linha("Uso restrito", a(d_ur), a_ur_ref),
        linha("Servidão administrativa", a(d_serv), a_serv_ref, nota="referência: faixa estimada, não confirmada"),
        linha("Nascentes", float(len(d_nasc_pts) or n_app_nasc),
              float(len([p for p in ref.nascentes if zona.contains(p)])), unidade="n",
              nota=None if d_nasc_pts else "declaradas contadas pelas APP de nascente"),
    ]
    return I, Q, L


def item_historico(versoes: list[dict], atual_ha: float | None) -> dict | None:
    if not versoes:
        return None
    datas = [v["data"] for v in versoes if v.get("data")]
    areas = [v["area_ha"] for v in versoes if v.get("area_ha")] + ([atual_ha] if atual_ha else [])
    det = _n(len(versoes), "versão anterior", "versões anteriores") + (f", desde {datas[0]}" if datas else "") + "."
    if len(areas) >= 2 and min(areas) > 0 and max(areas) / min(areas) > 1.10:
        return _item("historico", "Histórico de retificações", "atencao",
                     det + f" A área mudou de {_ha(areas[0])} na primeira versão para {_ha(areas[-1])} hoje. "
                     "Recomposição de APP e regra do art. 67 usam a área de 22/07/2008: confirme qual era.",
                     grupo="sicar", base_legal="Lei 12.651/2012, art. 61-A e art. 67", pendencia="area_2008",
                     valores={"area_primeira_ha": areas[0], "area_atual_ha": areas[-1]})
    return _item("historico", "Histórico de retificações", "conforme", det + " A área se manteve.", grupo="sicar")


def item_sobreposicoes_sicar(sobre: dict) -> dict:
    achadas = {k: v for k, v in sobre.items() if v and v > 0}
    if not achadas:
        return _item("sobreposicoes_sicar", "Sobreposições calculadas pelo SICAR", "conforme",
                     "O SICAR não registra sobreposição com terra indígena, unidade de conservação, território "
                     "quilombola, área embargada ou terras da União.", grupo="sicar", base_legal=f"{BASE_43}, IX e X")
    graves = {k: v for k, v in achadas.items() if k != "unidade de conservação"}
    return _item("sobreposicoes_sicar", "Sobreposições calculadas pelo SICAR", "pendencia" if graves else "atencao",
                 "O SICAR registra: " + "; ".join(f"{k} {_ha(v)}" for k, v in achadas.items()) + ".",
                 grupo="sicar", base_legal=f"{BASE_43}, VIII a X; art. 46",
                 passos=[("Confira a sobreposição na consulta pública (consulta.car.gov.br) com as camadas de áreas "
                         "restritas ligadas."),
                         "Terras da União e assentamentos: consulte o Incra; terra indígena: Funai; embargo: Ibama."])


def analisar(res, cod: str, dec=None, historico: list[dict] | None = None) -> dict:
    """Análise do CAR inscrito `cod` contra a referência do processo `res`. Acrescenta as camadas em res.camadas."""
    from .fontes import consulta_car, sicar

    if dec is None:
        dec = consulta_car.declarado(cod)
    reg_hist = None
    if historico is None:
        historico, reg_hist = sicar.historico(cod)
    ref = referencia(res)
    mesmo = res.entrada.cod_imovel == cod
    proposto = None
    if not mesmo:
        pct = 100 * geo.area_ha(geo.inter(dec.perimetro, ref.imovel)) / max(geo.area_ha(dec.perimetro), 1e-9)
        if pct < TOL["coincidencia_min_pct"]:
            raise AnaliseInvalida(
                f"Só {pct:.0f}% do CAR {cod} está dentro do perímetro deste processo: a referência calculada aqui "
                "não cobre o imóvel. Gere um processo novo com esse código."
            )
        proposto = ref.imovel
    proj = geo.Projetor.para(dec.perimetro)
    itens, quadro, camadas = comparar(ref, dec, proj, proposto)
    sit = consulta_car.situacao(dec)
    cab = [item_situacao(sit["status"], sit["situacao_analise"], cod)]
    h = item_historico(historico, sit.get("area_declarada_ha"))
    if h:
        cab.append(h)
    cab.append(item_sobreposicoes_sicar(sit["sobreposicoes_sicar_ha"]))
    for k in [k for k in res.camadas if k.startswith(("decl_", "div_"))]:
        del res.camadas[k]
    for id_, fs in camadas.items():
        res.camadas[id_] = nova(id_, fs)
    todos = cab + itens
    fontes = [dec.registro().dict()] + ([reg_hist.dict()] if reg_hist else [])
    return {
        "cod_imovel": cod,
        "gerada_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "mesmo_perimetro": mesmo,
        "situacao": sit,
        "historico": historico,
        "quadro": quadro,
        "itens": todos,
        "resumo": _resumo(todos),
        "conclusao": _conclusao(todos, "O CAR inscrito"),
        "temas_declarados": {c: len(fs) for c, fs in dec.temas.items()},
        "falhas": dec.falhas,
        "fontes": fontes,
        "tolerancias": TOL,
    }


def executar(res, cod: str) -> dict:
    """analisar() sem derrubar o processo: erro de código, de perímetro ou de fonte vira mensagem."""
    from .fontes.consulta_car import CodigoNaoEncontrado
    from .rede import FonteIndisponivel

    try:
        return analisar(res, cod)
    except (CodigoNaoEncontrado, AnaliseInvalida) as e:
        return {"cod_imovel": cod, "erro": str(e)}
    except FonteIndisponivel as e:
        return {"cod_imovel": cod, "erro": f"A consulta pública do CAR não respondeu agora ({e}). Tente de novo."}


def checar_codigo(cod: str, imovel: BaseGeometry, cod_entrada: str | None) -> None:
    """Confere, com uma consulta leve, se o código existe e cobre o perímetro do processo.

    Levanta CodigoNaoEncontrado, AnaliseInvalida ou FonteIndisponivel.
    """
    from .fontes import consulta_car

    g, _, _, _ = consulta_car.perimetro(cod)
    if cod == cod_entrada:
        return
    pct = 100 * geo.area_ha(geo.inter(g, imovel)) / max(geo.area_ha(g), 1e-9)
    if pct < TOL["coincidencia_min_pct"]:
        raise AnaliseInvalida(
            f"Só {pct:.0f}% do CAR {cod} está dentro do perímetro deste processo: a referência calculada aqui "
            "não cobre o imóvel. Gere um processo novo com esse código."
        )


def cod_sugerido(dados: dict) -> str | None:
    """Código para a análise: o da entrada ou o de um CAR inscrito com o mesmo perímetro."""
    cod = (dados.get("entrada") or {}).get("cod_imovel")
    if cod:
        return cod
    for s in (dados.get("sobreposicoes") or {}).get("car") or []:
        if s.get("pct_do_imovel", 0) >= 90 and (s.get("pct_do_vizinho") or 0) >= 90:
            return s["cod_imovel"]
    return None


__all__ = [
    "ROTULO",
    "SITUACOES",
    "TOL",
    "AnaliseInvalida",
    "Referencia",
    "analisar",
    "checar_codigo",
    "cod_sugerido",
    "comparar",
    "executar",
    "item_situacao",
    "pre_analise",
    "referencia",
]
