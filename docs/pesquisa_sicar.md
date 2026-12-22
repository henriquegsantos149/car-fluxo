# Pesquisa: Módulo de Cadastro do SICAR (08/12/2026)

Base usada para alinhar o CAR Fluxo ao SICAR. Páginas citadas são as do PDF.

**Fontes oficiais lidas**
- [CAD] Manual do Usuário Módulo de Cadastro v3.7, maio/2026 (offline): https://www.gov.br/car/pt-br/central-de-conteudo/manuais
- [PRE] Manual do Cadastro Pré-Preenchido v2.0, abril/2026 (web, login gov.br)
- [RD] Manual da Retificação Dinamizada, 2023
- [IN] IN MMA 2/2014: https://www.car.gov.br/leis/IN_CAR.pdf
- [NT] Nota Técnica das Bases de Referência da Análise Dinamizada, SFB/Mapa, jun/2021

## Dois módulos oficiais
- Offline (gera o arquivo `.car`): Cadastrante, Imóvel, Domínio, Documentação, Geo, Informações.
- Web pré-preenchido (gov.br, desde nov/2025): Identificação, Imóvel, Documentação, Representante, Geo, Alertas e Pendências, Resumo. Puxa nome e nome da mãe da Receita, SNCR e SIGEF; dispensa `.car` e `.ret`. AST e PCT continuam no offline.

## Campos por etapa (resumo)
- **Cadastrante**: CPF, data de nascimento, nome, nome da mãe; representante (não possui / é o cadastrante / outro CPF).
- **Imóvel**: nome, UF, município, CEP, descrição de acesso, zona (rural/urbana), código SNCR (obrigatório no offline), CIB/NIRF (opcional), endereço de correspondência, e-mail, telefone; no web, "houve alteração da área após 22/07/2008" abre "área em 22/07/2008". A sede é um ponto desenhado no Geo.
- **Domínio**: PF (CPF, nascimento, nome, mãe) ou PJ (CNPJ, razão social, representante legal).
- **Documentação**: propriedade (certidão de registro, contrato de compra e venda, em regularização, escritura, imissão de posse; matrícula, data, livro, folha, cartório) ou posse (autorização de ocupação, carta de anuência, CDRU, título de domínio, declaração de confrontantes, termo de autodeclaração etc.). RL averbada/aprovada não averbada: número, data, área, se está dentro do imóvel, se compensa outro imóvel.
- **Informações** (offline): adesão ao PRA; déficit de RL e alternativa (compensar, regeneração natural, recompor; formas de compensação: CRA, arrendamento, área equivalente, doação em UC); TAC; PRAD; infrações até 22/07/2008; excedente de vegetação; RPPN; CRF; legislação da RL; alteração de área após 22/07/2008.

## Etapa Geo (cinco grupos)
| Grupo | Feições desenhadas | O sistema calcula |
|---|---|---|
| Imóvel | Limite do imóvel (polígono único), sede ou ponto de referência (ponto) | módulos fiscais |
| Cobertura do solo | Área consolidada, remanescente de vegetação nativa, área antropizada após 2008, área de pousio | antropizada não vetorizada, área não classificada |
| Servidão administrativa | Infraestrutura pública, utilidade pública (linha pede largura), reservatório para abastecimento ou energia (pede faixa da licença) | servidão total, entorno de reservatório |
| APP / uso restrito | Corpos d'água (abaixo), manguezal, restinga, banhado, topo de morro, altitude > 1.800 m, borda de chapada, declividade > 45°; uso restrito 25–45° e pantaneiro | APP a partir dos corpos d'água |
| Reserva Legal | Proposta, aprovada e não averbada, averbada, vinculada à compensação | quadro de áreas |

APP gerada pelo SICAR a partir da feição desenhada: curso d'água até 10 m → 30 m; 10–50 → 50; 50–200 → 100; 200–600 → 200; > 600 → 500; lago/lagoa natural → 50 m (até 20 ha) ou 100 m; nascente → 50 m; reservatório artificial → 30 m ou o valor da licença; vereda → 50 m.

## Importação de arquivos
- IN 2/2014, art. 11 §2º: SIRGAS 2000, SAD-69 ou WGS 84; geográficas ou UTM com fuso. Camadas separadas por tema; polígonos fechados.
- O web aceita KML ou SHP; o offline aceita shp/kml/gpx.
- Não há norma federal pública com o conteúdo exigido do `.zip`, limites de feições ou tolerâncias. Referência estadual (SiCAR-SP): zip com .shp/.shx/.dbf/.prj, um shapefile por camada, um único polígono na camada do imóvel. **Testar no módulo real.**

## Análise dinamizada (IN 2/2014, art. 43)
Vértices no município; área documental x desenhada; percentual de RL; APP; APP dentro da RL; sobreposição entre imóveis; vegetação nativa x uso consolidado; uso consolidado em APP x UC; sobreposição com TI e com embargos; **exclusão das servidões no cálculo da RL**. Sobreposição deixa o cadastro pendente (art. 46).

Texto do art. 43 conferido no PDF da IN (car.gov.br/leis/IN_CAR.pdf).

## Consulta pública do CAR (consulta.car.gov.br)
- WFS aberto em `https://consulta.car.gov.br/geoserver/consulta_publica/wfs`, espaço `consulta_publica`. O site usa reCAPTCHA no download em lote; o WFS não tem captcha nem login.
- Perímetro e atributos por tipo de inscrição: `mv_iru` (imóvel rural), `mv_ast` (assentamento), `mv_pct` (povos e comunidades tradicionais). Trazem situação, condição da análise, datas e número de retificações.
- Uma camada por tema declarado na etapa Geo, filtrável por `cod_imovel`: `vegetacao_nativa`, `area_consolidada`, `area_pousio`, `arl_proposta`/`arl_averbada`/`arl_aprovada_nao_averbada`, `rio_*`, `nascente_olho_dagua`, `lago_natural`, reservatórios, vereda, manguezal, restinga, banhado, `app_*`, `app_escadinha_*` (APP a recompor), `area_uso_restrito_*`, `area_servidao_administrativa_total`. Lista completa em `carfluxo/fontes/consulta_car.py`.
- Sobreposições que o próprio SICAR calculou, em hectares, nos atributos do perímetro: `sobreposicao_area_indigena`, `_unidade_conservacao`, `_quilombo`, `_area_embargada`, `_terras_da_uniao`.
- Versões anteriores do cadastro: `sicar:sicar_imoveis_historico_<uf>` no GeoServer do SICAR (geoserver.car.gov.br).
- **(não confirmado)**: a camada de glebas veio vazia nas consultas feitas; não se sabe se é sempre assim.

## Estados (gov.br/car, 06/05/2026)
- Sistema próprio: BA, ES, MS, SP, TO.
- Submódulos do SICAR em infraestrutura estadual: AC, MT, MG, PA, RS, RO.
- SICAR federal: AL, AP, AM, CE, DF, GO, MA, PB, PR, PE, PI, RJ, RN, RR, SC, SE.
- GO e PR podem ter migrado para sistema próprio (fontes secundárias; não confirmado).

## Lacunas sem fonte pública
Formato interno do `.car`; regras de upload de shapefile do módulo federal; valores do campo `nom_tema` da base pública; uso de PRODES como base da análise dinamizada.
