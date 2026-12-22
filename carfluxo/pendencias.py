"""Lista de trabalho do analista: o que o sistema não consegue fazer sozinho, com passo a passo.

Prioridades:
- bloqueia: sem isso o SICAR não aceita o envio ou o cadastro fica pendente;
- importante: muda áreas, passivos ou a Reserva Legal;
- conferir: o sistema gerou, mas a fonte tem limitação conhecida.
Cada item diz em que etapa do Módulo de Cadastro ele entra.
"""
from __future__ import annotations

from .fontes.imagens import descrever

UF_SISTEMA_PROPRIO = {
    "BA": "SEIA/CEFIR (Inema)",
    "ES": "SICAR-ES (Idaf)",
    "MS": "SICAR-MS (Imasul)",
    "SP": "SiCAR-SP (Semil/Cetesb)",
    "TO": "SIGCAR (Naturatins)",
}
ORDEM_ETAPAS = ["Cadastrante", "Imóvel", "Domínio", "Documentação", "Geo", "Informações", "Envio"]


def _ha(v) -> str:
    v = v or 0
    return f"{v:,.2f} ha".replace(",", "X").replace(".", ",").replace("X", ".")


def _passo_2008(d: dict) -> str:
    img = (d.get("imagens") or {}).get("marco")
    if not img:
        return "Confira a situação de julho de 2008 na imagem histórica: o que estava aberto naquela data é consolidado."
    return (f"Abra a imagem de 2008 no mapa ou na ficha: {descrever(img)}. O que já estava aberto em 22/07/2008 é "
            "consolidado. O pixel tem 30 m: para faixa estreita ou área pequena, busque também imagem de alta resolução "
            "da época (Google Earth histórico).")


