# Metodologia do CAR Fluxo

Como cada número e cada camada são produzidos, de que base vêm e em que artigo se apoiam. Os parâmetros legais ficam em `carfluxo/regras/codigo_florestal.yaml`, cada um com a citação; mudar uma regra é mudar esse arquivo.

Itens marcados **(não confirmado)** são decisões técnicas que não consegui conferir numa fonte oficial.

## 1. Perímetro

| Entrada | Como é lida |
|---|---|
| Código do CAR | Camada `sicar:sicar_imoveis_<uf>` do GeoServer público do SICAR (geoserver.car.gov.br), com área declarada, situação, condição e módulos fiscais. |
| KML/KMZ | Polígonos do arquivo; se não houver, linha fechada (comum no Google Earth). Altitude descartada. |
| Shapefile (.zip) | Lido com GDAL; reprojetado pelo .prj. Sem .prj e com coordenadas projetadas, o sistema pede o EPSG. |
| GeoJSON, GeoPackage, WKT, desenho | Lidos direto; GeoJSON com `crs` diferente de 4674/4326 é reprojetado. |

Todas as entradas saem em SIRGAS 2000 geográfico (EPSG:4674), que é o que o SICAR usa. WGS 84 é aceito sem conversão (diferença de centímetros; a IN MMA 2/2014, art. 11, §2º, aceita SIRGAS 2000, SAD 69 e WGS 84). Geometria inválida é corrigida (`make_valid`) com aviso para o analista; perímetro fora do Brasil, com latitude e longitude trocadas ou com menos de 0,01 ha é recusado.

Áreas são geodésicas (elipsoide GRS80), independentes de projeção. Distâncias (faixas de APP, buffers) são medidas na zona UTM SIRGAS 2000 do centroide do imóvel.

## 2. Localização

- **Município e UF**: malha municipal IBGE 2025. Imóvel em mais de um município aparece com o percentual de cada um.
- **Bioma**: Biomas do Brasil 1:250.000, IBGE 2025.
- **Amazônia Legal**: limite IBGE.
- **Módulo fiscal**: com código do CAR, área declarada ÷ módulos fiscais do próprio imóvel no SICAR. Sem código, mediana dessa razão entre até 60 imóveis do município no SICAR, arredondada. **(não confirmado)**: o valor oficial está na tabela do INCRA por município; a mediana reproduz esse valor nos municípios testados, mas não foi validada em escala.

## 3. Cobertura do solo (aba Geo, grupo Cobertura do Solo)

Fonte: PRODES (INPE/TerraBrasilis) do bioma.

- Desmatamento acumulado (até 2007 na Amazônia, até 2000 nos outros biomas): pedido por WMS e vetorizado (resolução de 5 a 20 m conforme o tamanho da área), porque as feições originais têm milhares de km².
- Desmatamento anual e resíduo: por WFS, com ano e data da imagem.
- O ano PRODES vai de agosto a julho (ano 2008 = ago/2007 a jul/2008), então "ano ≤ 2008" aproxima o marco de 22/07/2008.

Classes:

| Classe | Regra | Base legal |
|---|---|---|
| Área consolidada | desmatado até o ano PRODES 2008 | Lei 12.651, art. 3º, IV |
| Área antropizada após 22/07/2008 | desmatado a partir do ano PRODES 2009 | art. 3º, IV (a contrário) |
| Remanescente de vegetação nativa | o resto do imóvel, fora d'água | art. 3º |

Limites: o PRODES não registra regeneração (capoeira sobre área desmatada antes de 2008 aparece como consolidada) e tem área mínima mapeada; na Amazônia, o desmatamento antigo vem em polígonos grandes que engolem matas ciliares estreitas. A pendência "Conferir a cobertura do solo" pede a conferência na imagem. Pousio (art. 3º, XXIV) não é identificável por imagem anual e fica com o analista.

### Imagem do marco e atual

Fonte: Landsat 5, 7, 8 e 9 (USGS/NASA, Collection 2 nível 2) pelo catálogo STAC do INPE, pixel de 30 m.

- **Marco**: cenas de 01/04/2007 a 22/07/2008. Nenhuma cena posterior entra, nem para preencher falha. **Atual**: Landsat 8 e 9 dos últimos 12 meses.
- Cada pixel com nuvem, sombra, névoa, saturação ou falha é descartado, com um pixel de folga em volta.
- A cena principal é a que melhor junta pixels válidos sobre o imóvel, proximidade da data e estação seca, quando pasto e mata se separam melhor. Os pesos são escolha técnica **(não confirmado)**.
- Nuvem e as faixas sem dado do Landsat 7 são preenchidas pelas cenas seguintes. A ficha informa cada data usada e a parte do imóvel que ela cobre.
- As duas imagens usam o mesmo realce. Falsa cor: infravermelho médio, infravermelho próximo e vermelho.
- Cobertura abaixo de 30% do imóvel não gera imagem. Se o catálogo não responder, o pré-cadastro segue e a fonte aparece como indisponível.

