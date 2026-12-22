"""Ficha do cadastro na ordem das abas do Módulo de Cadastro do SICAR.

Cada campo tem estado:
- automatico: preenchido a partir de fonte pública (a fonte vai junto);
- conferir:   preenchido com suposição que o analista precisa confirmar;
- preencher:  só o analista ou o proprietário têm a informação.
Os valores digitados no painel (parametros["cadastro"]) substituem os automáticos.
"""
from __future__ import annotations

CAMPOS_ANALISTA = {
    # chave: (aba, rótulo)
    "cadastrante_cpf": ("Cadastrante", "CPF do cadastrante"),
    "cadastrante_nome": ("Cadastrante", "Nome do cadastrante"),
    "cadastrante_nascimento": ("Cadastrante", "Data de nascimento"),
    "cadastrante_mae": ("Cadastrante", "Nome da mãe"),
    "representante": ("Cadastrante", "Representante (procurador)"),
    "nome_imovel": ("Imóvel", "Nome do imóvel"),
    "cep": ("Imóvel", "CEP"),
    "acesso": ("Imóvel", "Descrição de acesso"),
    "sncr": ("Imóvel", "Código do imóvel no SNCR (CCIR)"),
    "cib": ("Imóvel", "CIB / NIRF (ITR)"),
    "correspondencia": ("Imóvel", "Endereço de correspondência"),
    "email": ("Imóvel", "E-mail"),
    "telefone": ("Imóvel", "Telefone"),
    "car_origem": ("Imóvel", "CAR de origem (se houve desmembramento)"),
    "titulares": ("Domínio", "Proprietários ou possuidores (CPF/CNPJ e nome)"),
    "tipo_documento": ("Documentação", "Tipo de documento (propriedade ou posse)"),
    "matricula": ("Documentação", "Matrícula ou número do documento"),
    "data_documento": ("Documentação", "Data do documento"),
    "livro_folha": ("Documentação", "Livro e folha"),
    "cartorio": ("Documentação", "Cartório (UF e município)"),
    "area_documento_ha": ("Documentação", "Área do documento (ha)"),
    "rl_averbada": ("Documentação", "Reserva Legal averbada (número, data, área)"),
    "pra": ("Informações", "Deseja aderir ao PRA?"),
    "tac_prad": ("Informações", "TAC, PRAD ou outro termo aprovado"),
    "rppn_crf": ("Informações", "RPPN ou Cota de Reserva Florestal no imóvel"),
}


def _campo(aba, rotulo, valor, estado, fonte=None, obs=None, chave=None):
    return {"aba": aba, "campo": rotulo, "valor": valor, "estado": estado, "fonte": fonte, "obs": obs, "chave": chave}