def montar(res) -> list[dict]:
    d, C, par = res.dados, res.camadas, res.parametros
    im, rl, ap, sob = d["imovel"], d["reserva_legal"], d["app"], d["sobreposicoes"]
    fontes = {f["id"]: f for f in d["fontes"]}
    cad = par.get("cadastro") or {}
    P: list[dict] = []

    def add(id_, etapa, prioridade, titulo, motivo, passos, base_legal=None, camada=None):
        P.append({"id": id_, "etapa": etapa, "prioridade": prioridade, "titulo": titulo, "motivo": motivo,
                  "passos": passos, "base_legal": base_legal, "camada": camada,
                  "status": "feito" if id_ in (par.get("feitos") or []) else "pendente"})

    # ------------------------------------------------------------------ sistema estadual
    uf = im.get("uf")
    if uf in UF_SISTEMA_PROPRIO:
        add("estado_sistema_proprio", "Envio", "bloqueia",
            f"{uf} usa sistema próprio de CAR: {UF_SISTEMA_PROPRIO[uf]}",
            "Os dados gerados aqui valem, mas a inscrição não é feita no SICAR federal.",
            ["Acesse o sistema estadual indicado e crie o cadastro lá.",
             ("Use os shapefiles do pacote (SIRGAS 2000) na importação do sistema estadual; confira no manual "
             "estadual o nome de cada camada."),
             "Os textos de base legal continuam valendo; o estado pode ter regras mais restritivas."],
            "gov.br/car: SICAR nos estados (06/05/2026)")

    # ------------------------------------------------------------------ cadastrante e domínio
    add("cadastrante", "Cadastrante", "bloqueia", "Informar o cadastrante",
        "Dado pessoal não existe em base pública: o sistema não preenche.",
        ["No módulo offline, aba Cadastrante: CPF, data de nascimento, nome e nome da mãe de quem faz o cadastro.",
         "Em Representante, marque se há procurador e, se ele não for o cadastrante, informe o CPF dele.",
         "No módulo web (gov.br), o login identifica o cadastrante e a Receita preenche nome e nome da mãe."],
        "IN MMA 2/2014, art. 13, I")
    add("dominio", "Domínio", "bloqueia", "Informar proprietários ou possuidores",
        "Todos os titulares da matrícula ou da posse precisam constar.",
        ["Pessoa física: CPF, data de nascimento, nome e nome da mãe de cada titular (inclua cônjuge se constar na matrícula).",
         "Pessoa jurídica: CNPJ, razão social e ao menos um representante legal com CPF.",
         "Com muitos titulares (espólio, condomínio), use 'Importar arquivo de dados' (CSV) no módulo offline.",
         "Preencha os mesmos dados no painel do CAR Fluxo para a ficha sair completa."],
        "IN MMA 2/2014, art. 13, I")

    # ------------------------------------------------------------------ imóvel
    faltam = [n for k, n in (("nome_imovel", "nome do imóvel"), ("cep", "CEP"), ("acesso", "descrição de acesso"),
                            ("sncr", "código SNCR/CCIR")) if not cad.get(k)]
    if faltam:
        add("dados_imovel", "Imóvel", "bloqueia", "Completar os dados do imóvel",
            "Faltam: " + ", ".join(faltam) + ".",
            ["Nome: o mesmo da matrícula ou do CCIR.",
             "Código SNCR: está no CCIR (Certificado de Cadastro de Imóvel Rural); é obrigatório no módulo offline.",
             "CIB (antigo NIRF): está na declaração do ITR; é opcional, mas a falta gera alerta no módulo web.",
             "Descrição de acesso: rodovia, quilômetro, estrada vicinal e referências até a porteira.",
             "Endereço de correspondência, e-mail e telefone do responsável.",
             f"Zona de localização: rural (o perímetro está no município de {im.get('municipio') or '?'}/{uf or '?'})."],
            "IN MMA 2/2014, art. 13")
    if len(im.get("municipios") or []) > 1:
        partes = "; ".join(f"{m['nome']} {m['pct']:.1f}%" for m in im["municipios"])
        add("varios_municipios", "Imóvel", "importante", "Imóvel em mais de um município",
            f"O perímetro cai em: {partes}. O SICAR pede um município e confere se o desenho o intercepta.",
            ["Use o município do CCIR ou da matrícula; na falta, o da maior parte da área.",
             "Confira se o perímetro não invade o município vizinho por erro de desenho (divisa por rio ou estrada).",
             "Se a divisa estiver certa, mantenha: a análise só verifica se há interseção com o município informado."],
            "IN MMA 2/2014, art. 43, I")
    if not par.get("area_2008_ha"):
        add("area_2008", "Imóvel", "importante", "Confirmar a área do imóvel em 22/07/2008",
            f"Recomposição de APP (art. 61-A), teto do art. 61-B e a RL do art. 67 usam a área da época. "
            f"Calculamos com a área atual: {_ha(im['area_ha'])}, {im.get('modulos_fiscais') or '?'} módulos fiscais "
            f"({im.get('faixa_tamanho') or 'porte não calculado'}).",
            ["Pergunte ao proprietário e veja na matrícula se houve desmembramento, venda de parte ou junção depois de 22/07/2008.",
             "Se houve, informe a área de 22/07/2008 no painel ('Área em 22/07/2008') e gere de novo.",
             "No módulo web isso fica na aba Imóvel ('houve alteração na área após 22/07/2008').",
             "Imóvel desmembrado: o SICAR também pede o número do CAR de origem."],
            "Lei 12.651/2012, art. 61-A, §8º, e art. 67")
    if im.get("modulo_fiscal_ha") is None:
        add("modulo_fiscal", "Imóvel", "importante", "Confirmar o módulo fiscal do município",
            "Não foi possível derivar o módulo fiscal da base do SICAR.",
            ["Consulte a tabela de módulos fiscais do Incra para o município.",
             "Informe no painel e gere de novo: as faixas de recomposição dependem disso."],
            "Lei 6.746/1979; Instrução Especial Incra 20/1980")
    if not par.get("sede"):
        add("sede", "Geo", "bloqueia", "Marcar a sede ou o ponto de referência",
            "O SICAR exige um ponto dentro do perímetro. Deixamos um ponto provisório no meio do imóvel.",
            ["No mapa do CAR Fluxo, use 'Marcar sede' e clique sobre a casa principal (veja na imagem de satélite).",
             "Sem sede (imóvel sem benfeitoria), marque a entrada principal como ponto de referência.",
             "No módulo, a feição é 'Sede ou Ponto de Referência' no grupo Imóvel."], camada="sede")

    # ------------------------------------------------------------------ documentação
    area_doc = cad.get("area_documento_ha")
    if area_doc:
        try:
            dif = 100 * (im["area_ha"] - float(area_doc)) / float(area_doc)
        except (TypeError, ValueError, ZeroDivisionError):
            dif = None
        if dif is not None and abs(dif) > 5:
            add("area_documental", "Documentação", "importante", "Área desenhada diferente da área do documento",
                f"Desenho: {_ha(im['area_ha'])}; documento: {_ha(float(area_doc))} ({dif:+.1f}%).",
                ["Confira se o perímetro inclui ou exclui glebas por engano.",
                 "Se o documento tem memorial descritivo ou certificação SIGEF, use as coordenadas dele.",
                 "Diferença real (matrícula desatualizada) deve ser explicada; a análise compara as duas áreas."],
                "IN MMA 2/2014, art. 43, II", "area_imovel")
    add("documentos", "Documentação", "bloqueia", "Informar o documento de propriedade ou posse",
        "Matrícula e dados do cartório não estão em base pública aberta.",
        [("Propriedade: tipo (certidão de registro, escritura, contrato de compra e venda, em regularização), "
         "número da matrícula, data, livro, folha, UF e município do cartório, área do documento."),
         ("Posse: escolha o tipo (título de domínio, CDRU, declaração de confrontantes, termo de autodeclaração etc.) "
         "e os dados do emissor."),
         "Vincule cada documento aos titulares cadastrados em Domínio.",
         "Informe a área do documento no painel: o CAR Fluxo compara com a área desenhada."],
        "IN MMA 2/2014, art. 13, II")
    add("rl_averbada", "Documentação", "importante", "Verificar Reserva Legal averbada na matrícula",
        "RL averbada ou aprovada prevalece sobre a RL proposta e tem de ser desenhada como está no registro.",
        ["Leia a certidão de inteiro teor da matrícula e procure averbações (AV-) de 'reserva legal' ou 'reserva florestal'.",
         "Se houver: anote número, data e área; desenhe a 'Reserva Legal Averbada' a partir do memorial ou croqui da averbação.",
         "Se a RL averbada está em outro imóvel (compensação), informe o CAR do imóvel onde ela está.",
         "Sem averbação: mantenha a 'Reserva Legal Proposta' gerada aqui."],
        "Lei 12.651/2012, art. 18, §4º e art. 30")
    add("sigef", "Documentação", "conferir", "Usar o perímetro certificado no SIGEF, se existir",
        "O módulo web do SICAR compara o perímetro com o SIGEF/SNCR. Perímetro certificado é o mais preciso.",
        ["Consulte a parcela em sigef.incra.gov.br (Consultar parcelas) pelo código do imóvel ou pelo CPF do titular.",
         "Se certificada, baixe o shapefile da parcela e envie de novo ao CAR Fluxo (entrada por arquivo).",
         "Se não houver certificação, mantenha o perímetro atual e registre a origem dele na ficha."],
        "Lei 10.267/2001; IN MMA 2/2014, art. 17")

    # ------------------------------------------------------------------ sobreposições
    # Perímetro que coincide com um CAR já inscrito (>= 90% nos dois sentidos) é, quase sempre,
    # o próprio imóvel: o caminho é retificar, não inscrever de novo.
    iguais = [s for s in sob["car"] if s["pct_do_imovel"] >= 90 and (s.get("pct_do_vizinho") or 0) >= 90]
    vizinhos = [s for s in sob["car"] if s not in iguais]
    for s in iguais:
        add("car_existente", "Imóvel", "bloqueia", "Este perímetro já tem CAR inscrito",
            f"{s['cod_imovel']} ({s.get('status') or 'situação ?'}) cobre {s['pct_do_imovel']:.0f}% do perímetro enviado "
            f"e {s['pct_do_vizinho']:.0f}% do dele está dentro deste.",
            ["Confirme com o proprietário se é o mesmo imóvel (mesma matrícula ou posse).",
             ("Se for, não faça inscrição nova: entre com o código no CAR Fluxo para puxar os dados dele e faça a "
             "retificação no SICAR com o recibo de inscrição em mãos."),
             ("Se for de outro titular sobre a mesma área (arrendamento, condomínio, posse em disputa), trate como "
             "sobreposição: confira documentos antes de seguir."),
             "Inscrição duplicada do mesmo titular gera pendência no módulo web e trava a análise."],
            "IN MMA 2/2014, art. 43, VI", "sobrep_car")
    if vizinhos:
        lista = "; ".join(f"{s['cod_imovel']} ({_ha(s['area_sobreposta_ha'])}, {s['pct_do_imovel']:.1f}% do imóvel)"
                          for s in vizinhos[:5])
        mais = f" e mais {len(vizinhos) - 5}" if len(vizinhos) > 5 else ""
        prioridade = "bloqueia" if any(s["pct_do_imovel"] >= 5 for s in vizinhos) else "importante"
        add("sobreposicao_car", "Geo", prioridade, f"Sobreposição com {len(vizinhos)} imóvel(is) do CAR",
            f"{lista}{mais}. Sobreposição deixa o cadastro pendente.",
            ["Abra a camada 'Sobreposição com outros imóveis do CAR' e veja onde está a área em comum.",
             ("Faixas finas ao longo da divisa: em geral é desenho impreciso; ajuste o seu limite pela divisa real "
             "(cerca, estrada, rio) na imagem."),
             ("Sobreposição grande: confira os documentos. Se o erro é do vizinho, ele precisa retificar o CAR dele; "
             "se é do mesmo dono (desmembramento), use o código do CAR de origem."),
             ("Se o mesmo titular tem outro CAR sobreposto em mais de 40%, o módulo web gera pendência: cancele ou "
             "retifique o cadastro antigo.")],
            "IN MMA 2/2014, art. 43, VI, e art. 46", "sobrep_car")
    elif not iguais and fontes.get("sicar", {}).get("status") != "ok":
        add("sobreposicao_car_nao_avaliada", "Geo", "importante", "Sobreposição com outros CAR não avaliada",
            "O SICAR não respondeu na hora da geração.", ["Gere de novo mais tarde ou confira na consulta pública do SICAR."])
    if sob["terras_indigenas"]:
        nomes = "; ".join(f"{t['nome']} ({t.get('fase') or 'fase ?'}, {_ha(t['area_sobreposta_ha'])})" for t in sob["terras_indigenas"])
        add("sobreposicao_ti", "Geo", "bloqueia", "Sobreposição com terra indígena", nomes,
            ["Confira a fase da TI: homologada, regularizada ou reserva gera pendência; em estudo ou delimitada gera alerta.",
             "Se o perímetro do imóvel está errado, corrija pela divisa documental.",
             "Se a sobreposição é real, o CAR não regulariza a posse: oriente o proprietário a buscar assessoria jurídica."],
            "IN MMA 2/2014, art. 43, IX", "sobrep_ti")
    elif fontes.get("funai_ti", {}).get("status") not in ("ok", None):
        add("ti_nao_avaliada", "Geo", "importante", "Terras indígenas não avaliadas", "Fonte indisponível.",
            ["Gere de novo mais tarde ou consulte o mapa da Funai."])
    if sob["unidades_conservacao"]:
        pi = [u for u in sob["unidades_conservacao"] if (u.get("grupo") or "").startswith("Prote")]
        nomes = "; ".join(f"{u['nome']} ({u.get('grupo')}, {_ha(u['area_sobreposta_ha'])})" for u in sob["unidades_conservacao"])
        passos = ["Confira o plano de manejo e as regras da UC para a área do imóvel.",
                  "RPPN do próprio imóvel: informe-a na aba Informações (é sobreposição esperada).",
                  "APA e outras de uso sustentável admitem propriedade privada: siga com o cadastro e respeite o zoneamento."]
        if pi:
            passos.insert(0, "Unidade de proteção integral: atividades em APP não podem ser consideradas consolidadas "
                             "(art. 61-A, §16); a área consolidada em APP dentro da UC precisa ser recomposta.")
        add("sobreposicao_uc", "Geo", "bloqueia" if pi else "importante", "Sobreposição com unidade de conservação",
            nomes, passos, "Lei 9.985/2000; Lei 12.651/2012, art. 61-A, §16", "sobrep_uc")
    if sob["embargos_ibama"]:
        nomes = "; ".join(f"termo {e['termo']} de {e.get('data_embargo') or '?'} ({_ha(e['area_sobreposta_ha'])})" for e in sob["embargos_ibama"])
        add("embargo", "Informações", "bloqueia", "Área embargada pelo Ibama dentro do imóvel", nomes,
            ["Peça ao proprietário o termo de embargo e o auto de infração.",
             "Responda 'sim' sobre infrações na aba Informações quando o fato for até 22/07/2008.",
             "Embargo ativo impede retificação pelo módulo web e trava crédito rural: oriente a regularização junto ao Ibama.",
             "Não desenhe a área embargada como consolidada sem conferir a data do desmatamento."],
            "Lei 9.605/1998, art. 72, VII; IN MMA 2/2014, art. 43, X", "embargo")
    elif fontes.get("ibama_embargos", {}).get("status") != "ok":
        add("embargo_nao_avaliado", "Informações", "importante", "Embargos do Ibama não avaliados", "Fonte indisponível.",
            ["Consulte servicos.ibama.gov.br (áreas embargadas) pelo município ou CPF do titular."])
    for id_, titulo, onde in (("assentamentos", "Assentamentos, quilombolas e florestas públicas não consultados",
                               "acervofundiario.incra.gov.br e o Cadastro Nacional de Florestas Públicas (SFB)"),):
        add(id_, "Geo", "conferir", titulo,
            "Essas bases não têm serviço aberto estável e não entram na geração automática.",
            [f"Consulte {onde} pela localização do imóvel.",
             "Havendo sobreposição, trate como as demais: confira documentos e o perímetro."],
            "IN MMA 2/2014, art. 43")

    # ------------------------------------------------------------------ hidrografia
    esc = im.get("escala_hidrografia")
    hid = d["hidrografia"]
    n_cursos = sum(hid.get(k, 0) for k in hid if k.startswith("curso"))
    add("hidrografia", "Geo", "importante" if esc != "1:25.000" else "conferir",
        "Conferir os cursos d'água na imagem",
        (f"Base IBGE {esc}: {n_cursos} trecho(s) de curso d'água cuja APP alcança o imóvel. "
         + ("Nessa escala a maioria dos córregos não aparece: o traçado precisa ser completado na imagem."
            if esc != "1:25.000" else "Escala boa, mas córregos de primeira ordem e alterações recentes podem faltar.")),
        ["Abra a imagem mais recente (base do SICAR, Google Earth Pro ou Planet) e siga cada linha azul do mapa.",
         "Ajuste o traçado onde a linha sair do leito; acrescente córregos visíveis pela mata ciliar ou pelo vale.",
         "Classifique cada um: perene ou intermitente gera APP; efêmero (só escoa durante a chuva) não gera.",
         ("Meça a largura do leito regular com a régua do módulo nos rios mapeados como polígono e troque a classe "
         "se precisar (até 10 m, 10–50 m, 50–200 m ...)."),
         "No módulo, importe cada classe na feição de curso d'água correspondente: o SICAR gera a APP sozinho."],
        "Lei 12.651/2012, art. 4º, I; Decreto 7.830/2012, art. 2º, XII a XIV", "curso_ate_10m")
    if hid.get("nascente"):
        add("nascentes", "Geo", "importante", f"Confirmar {hid['nascente']} nascente(s) deduzida(s)",
            "A posição vem da cabeceira do traçado do IBGE, não de vistoria.",
            ["Pergunte ao proprietário onde a água brota e onde há olho d'água, mesmo os que secam na estiagem.",
             "Na imagem, a nascente fica no início da mata ciliar, no fundo do vale; mova o ponto para lá.",
             "Acrescente nascentes que não estão no mapa; apague pontos em que não há surgência.",
             "Intermitentes também geram APP de 50 m (STF, ADI 4903)."],
            "Lei 12.651/2012, art. 4º, IV", "nascente")
    else:
        add("nascentes_ausentes", "Geo", "conferir", "Nenhuma nascente identificada automaticamente",
            "A base cartográfica não mostrou cabeceira de drenagem dentro ou perto do imóvel.",
            ["Pergunte ao proprietário se há nascente ou olho d'água e marque no mapa.",
             "Vales com mata e brejos na imagem costumam indicar nascente."], "Lei 12.651/2012, art. 4º, IV")
    if ap["dispensadas"]:
        itens = "; ".join(f"{x['feicao']} {x.get('nome') or ''} ({x['area_ha']} ha): {x['motivo']}" for x in ap["dispensadas"])
        add("aguas_dispensadas", "Geo", "conferir", "Corpos d'água sem APP calculada", itens,
            ["Confirme o tamanho do espelho d'água e se o reservatório nasceu de barramento de curso d'água natural.",
             "Reservatório de barramento: use a faixa da licença ambiental; sem licença, o SICAR aplica 30 m."],
            "Lei 12.651/2012, art. 4º, §§1º e 4º", "reservatorio")
    if hid.get("reservatorio"):
        add("reservatorio_licenca", "Geo", "conferir", "Faixa de APP do reservatório",
            "Usamos 30 m, o padrão do SICAR quando não há licença.",
            ["Peça a licença ou outorga do barramento e use a faixa definida nela.",
             "Reservatório de geração de energia ou abastecimento público é servidão administrativa do empreendedor."],
            "Lei 12.651/2012, art. 4º, III, e art. 5º", "reservatorio")
    for tipo, titulo, passos, base in (
        ("vereda", "Confirmar vereda",
         ["Vereda tem solo encharcado e, em geral, buritis; confira na imagem e em campo.",
          "Se não for vereda, apague a feição (a APP de 50 m sai junto)."], "Lei 12.651/2012, art. 4º, XI"),
        ("restinga", "Confirmar função da restinga",
         ["Restinga só é APP quando fixa dunas ou estabiliza mangue; nos demais casos é vegetação nativa comum (conta para a RL).",
          "Se for APP, desenhe-a na feição 'Restinga' do grupo APP."], "Lei 12.651/2012, art. 4º, VI"),
        ("banhado", "Conferir banhado ou área úmida",
         ["A lei federal não fixa APP para banhado; alguns estados (ex.: RS) protegem por lei própria.",
          "Mantenha a feição só se a legislação estadual exigir; ela não entrou no total de APP."], "Lei 12.651/2012, art. 6º"),
        ("manguezal", "Conferir manguezal",
         ["Manguezal é APP em toda a extensão; ajuste o limite pela imagem (vegetação típica e influência da maré)."],
         "Lei 12.651/2012, art. 4º, VII"),
    ):
        if hid.get(tipo):
            add(f"{tipo}_confirmar", "Geo", "conferir", titulo, f"{hid[tipo]} feição(ões) da base cartográfica.", passos, base, tipo)

    # ------------------------------------------------------------------ relevo
    rel = d["relevo"]
    if rel["ok"]:
        if (rel.get("amplitude_entorno_m") or 0) >= 100 and (rel.get("declividade_max_graus") or 0) >= 25:
            add("topo_morro", "Geo", "importante", "Verificar APP de topo de morro",
                f"Relevo movimentado: amplitude de {rel['amplitude_entorno_m']:.0f} m no entorno e declividade máxima de "
                f"{rel['declividade_max_graus']:.0f}°. Topo de morro não é delimitado automaticamente.",
                ["Identifique morros com altura mínima de 100 m e inclinação média acima de 25°.",
                 "A base é o plano da planície ou espelho d'água adjacente ou, em relevo ondulado, a cota do ponto de sela mais próximo.",
                 "A APP é a área acima da curva de nível de 2/3 da altura, contada da base.",
                 "Use MDT ou curvas de nível de 1:25.000 ou melhor (o Copernicus é de superfície e superestima em mata).",
                 "Desenhe o resultado na feição 'Topo de Morro'."], "Lei 12.651/2012, art. 4º, IX")
        if any(b["nome"] in ("Cerrado", "Caatinga") for b in im["biomas"]) and (rel.get("amplitude_entorno_m") or 0) >= 60:
            add("borda_chapada", "Geo", "conferir", "Verificar borda de chapada ou tabuleiro",
                "Bioma e relevo compatíveis com chapadas.",
                ["Procure a linha de ruptura entre o topo plano e a encosta.",
                 "A APP é uma faixa de no mínimo 100 m, medida na horizontal, a partir dessa linha para dentro do topo."],
                "Lei 12.651/2012, art. 4º, VIII")
        if "declividade_45" in C or "uso_restrito_25_45" in C:
            add("declividade", "Geo", "conferir", "Conferir declividades (APP > 45° e uso restrito 25° a 45°)",
                "Calculadas do MDE Copernicus 30 m, que inclui a altura das árvores.",
                ["Compare com a imagem: degraus na borda de mata podem ser falsos.",
                 "Com curvas de nível ou MDT melhores, refaça e substitua.",
                 "Uso restrito admite manejo florestal sustentável e atividade agrossilvipastoril, sem conversão de novas áreas."],
                "Lei 12.651/2012, art. 4º, V, e art. 11", "uso_restrito_25_45")
    else:
        add("relevo_indisponivel", "Geo", "importante", "Relevo não avaliado",
            "O modelo de elevação não foi lido.", ["Gere de novo; ou avalie declividade, altitude e topo de morro com outra base."])

    # ------------------------------------------------------------------ cobertura do solo
    if not d["cobertura_classificada"]:
        add("cobertura_manual", "Geo", "bloqueia", "Classificar a cobertura do solo à mão",
            "O PRODES não respondeu: remanescente, área consolidada e área antropizada após 2008 ficaram em branco.",
            ["Gere de novo; se persistir, desenhe a vegetação nativa e as áreas abertas sobre a imagem atual.",
             "Use imagem de julho de 2008 (Google Earth histórico ou Landsat 5) para separar o que já estava aberto."])
    else:
        add("cobertura", "Geo", "importante", "Conferir vegetação nativa e área consolidada",
            "Classes derivadas do PRODES (INPE). O PRODES não registra regeneração e tem área mínima mapeada.",
            [("Compare a camada de remanescente com a imagem atual: capoeira regenerada aparece como consolidada e "
             "deve virar remanescente."),
             "Plantio de eucalipto ou pinus é uso consolidado, não vegetação nativa.",
             _passo_2008(d),
             "Área sem uso há mais de 5 anos não é pousio; área em descanso até 5 anos pode ser declarada como 'Área de Pousio'."],
            "Lei 12.651/2012, art. 3º, IV e XXIV; Decreto 7.830/2012, art. 2º, XI", "remanescente")
        if (C.get("antropizada_pos_2008") and C["antropizada_pos_2008"].area_ha > 0.01) or sob["prodes_pos_2008"]:
            ev = sob["prodes_pos_2008"]
            anos = sorted({e["ano_prodes"] for e in ev})
            area_pos = C["antropizada_pos_2008"].area_ha if "antropizada_pos_2008" in C else 0
            add("desmate_pos_2008", "Geo", "importante", "Desmatamento depois de 22/07/2008",
                f"{_ha(area_pos)} desmatados segundo o PRODES (anos {', '.join(map(str, anos)) or '?'}). "
                "Não é área consolidada.",
                ["Pergunte se houve autorização de supressão (ASV); com ela, a área é uso autorizado: guarde o número.",
                 ("Sem autorização, a área dentro de APP ou da RL precisa ser recomposta integralmente; o PRA não alcança "
                 "infrações posteriores a 22/07/2008."),
                 "Confira na imagem: PRODES pode marcar como desmatamento queimadas ou cortes de silvicultura.",
                 "Desenhe como 'Área Antropizada após 2008' no grupo Cobertura do Solo."],
                "Lei 12.651/2012, art. 7º, §3º, e art. 59, §4º", "antropizada_pos_2008")
    add("pousio", "Geo", "conferir", "Perguntar sobre área em pousio",
        "Pousio não é visível em base pública.",
        ["Pergunte se há lavoura ou pasto em descanso há até 5 anos para recuperar o solo.",
         "Se houver, desenhe como 'Área de Pousio' (Cobertura do Solo)."], "Lei 12.651/2012, art. 3º, XXIV")

    # ------------------------------------------------------------------ servidão
    if d["servidao_sugerida"]:
        itens = "; ".join(sorted({s["descricao"] for s in d["servidao_sugerida"]}))
        add("servidao", "Geo", "importante", "Confirmar servidão administrativa", f"Infraestrutura cruzando o imóvel: {itens}.",
            ["Peça o documento da faixa de domínio (DNIT, DER, concessionária) ou o decreto de utilidade pública.",
             "Substitua a largura estimada pela do documento e desenhe em 'Infraestrutura Pública' ou 'Utilidade Pública'.",
             "Estradas vicinais sem declaração de utilidade pública não são servidão.",
             "Informe a área confirmada no painel: ela sai da base de cálculo da Reserva Legal."],
            "IN MMA 2/2014, art. 2º, V, e art. 43, XI", "servidao")

    # ------------------------------------------------------------------ APP e Reserva Legal
    if ap["total_ha"] > 0:
        passos = ["O SICAR recalcula a APP a partir das feições de água que você importar; compare com a camada 'APP total'.",
                  (f"Área consolidada em APP: {_ha(ap['consolidada_em_app_ha'])}; faixa mínima a recompor pelo art. 61-A: "
                  f"{_ha(ap['recompor_61a_ha'])}.")]
        if ap.get("teto_61b_ha"):
            passos.append(f"Teto do art. 61-B para este porte: {_ha(ap['teto_61b_ha'])} de recomposição.")
        if ap["recompor_pos_2008_ha"] > 0:
            passos.append(f"{_ha(ap['recompor_pos_2008_ha'])} de APP foram abertos depois de 2008: recomposição integral.")
        passos.append("Atividades em APP consolidada exigem práticas de conservação de solo e água (art. 61-A, §9º).")
        add("app_conferir", "Geo", "conferir", "Conferir APP e recomposição", f"APP total calculada: {_ha(ap['total_ha'])}.",
            passos, "Lei 12.651/2012, art. 4º e 61-A; Decreto 7.830/2012, art. 19", "app_total")

    if d["cobertura_classificada"]:
        passos = [f"Situação: {rl['situacao']}.",
                  "Discuta a localização com o proprietário: a RL pode mudar de lugar, desde que fique no imóvel e o órgão aprove.",
                  "Critérios do art. 14: plano de bacia, zoneamento, corredores com outras RL, APP e UC, e áreas mais frágeis.",
                  "No módulo, importe em 'Reserva Legal Proposta'; ela não pode sobrepor servidão nem corpo d'água."]
        if rl["usa_art15"]:
            passos.append("Cômputo da APP (art. 15): só vale se não houver conversão de novas áreas e a APP estiver "
                          "conservada ou em recomposição. Marque isso no cadastro.")
        if rl["usa_art67"]:
            passos.append("Art. 67: confirme que o imóvel tinha até 4 módulos fiscais em 22/07/2008 (matrícula da época).")
        if rl["deficit_final_ha"] > 0:
            passos.append(f"Déficit de {_ha(rl['deficit_final_ha'])}: escolha entre recompor (camada 'RL a recompor'), "
                          "regeneração natural ou compensação (CRA, arrendamento, área equivalente no mesmo bioma, doação em UC).")
        add("reserva_legal", "Geo", "importante",
            f"Definir a Reserva Legal ({rl['percentual']:.0f}%: {_ha(rl['rl_minima_ha'])})",
            "A localização gerada é uma proposta técnica; a escolha final é do proprietário com aprovação do órgão estadual.",
            passos, "Lei 12.651/2012, art. 12, 14, 15, 66 e 67", "rl_proposta")

    # ------------------------------------------------------------------ informações
    sug = []
    if d["cobertura_classificada"]:
        sug.append(f"Déficit de vegetação para RL? {'Sim' if rl['deficit_final_ha'] > 0 else 'Não'}.")
        sug.append(f"Remanescente excedente ao mínimo? {'Sim' if rl['excedente_ha'] > 0.01 else 'Não'}.")
    sug.append(f"Alteração da área após 22/07/2008? {'Sim' if par.get('area_2008_ha') else 'Não informado (perguntar)'}.")
    if ap["consolidada_em_app_ha"] > 0 or rl.get("deficit_final_ha", 0) > 0:
        sug.append("Aderir ao PRA? Recomendado: há área consolidada em APP ou déficit de RL a regularizar.")
    add("informacoes", "Informações", "bloqueia", "Responder o questionário da aba Informações",
        "Algumas respostas saem do cálculo; as demais dependem do proprietário.",
        sug + ["TAC, PRAD, RPPN, Cota de Reserva Florestal e infrações até 22/07/2008: pergunte e anexe os números.",
               "Legislação a que a RL está submetida: se averbada antes de 2012, marque a lei da época."],
        "IN MMA 2/2014, art. 13; Decreto 7.830/2012, art. 11 (adesão ao PRA)")

    # ------------------------------------------------------------------ envio
    add("envio", "Envio", "bloqueia", "Importar as camadas e enviar",
        "O pacote traz um shapefile por feição, em SIRGAS 2000 geográfico (EPSG:4674).",
        [("Módulo offline: na etapa Geo, selecione a feição (ex.: Limite do Imóvel), clique em Importar e escolha o .zip "
         "de mesmo nome da pasta 'sicar/'. Repita na ordem dos números dos arquivos."),
         "Módulo web (gov.br): na etapa Geo, use 'Importar' (KML ou SHP) em cada grupo e confirme a etapa.",
         "Não importe as camadas 'conf_' : são só para conferência (o SICAR calcula APP e totais).",
         "Compare o quadro de áreas do módulo com o quadro da ficha do CAR Fluxo; diferenças acima de 1% indicam importação errada.",
         "Offline: 'Gravar para envio' gera o arquivo .car; envie em car.gov.br e guarde o recibo. Web: 'Finalizar'.",
         "Guarde a ficha e o arquivo de fontes do pacote como memória técnica."],
        "IN MMA 2/2014, art. 11, §2º")

    ordem_p = {"bloqueia": 0, "importante": 1, "conferir": 2}
    P.sort(key=lambda p: (ORDEM_ETAPAS.index(p["etapa"]), ordem_p[p["prioridade"]]))
    return P