A imagem é evidência visual: não altera o cálculo de áreas, que vem do PRODES. Serve para achar o que o PRODES não registra, como mata que voltou depois de 2008.

## 4. Hidrografia (grupo APP e Uso Restrito)

Fonte: Base Cartográfica Contínua do IBGE, 1:25.000 (BC25) onde há drenagem mapeada perto do imóvel, senão 1:250.000 (BC250, 2017).

| Feição IBGE | Feição do SICAR |
|---|---|
| Trecho de drenagem (linha) | Curso d'água natural de até 10 m |
| Massa d'água de rio (polígono) | Curso d'água da classe da largura média, estimada por 2 × área ÷ perímetro |
| Lago, lagoa, meandro abandonado | Lago ou lagoa natural |
| Represa, açude | Reservatório artificial |
| Terreno sujeito a inundação (brejo) | Vereda no Cerrado; banhado nos outros biomas (conferir) |
| Mangue, restinga | Manguezal, restinga (conferir função) |
| Canal | ignorado, com aviso (canal artificial não gera APP) |

**Nascentes** são deduzidas: ponta solta de drenagem (sem ligação com outra linha ou com massa d'água), dentro do imóvel ou a até 55 m dele; com o relevo disponível, só a ponta mais alta do trecho conta. A posição precisa ser confirmada em campo ou na imagem.

**Recorte para exportação**: cada feição de água é recortada no limite do imóvel mais a faixa de APP dela (30 m para curso até 10 m, 50 m para nascente e assim por diante, mais 10 m de folga). O trecho além disso não gera APP dentro do imóvel, então o recorte não muda a APP e evita importar quilômetros de rio do vizinho. **(não confirmado)**: se o módulo do SICAR aceita, recusa ou recorta feições de água que passam do limite do imóvel.

## 5. APP (art. 4º)

O SICAR gera a APP a partir das feições de água; o CAR Fluxo calcula a mesma APP para conferência e para a Reserva Legal.

| Feição | Faixa | Base legal |
|---|---|---|
| Curso d'água até 10 m / 10 a 50 / 50 a 200 / 200 a 600 / acima de 600 m | 30 / 50 / 100 / 200 / 500 m | art. 4º, I |
| Lago natural rural até 20 ha / acima de 20 ha | 50 / 100 m; sem APP abaixo de 1 ha | art. 4º, II, a, e §4º |
| Reservatório artificial que barra curso d'água | 30 m (padrão do SICAR sem licença); sem APP abaixo de 1 ha ou se não barra curso d'água | art. 4º, III, §§1º e 4º |
| Nascente (perene ou intermitente) | raio de 50 m | art. 4º, IV; STF, ADI 4903 |
| Vereda | o brejo e mais 50 m | art. 4º, XI |
| Manguezal | toda a extensão | art. 4º, VII |
| Declividade acima de 45° | a própria encosta | art. 4º, V |
| Altitude acima de 1.800 m | a própria área | art. 4º, X |

A faixa conta a partir da borda da feição: o espelho d'água e o leito não são APP. Topo de morro (art. 4º, IX) e borda de chapada (art. 4º, VIII) não são calculados: o modelo de 30 m não sustenta a delimitação; ficam como pendência quando o relevo sugere que podem existir.

**Uso restrito** (art. 11): declividade entre 25° e 45°, do Copernicus DEM GLO-30. Planície pantaneira (art. 10) aproximada pelo limite do bioma Pantanal.

## 6. Recomposição em área consolidada (art. 61-A)

Vale para APP em área consolidada. O tamanho é o do imóvel em 22/07/2008, em módulos fiscais (informe a área de 2008 se mudou).

| Feição | Faixa mínima de recomposição |
|---|---|
| Curso d'água, imóvel até 1 / 1 a 2 / 2 a 4 MF | 5 / 8 / 15 m (art. 61-A, §§1º a 3º) |
| Curso d'água até 10 m, imóvel de 4 a 10 MF | 20 m (Decreto 7.830/2012, art. 19, §4º, I) |
| Demais casos acima de 4 MF | metade da largura do rio, entre 30 e 100 m (Decreto 7.830, art. 19, §4º, II) |
| Nascente | raio de 15 m (art. 61-A, §5º) |
| Lago natural | 5 / 8 / 15 / 30 m conforme o tamanho (art. 61-A, §6º) |
| Vereda | 30 m até 4 MF, 50 m acima (art. 61-A, §7º) |

Teto do art. 61-B: imóvel até 2 MF não recompõe mais que 10% da área; de 2 a 4 MF, 20%. Quando a recomposição passa do teto, aparece uma nota.

Área antropizada depois de 22/07/2008 dentro de APP é recomposição integral (sem as faixas reduzidas).

## 7. Reserva Legal (art. 12, 15, 67)

1. **Percentual**: 80% em floresta na Amazônia Legal, 35% em cerrado na Amazônia Legal, 20% nos campos gerais da Amazônia Legal e no resto do país (art. 12). Imóvel em mais de uma situação recebe o percentual ponderado pela área. Na Amazônia, área mapeada pelo PRODES como não floresta é tratada como cerrado e marcada para conferir.
2. **Base de cálculo**: área do imóvel menos a servidão administrativa confirmada pelo analista (a sugerida não é descontada).
3. **Vegetação disponível**: remanescente fora de APP, sem fragmentos menores que 100 m².
4. **Sem déficit**: a proposta escolhe primeiro as manchas encostadas na APP (formam corredor), depois as maiores, e corta a última para fechar o mínimo. O que sobra é excedente (pode virar Cota de Reserva Ambiental ou servidão ambiental, art. 15, §2º, e art. 44).
5. **Com déficit**, em ordem:
   - imóvel de até 4 MF em 22/07/2008: a RL é a vegetação nativa que existia nessa data (art. 67), sem déficit a compensar; o que foi desmatado depois de 2008 dentro dela precisa ser recomposto;
   - senão, se permitido, computa a APP na RL (art. 15): **só a APP com vegetação nativa e a APP que será recomposta** (art. 15, II: "conservada ou em processo de recuperação"); APP consolidada fora da faixa do art. 61-A continua em uso e não entra;
   - o que ainda faltar é déficit. O sistema sugere uma área de "RL a recompor" encostada na vegetação existente, fora de APP e de água; as alternativas são regeneração, plantio ou compensação no mesmo bioma (art. 66).

## 8. Servidão administrativa

Sugestão a partir da infraestrutura do IBGE (BC250): rodovia federal, estadual ou concedida, ferrovia, linha de transmissão e duto, com faixa de domínio típica por lado do eixo (35, 15, 15, 20 e 10 m). Estrada vicinal não entra. É só sugestão: a faixa real está no documento da concessionária ou do DNIT/DER, e só a servidão confirmada sai da base da Reserva Legal.

## 9. Sobreposições e alertas

| Alerta | Fonte |
|---|---|
| Outros imóveis do CAR | GeoServer do SICAR (cancelados são ignorados). Perímetro que coincide em 90% ou mais nos dois sentidos com um CAR inscrito vira pendência de retificação. |
| Terra indígena | WFS da Funai; se fora do ar, camada do TerraBrasilis |
| Unidade de conservação | camadas de unidades de conservação do TerraBrasilis, por bioma, com grupo (proteção integral ou uso sustentável). **(não confirmado)**: data de atualização dessas camadas em relação ao CNUC do MMA |
| Embargo do Ibama | serviço ArcGIS público do Ibama; nome e CPF/CNPJ do autuado não são consultados (LGPD) |
| Desmatamento após 2008 | PRODES anual do bioma |

Assentamentos do INCRA e o acervo fundiário (SIGEF/SNCI) não têm serviço aberto estável: ficam como pendência com o caminho da consulta.

## 10. Fontes e cache

Cada fonte consultada vai para `resultado.json` e para a ficha com órgão, endereço, data da consulta e situação (consultada, indisponível, sem cobertura). Fonte fora do ar não trava a geração: o item que depende dela vira pendência "não avaliado". As respostas ficam em `dados/cache/` por família (SICAR 7 dias, PRODES 90, restrições 30, IBGE 365, relevo 10 anos).

## 11. Validação com o SICAR

Duas etapas, na aba Validação da interface, na seção "Validação com o SICAR" da ficha e em `resultado.json` (`pre_analise` e `analise`).

**Pré-análise** (sempre roda, sobre o pré-cadastro gerado). Repete as verificações da análise dinamizada do SICAR (IN MMA 2/2014, art. 43, incisos I a XI) antes do envio, para o analista corrigir o que daria notificação:

| Inciso | Verificação | Como sai |
|---|---|---|
| I | vértices no município informado | conforme; atenção se o perímetro cai em mais de um município |
| II | área do documento x área desenhada | não verificável até o analista informar a área do documento na ficha; diferença acima de 5% vira atenção |
| III | Reserva Legal no percentual mínimo (art. 12, com art. 15 e 67) | conforme; atenção com o déficit em ha a recompor, regenerar ou compensar |
| IV | APP | conforme sem área a recompor; atenção com APP a recompor ou sem APP nas bases públicas |
| V | APP computada na Reserva Legal | conforme; atenção se a proposta computa APP na RL e houve abertura depois de 2008 (art. 15, I) |
| VI | sobreposição com outros imóveis do CAR | pendência acima de 5% do imóvel ou 1 ha, ou com assentamento e território tradicional; faixa fina na divisa vira atenção; perímetro coincidente (90% ou mais nos dois sentidos) vira retificação do CAR existente |
| VII | vegetação nativa x uso consolidado | pendência se as duas camadas se cruzam |
| VIII | uso consolidado em APP dentro de UC | proteção integral: pendência; uso sustentável: atenção |
| IX | terra indígena | pendência |
| X | embargo do Ibama | pendência |
| XI | servidão fora da base da RL | conforme quando a servidão confirmada sai da base; atenção quando há servidão sugerida e não confirmada |

Fonte fora do ar deixa o item "não verificável", nunca conforme. Complementares, fora do art. 43: desmatamento do PRODES após 22/07/2008 (atenção) e terras da União, quilombos e assentamentos (não verificável: sem serviço aberto estável). Quando a entrada é um código, entra também a situação do CAR no SICAR (cancelado ou suspenso: pendência; em análise ou aguardando regularização: atenção).

**Análise** (opcional, sobre um CAR já inscrito). Lê o que o proprietário declarou, tema a tema, na consulta pública do CAR (WFS `consulta.car.gov.br/geoserver/consulta_publica/wfs`, um imóvel por vez, sem captcha nem login) e compara com a referência montada pelo CAR Fluxo (PRODES, IBGE, APP calculada):

- **Recorte**: só se compara dentro da zona comum (perímetro declarado ∩ perímetro do processo). Se menos de 50% do CAR estiver dentro do perímetro do processo, a análise é recusada: o código é de outro imóvel. A Reserva Legal exigida é reescalada pela razão das áreas.
- **Borda do PRODES**: a referência é erodida em 30 m (um pixel Landsat) antes de comparar cobertura, para não acusar diferença de borda.
- **Limiar de área**: divergência de cobertura abaixo de max(0,25 ha; 0,5% do imóvel) é ignorada.
- **Hidrografia**: a tolerância cresce com a escala da base do IBGE pelo PEC planimétrico classe A (0,5 mm na escala): 30 m em 1:25.000 e 125 m em 1:250.000. Curso d'água omitido só vira pendência com base de 1:50.000 ou melhor; em 1:250.000 vira atenção. Trechos menores que max(100 m; 2 × tolerância) são ignorados. **(escolha técnica, não regra do SICAR)**: o SICAR não publica as tolerâncias que usa.
- **Itens**: perímetro, vegetação x consolidada declaradas, consolidada sobre desmatamento pós-2008, vegetação omitida, APP e hidrografia omitidas, APP a recompor, consolidada em APP de UC, RL no percentual, RL sobre área aberta ou fora do imóvel, uso restrito e servidão. Cada um tem a camada de divergência (`div_*`) no mapa e o quadro declarado x referência.
- **Histórico**: as versões anteriores do cadastro (`sicar:sicar_imoveis_historico_<uf>` no GeoServer do SICAR) mostram retificações; variação de área acima de 10% vira atenção.
- **Sobreposições calculadas pelo SICAR**: os hectares que o próprio SICAR registra (terra indígena, UC, quilombo, embargo, terras da União) entram como item à parte.

A análise aponta onde olhar; não substitui a análise do órgão estadual. O PRODES não registra regeneração, então "RL declarada sem vegetação" pode ser capoeira: o texto do item pede a conferência na imagem e lembra o art. 67.

## 12. Testes

`tests/` confere as contas com geometrias de resultado conhecido (quadrado de 100 ha, rio central, nascente, lago): faixas do art. 4º, faixas do art. 61-A por módulo fiscal, teto do 61-B, percentuais da RL, art. 15 e art. 67, base de cálculo com servidão, leitura de cada formato de entrada, as rotas da API e a validação (`tests/test_validacao.py`: cada inciso do art. 43, cada divergência da análise, tolerância da hidrografia por escala, recorte por perímetro diferente, fontes fora do ar). Os casos reais usados no desenvolvimento estão em `dados/processos/teste_*` (Sapucaia/RJ, Rio Verde/GO, Primavera do Leste/MT, Paragominas/PA).
