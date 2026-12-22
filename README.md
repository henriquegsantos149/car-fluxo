# CAR Fluxo

Recebe o perímetro de um imóvel rural (desenho, KML/KMZ, shapefile, GeoJSON, GeoPackage, WKT) ou o código de um CAR já inscrito e devolve o pré-cadastro no formato do Módulo de Cadastro do SICAR:

- as feições da aba Geo prontas para importar (um shapefile por feição, SIRGAS 2000, EPSG:4674);
- APP, recomposição do art. 61-A e Reserva Legal calculadas pela Lei 12.651/2012;
- a ficha das abas do módulo com o que dá para preencher a partir de bases públicas;
- a lista do analista: o que o sistema não consegue fazer, com o passo a passo e a base legal de cada item;
- a pré-análise: as verificações da análise dinamizada do SICAR (IN MMA 2/2014, art. 43, I a XI) rodadas sobre o pré-cadastro antes do envio;
- a análise (opcional) de um CAR já inscrito: o que o proprietário declarou na consulta pública do CAR, tema a tema, comparado com a referência, com as divergências no mapa.

O resultado é uma proposta técnica. A vistoria, a conferência na imagem e a responsabilidade pelo cadastro continuam com o analista.

## Como usar

Requer Python 3.12 e [uv](https://docs.astral.sh/uv/). Para criar o ambiente:

```powershell
uv venv --python 3.12
uv pip install -e ".[dev]"
```

Interface web, em http://127.0.0.1:8050:

```powershell
.venv\Scripts\python.exe -m uvicorn api.app:app --port 8050
```

A API não tem login: quem alcança a porta vê e altera todos os processos. Deixe em `127.0.0.1` (o padrão) e só abra para a rede atrás de um proxy com autenticação.

Linha de comando:

```powershell
.venv\Scripts\python.exe -m carfluxo gerar RJ-3305406-77E7693004F54E9498DEBFF9D43E11D9
```

```powershell
.venv\Scripts\python.exe -m carfluxo gerar C:\clientes\fazenda.kml --area-2008 180 --saida C:\clientes\fazenda_car
```

Pré-análise e análise do CAR inscrito com o mesmo código (ou, para um perímetro, do CAR inscrito que coincide com ele):

```powershell
.venv\Scripts\python.exe -m carfluxo gerar RJ-3305406-77E7693004F54E9498DEBFF9D43E11D9 --analisar
```

Opções do `gerar`: `--epsg` (shapefile sem .prj), `--area-2008` (área em 22/07/2008, define os módulos fiscais das regras de transição), `--servidao` (faixa de domínio confirmada, sai da base da RL), `--sem-art15` (não computar APP na RL), `--analisar [COD]` (cruza com o que está declarado no SICAR), `--saida`, `--id`, `-q`.

Na interface, a análise fica na aba Validação; pela API, `POST /v1/processos/{id}/analisar` com `{"cod_imovel": "..."}` (sem código, usa o da entrada ou o CAR coincidente).

Testes:

```powershell
.venv\Scripts\python.exe -m pytest
```

## O que sai

Cada geração grava uma pasta em `dados/processos/<id>/` e um pacote `car_fluxo_<id>.zip` com:

| Arquivo | Para quê |
|---|---|
| `sicar/NN_<feicao>.zip` | Um shapefile por feição do Módulo de Cadastro. Importe cada um na feição de mesmo nome, na ordem dos números. |
| `kml/NN_<feicao>.kml` | As mesmas feições em KML (o módulo web aceita KML ou SHP). |
| `conferencia/conf_*.zip` | APP calculada, recomposição, sobreposições, desmatamento PRODES. Só para revisão: o SICAR gera a APP sozinho a partir das feições de água. |
| `imagens/landsat_*.tif` | Landsat de 2008 (só cenas até 22/07/2008) e atual, em cor natural e falsa cor, 30 m. Abrem no QGIS. |
| `revisao.gpkg` | Todas as camadas num GeoPackage para o QGIS. |
| `ficha.html` | Ficha para imprimir ou salvar em PDF: mapa, quadro de áreas, ficha por aba, lista do analista e validação com o SICAR. |
| `resultado.json` | Números, fontes consultadas (com data), pendências, pré-análise e análise em formato de máquina. |

## O que é automático e o que fica com o analista

| Etapa do módulo | Automático | Fica com o analista |
|---|---|---|
| Cadastrante | nada | CPF, nome, nascimento, nome da mãe, procurador |
| Imóvel | UF, município (IBGE), código do CAR existente, módulo fiscal | nome, CEP, acesso, SNCR/CCIR, CIB/NIRF, contato; zona rural |
| Domínio e Documentação | nada | titulares, matrícula, cartório, área do documento, RL averbada |
| Geo | limite, sede provisória, remanescente e área consolidada (PRODES), cursos d'água, nascentes, lagos, reservatórios, veredas, mangues (IBGE), declividade e altitude (Copernicus), Reserva Legal proposta, servidão sugerida | conferir tudo na imagem, marcar a sede, completar a hidrografia, classificar perene/intermitente/efêmero, confirmar servidões, topo de morro, borda de chapada, pousio |
| Informações | sugestão de adesão ao PRA quando há passivo | respostas do proprietário, TAC/PRAD, RPPN/CRA |
| Alertas | sobreposição com CAR, terra indígena, unidade de conservação, embargo do Ibama, desmatamento após 2008 | decidir o que fazer com cada um |
| Validação | pré-análise do art. 43 (I a XI); análise do CAR inscrito: declarado x referência, histórico de retificações, sobreposições que o SICAR calculou | conferir cada divergência na imagem antes de retificar |

## Limites conhecidos

- **Imagem de 2008**: Landsat, pixel de 30 m. Mostra lavoura, pasto e mata, mas não resolve faixa estreita de APP nem imóvel muito pequeno. É evidência visual para o analista e não entra no cálculo de áreas.
- **Estados com sistema próprio** (BA, ES, MS, SP, TO): o pacote serve de base, mas o cadastro é feito no sistema estadual e os nomes das camadas mudam.
- **Aceite dos shapefiles no SICAR não testado**: os arquivos seguem o padrão documentado (SIRGAS 2000, uma feição por arquivo, geometria válida), mas não foram importados num módulo real.
- **PRODES** mapeia o desmatamento antigo da Amazônia em polígonos grandes que engolem matas ciliares estreitas, e não registra regeneração. A cobertura do solo precisa ser conferida na imagem (a pendência "Conferir a cobertura do solo" diz como).
- **Hidrografia do IBGE**: 1:25.000 onde existe, senão 1:250.000, que perde a maioria dos córregos. Nascentes são deduzidas das cabeceiras do traçado.
- **Topo de morro e borda de chapada** não são calculados (exigem análise de relevo que o modelo de 30 m não sustenta); ficam como pendência.
- **Tolerâncias da validação**: o SICAR não publica as que usa. As daqui (30 m de borda do PRODES, hidrografia pelo PEC da escala do IBGE, 5% entre área do documento e desenho, divergência mínima de max(0,25 ha; 0,5% do imóvel)) são escolhas técnicas, listadas em `resultado.json`.
- **Consulta pública do CAR**: testada com imóveis de RJ, GO, MT e PA. **(não confirmado)**: se traz imóveis dos estados com sistema próprio; quando o código não está lá, a análise devolve "código não encontrado".
- **Módulo fiscal**: vem do próprio CAR quando a entrada é o código; senão, da mediana da razão área/módulos dos imóveis do município no SICAR. Confira na tabela do INCRA.

Detalhes de cada cálculo, fonte e base legal em [docs/metodologia.md](docs/metodologia.md). A pesquisa sobre o módulo do SICAR está em [docs/pesquisa_sicar.md](docs/pesquisa_sicar.md).

## Estrutura

```
api/app.py              API (FastAPI) e servidor da interface
web/                    interface (MapLibre), identidade Ambiental Pro, tema claro/escuro (web/img: logos oficiais)
carfluxo/entrada.py     leitura e validação do perímetro
carfluxo/fontes/        SICAR, consulta pública do CAR, IBGE, PRODES, relevo, Funai/ICMBio/Ibama (com cache em dados/cache)
carfluxo/motor/         hidrografia, cobertura, APP, Reserva Legal, servidão, catálogo de camadas
carfluxo/regras/        parâmetros legais com a citação de cada um (codigo_florestal.yaml)
carfluxo/gerador.py     orquestra tudo e monta o resultado
carfluxo/pendencias.py  lista do analista
carfluxo/validacao.py   pré-análise (art. 43) e análise do CAR inscrito (declarado x referência)
carfluxo/cadastro.py    ficha por aba do módulo
carfluxo/saida.py       shapefiles, KML, GeoPackage, pacote
carfluxo/ficha.py       ficha em HTML
tests/                  testes com geometrias de resultado conhecido
```

## Licença

Código aberto sob a licença [Apache 2.0](LICENSE).