def montar(res) -> dict:
    d, par = res.dados, res.parametros
    im, rl, ap = d["imovel"], d["reserva_legal"], d["app"]
    cad = par.get("cadastro") or {}
    attrs = d["entrada"]["atributos_sicar"] or {}
    linhas = []

    def analista(chave, valor_padrao=None, estado_padrao="preencher", obs=None):
        aba, rot = CAMPOS_ANALISTA[chave]
        v = cad.get(chave)
        if v not in (None, ""):
            linhas.append(_campo(aba, rot, v, "informado", "analista", chave=chave))
        else:
            linhas.append(_campo(aba, rot, valor_padrao, estado_padrao, obs=obs, chave=chave))

    # Cadastrante
    for k in ("cadastrante_cpf", "cadastrante_nome", "cadastrante_nascimento", "cadastrante_mae", "representante"):
        analista(k)

    # Imóvel
    tipo = attrs.get("tipo_imovel") or "Imóvel rural"
    linhas.append(_campo("Imóvel", "Tipo de imóvel", tipo, "automatico" if attrs else "conferir",
                         "SICAR" if attrs else None, None if attrs else "assumido imóvel rural (IRU)"))
    if attrs.get("cod_imovel"):
        linhas.append(_campo("Imóvel", "Código do CAR existente (retificação)", attrs["cod_imovel"], "automatico", "SICAR",
                             f"situação: {attrs.get('status')}; inscrito em {attrs.get('data_inscricao')}"))
    analista("nome_imovel")
    linhas.append(_campo("Imóvel", "UF", im.get("uf"), "automatico", "IBGE, malha municipal 2025"))
    mun_obs = None
    if len(im.get("municipios") or []) > 1:
        mun_obs = "imóvel em mais de um município: " + "; ".join(f"{m['nome']} {m['pct']}%" for m in im["municipios"])
    linhas.append(_campo("Imóvel", "Município", f"{im.get('municipio')} ({im.get('cod_ibge')})",
                         "conferir" if mun_obs else "automatico", "IBGE, malha municipal 2025", mun_obs))
    linhas.append(_campo("Imóvel", "Zona de localização", "Rural", "conferir", None, "confirme que não está em perímetro urbano"))
    for k in ("cep", "acesso", "sncr", "cib", "correspondencia", "email", "telefone", "car_origem"):
        analista(k)
    linhas.append(_campo("Imóvel", "Área do imóvel (ha)", im["area_ha"], "automatico", "cálculo geodésico (GRS80)"))
    linhas.append(_campo("Imóvel", "Área em 22/07/2008 (ha)", im["area_2008_ha"],
                         "informado" if par.get("area_2008_ha") else "conferir",
                         "analista" if par.get("area_2008_ha") else None,
                         None if par.get("area_2008_ha") else "assumida igual à atual"))
    linhas.append(_campo("Imóvel", "Módulo fiscal do município (ha)", im.get("modulo_fiscal_ha"),
                         "automatico" if im.get("modulo_fiscal_ha") else "preencher", im.get("modulo_fiscal_fonte")))
    linhas.append(_campo("Imóvel", "Tamanho em módulos fiscais", im.get("modulos_fiscais"),
                         "automatico" if im.get("modulos_fiscais") else "preencher", "área / módulo fiscal",
                         im.get("faixa_tamanho")))
    biomas = "; ".join(f"{b['nome']} {b['pct']}%" for b in im["biomas"]) or None
    linhas.append(_campo("Imóvel", "Bioma", biomas, "automatico" if biomas else "preencher", "IBGE, biomas 1:250.000"))
    linhas.append(_campo("Imóvel", "Amazônia Legal", "Sim" if im["amazonia_legal"]["dentro"] else "Não", "automatico",
                         "IBGE, limite da Amazônia Legal"))

    # Domínio e documentação
    analista("titulares")
    for k in ("tipo_documento", "matricula", "data_documento", "livro_folha", "cartorio", "area_documento_ha", "rl_averbada"):
        analista(k)

    # Geo (resumo por feição)
    for cam in res.camadas.values():
        if not cam.sicar or cam.vazia:
            continue
        val = f"{cam.area_ha:.4f} ha" if cam.tipo_geom == "Polygon" else f"{len(cam.feicoes)} feição(ões)"
        linhas.append(_campo("Geo", cam.sicar, val, "automatico" if cam.status == "automatico" else "conferir",
                             (cam.feicoes[0][1].get("fonte") if cam.feicoes else None), cam.nota or None))

    # Informações
    if d["cobertura_classificada"]:
        linhas.append(_campo("Informações", "Existe déficit de vegetação nativa para a RL?",
                             "Sim" if rl["deficit_final_ha"] > 0 else "Não", "automatico", "cálculo do CAR Fluxo",
                             f"RL mínima {rl['rl_minima_ha']:.2f} ha; remanescente fora de APP {rl['remanescente_fora_app_ha']:.2f} ha"))
        linhas.append(_campo("Informações", "Existe remanescente excedente ao mínimo da RL?",
                             "Sim" if rl["excedente_ha"] > 0.01 else "Não", "automatico", "cálculo do CAR Fluxo"))
    linhas.append(_campo("Informações", "Houve alteração na área do imóvel após 22/07/2008?",
                         "Sim" if par.get("area_2008_ha") else None,
                         "informado" if par.get("area_2008_ha") else "preencher"))
    linhas.append(_campo("Informações", "Infrações até 22/07/2008 (supressão em APP, RL ou uso restrito)?",
                         None, "preencher", None,
                         "há embargo do Ibama no imóvel" if d["sobreposicoes"]["embargos_ibama"] else None))
    sugestao_pra = "Recomendado" if (ap["consolidada_em_app_ha"] > 0 or rl.get("deficit_final_ha", 0) > 0) else None
    analista("pra", sugestao_pra, "conferir" if sugestao_pra else "preencher",
             "há APP consolidada ou déficit de RL" if sugestao_pra else None)
    analista("tac_prad")
    analista("rppn_crf")

    total = len(linhas)
    resumo = {e: sum(1 for x in linhas if x["estado"] == e) for e in ("automatico", "informado", "conferir", "preencher")}
    resumo["total"] = total
    resumo["pct_preenchido"] = round(100 * (resumo["automatico"] + resumo["informado"]) / total, 1) if total else 0
    return {"campos": linhas, "resumo": resumo}
