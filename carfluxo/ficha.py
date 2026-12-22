"""Ficha do pré-cadastro em HTML autocontido (imprime ou salva em PDF pelo navegador)."""
from __future__ import annotations

import base64
import html
import math
from functools import cache
from pathlib import Path

from shapely.geometry import LineString, Point
from shapely.geometry.base import BaseGeometry

from . import geo
from .fontes.imagens import descrever, para_mercator
from .pendencias import ORDEM_ETAPAS

ORDEM_MAPA = [
    ("area_imovel", 1.0), ("consolidada", 0.55), ("antropizada_pos_2008", 0.75), ("remanescente", 0.6),
    ("uso_restrito_25_45", 0.0), ("app_total", 0.0), ("rl_proposta", 0.0), ("rl_recompor", 0.0),
    ("sobrep_car", 0.0), ("agua", 0.8), ("curso_10_50m", 0.8), ("curso_50_200m", 0.8), ("lago_natural", 0.8),
    ("reservatorio", 0.8), ("curso_ate_10m", 0.0), ("nascente", 1.0), ("sede", 1.0),
]
LEGENDA = {
    "remanescente": "Remanescente de vegetação nativa", "consolidada": "Área consolidada",
    "antropizada_pos_2008": "Antropizada após 2008", "app_total": "APP calculada",
    "uso_restrito_25_45": "Uso restrito 25°–45°", "rl_proposta": "Reserva Legal proposta",
    "rl_recompor": "RL a recompor (sugestão)", "sobrep_car": "Sobreposição com outro CAR",
    "curso_ate_10m": "Curso d'água", "nascente": "Nascente", "sede": "Sede / ponto de referência",
    "agua": "Corpo d'água",
}
ESTADOS = {"automatico": ("Automático", "est-auto"), "informado": ("Informado", "est-info"),
           "conferir": ("Conferir", "est-conf"), "preencher": ("Preencher", "est-pree")}
PRIOR = {"bloqueia": ("Bloqueia o envio", "p-bloq"), "importante": ("Importante", "p-imp"),
         "conferir": ("Conferir", "p-conf")}


def e(v) -> str:
    return html.escape("" if v is None else str(v))


@cache
def _logo_data_uri() -> str | None:
    """Logo oficial da Ambiental Pro (versão preta, para fundo claro), embutida para a ficha ser um arquivo só."""
    arq = Path(__file__).parent / "recursos" / "ambientalpro_preta.png"
    if not arq.exists():
        return None
    return "data:image/png;base64," + base64.b64encode(arq.read_bytes()).decode("ascii")


def num(v, casas=2) -> str:
    if v is None:
        return "—"
    s = f"{v:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _svg(res, largura=720, altura=520) -> str:
    imovel = res.entrada.geom
    proj = geo.Projetor.para(imovel)
    im = proj.m(imovel)
    x0, y0, x1, y1 = im.buffer(max(im.length * 0.01, 30)).bounds
    esc = min(largura / (x1 - x0), altura / (y1 - y0))
    ox = (largura - (x1 - x0) * esc) / 2
    oy = (altura - (y1 - y0) * esc) / 2

    def pt(x, y):
        return f"{ox + (x - x0) * esc:.1f},{oy + (y1 - y) * esc:.1f}"

    def caminho(g: BaseGeometry) -> str:
        partes = []
        for p in geo.poligonos(g):
            for anel in [p.exterior, *p.interiors]:
                cs = list(anel.coords)
                partes.append("M" + " L".join(pt(x, y) for x, y in cs) + " Z")
        return " ".join(partes)

    out = [f'<svg viewBox="0 0 {largura} {altura}" xmlns="http://www.w3.org/2000/svg" class="mapa">',
           ('<defs><pattern id="hach" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
           '<line x1="0" y1="0" x2="0" y2="7" stroke="#e03131" stroke-width="2"/></pattern>'
           '<pattern id="hachr" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">'
           '<line x1="0" y1="0" x2="0" y2="6" stroke="#c2255c" stroke-width="1.2"/></pattern></defs>'),
           f'<rect width="{largura}" height="{altura}" fill="#ffffff"/>']
    C = res.camadas
    for id_, opac in ORDEM_MAPA:
        if id_ not in C or C[id_].vazia:
            continue
        cam = C[id_]
        for g, _ in cam.feicoes:
            gm = proj.m(g)
            if cam.tipo_geom == "Polygon":
                d = caminho(gm)
                if id_ == "area_imovel":
                    out.append(f'<path d="{d}" fill="#f8f9fa" stroke="none"/>')
                elif id_ == "app_total":
                    out.append(f'<path d="{d}" fill="url(#hach)" fill-opacity="0.55" stroke="#e03131" stroke-width="0.8"/>')
                elif id_ == "uso_restrito_25_45":
                    out.append(f'<path d="{d}" fill="url(#hachr)" fill-opacity="0.35" stroke="none"/>')
                elif id_ in ("rl_proposta", "rl_recompor"):
                    dash = ' stroke-dasharray="6 4"' if id_ == "rl_recompor" else ""
                    out.append(f'<path d="{d}" fill="{cam.cor}" fill-opacity="0.12" stroke="{cam.cor}" stroke-width="2.4"{dash}/>')
                elif id_ == "sobrep_car":
                    out.append(f'<path d="{d}" fill="#f03e3e" fill-opacity="0.18" stroke="#f03e3e" stroke-width="1" stroke-dasharray="3 3"/>')
                else:
                    out.append(f'<path d="{d}" fill="{cam.cor}" fill-opacity="{opac}" stroke="none"/>')
            elif cam.tipo_geom == "LineString":
                linhas = [gm] if isinstance(gm, LineString) else list(getattr(gm, "geoms", []))
                for ln in linhas:
                    if isinstance(ln, LineString):
                        out.append(f'<polyline points="{" ".join(pt(x, y) for x, y in ln.coords)}" fill="none" '
                                   f'stroke="#1c7ed6" stroke-width="1.6"/>')
            else:
                pts = [gm] if isinstance(gm, Point) else list(getattr(gm, "geoms", []))
                for p in pts:
                    cx, cy = pt(p.x, p.y).split(",")
                    if id_ == "sede":
                        out.append(f'<rect x="{float(cx)-5}" y="{float(cy)-5}" width="10" height="10" fill="#212529" stroke="#fff"/>')
                    else:
                        out.append(f'<circle cx="{cx}" cy="{cy}" r="4.5" fill="#4dabf7" stroke="#0b3d6b" stroke-width="1.2"/>')
    out.append(f'<path d="{caminho(im)}" fill="none" stroke="#212529" stroke-width="2"/>')
    # escala
    alvo = (x1 - x0) / 5
    pot = 10 ** math.floor(math.log10(alvo))
    passo = max(v * pot for v in (1, 2, 5) if v * pot <= alvo)
    px = passo * esc
    rot = f"{passo / 1000:g} km" if passo >= 1000 else f"{passo:g} m"
    out.append(f'<g transform="translate(16,{altura - 22})"><rect width="{px:.1f}" height="6" fill="#212529"/>'
               f'<text x="{px + 6:.1f}" y="7" font-size="12" fill="#212529">{rot}</text></g>')
    out.append(f'<g transform="translate({largura - 30},30)"><path d="M0,-18 L7,6 L0,1 L-7,6 Z" fill="#212529"/>'
               '<text x="-4" y="20" font-size="11">N</text></g>')
    out.append("</svg>")
    leg = []
    for id_, txt in LEGENDA.items():
        if id_ in C and not C[id_].vazia:
            cor = C[id_].cor if id_ not in ("app_total",) else "#e03131"
            leg.append(f'<span class="leg"><i style="background:{cor}"></i>{e(txt)}</span>')
    return "".join(out) + f'<div class="legenda">{"".join(leg)}</div>'


LEITURA_FALSA = ("Na falsa cor, vegetação densa fica verde, pasto seco e solo exposto ficam rosados e água fica escura. "
                 "Preto em encosta é sombra do relevo; branco é ponto sem imagem limpa.")


def _imagens(res) -> str:
    """2008 e hoje lado a lado, em cor natural e falsa cor, com o perímetro por cima."""
    im = res.dados.get("imagens")
    if not im:
        return ""
    noroeste, _, sudeste, _ = (para_mercator(Point(c)) for c in im["cantos"])
    larg, alt = sudeste.x - noroeste.x, noroeste.y - sudeste.y
    contorno = " ".join(
        "M" + " L".join(f"{(x - noroeste.x) / larg * 1000:.1f},{(noroeste.y - y) / larg * 1000:.1f}" for x, y in anel.coords) + " Z"
        for p in geo.poligonos(para_mercator(res.entrada.geom)) for anel in [p.exterior, *p.interiors])
    figs = []
    for realce, rotulo in (("natural", "cor natural"), ("falsa", "falsa cor")):
        for chave, quando in (("marco", "Marco de 22/07/2008"), ("atual", "Atual")):
            dado = res.imagens.get(im[chave]["arquivos"][realce]) if chave in im else None
            if not dado:
                figs.append(f"<figure><p class='obs'>{quando}: sem imagem aproveitável.</p></figure>")
                continue
            h = alt / larg * 1000
            figs.append(
                f"<figure><svg viewBox='0 0 1000 {h:.1f}' xmlns='http://www.w3.org/2000/svg' role='img' "
                f"aria-label='{quando}, {rotulo}'><image width='1000' height='{h:.1f}' preserveAspectRatio='none' "
                f"style='image-rendering:pixelated' href='data:image/png;base64,{base64.b64encode(dado).decode('ascii')}'/>"
                f"<path d='{contorno}' fill='none' stroke='#010404' stroke-width='9'/>"
                f"<path d='{contorno}' fill='none' stroke='#ffd43b' stroke-width='5'/></svg>"
                f"<figcaption><b>{quando}</b>, {rotulo}<br>{e(descrever(im[chave]))}</figcaption></figure>")
    return (f"<section><h2>Imagem de 2008 e atual</h2><div class='sats'>{''.join(figs)}</div>"
            f"<p class='obs'>Landsat (USGS/NASA), catálogo do INPE, pixel de 30 m. A imagem do marco só usa cenas até "
            f"22/07/2008. {LEITURA_FALSA} É evidência visual para o analista: as áreas deste documento vêm do PRODES.</p></section>")


SIT = {"pendencia": ("Pendência", "p-bloq"), "atencao": ("Atenção", "p-imp"), "conforme": ("Conforme", "p-conf"),
       "nao_verificavel": ("Não verificável", "p-nv")}


def _itens_validacao(itens: list[dict]) -> str:
    trs = "".join(
        f"<tr><td class='inc'>{e(i.get('inciso') or '')}</td><td><b>{e(i['titulo'])}</b><br>"
        f"<span class='obs'>{e(i['detalhe'])}</span>"
        + (f"<br><span class='base'>Base: {e(i['base_legal'])}</span>" if i.get("base_legal") else "")
        + f"</td><td><span class='pri {SIT[i['situacao']][1]}'>{SIT[i['situacao']][0]}</span></td></tr>"
        for i in itens)
    return (f"<table class='val'><thead><tr><th>Inciso</th><th>Verificação</th><th>Situação</th></tr></thead>"
            f"<tbody>{trs}</tbody></table>")


PLURAL = {"pendencia": "pendências", "atencao": "atenção", "conforme": "conformes", "nao_verificavel": "não verificáveis"}


def _resumo_sit(r: dict) -> str:
    return " · ".join(f"{r.get(k, 0)} {SIT[k][0].lower() if r.get(k, 0) == 1 else PLURAL[k]}" for k in SIT)


def _n_ret(n) -> str:
    n = int(n or 0)
    return f"{n} {'retificação' if n == 1 else 'retificações'}"


def _validacao(d: dict) -> str:
    pa = d.get("pre_analise")
    if not pa:
        return ""
    out = [(f"<section><h2>Validação com o SICAR</h2><h3>Pré-análise (IN MMA 2/2014, art. 43)</h3>"
           f"<p><b>{e(pa['conclusao'])}</b></p><p class='obs'>{_resumo_sit(pa['resumo'])}</p>"),
           _itens_validacao(pa["itens"])]
    an = d.get("analise")
    if an and an.get("erro"):
        out.append(f"<h3>Análise do CAR inscrito {e(an['cod_imovel'])}</h3><p>{e(an['erro'])}</p>")
    elif an:
        s = an["situacao"]
        quadro = "".join(
            f"<tr><td>{e(q['item'])}{('<br><span class=obs>' + e(q['nota']) + '</span>') if q.get('nota') else ''}</td>"
            f"<td class='n'>{num(q['declarado'], 0 if q['unidade'] == 'n' else 2)}</td>"
            f"<td class='n'>{num(q['referencia'], 0 if q['unidade'] == 'n' else 2)}</td>"
            f"<td class='n'>{'' if q['diferenca'] is None or q['diferenca'] <= 0 else '+'}"
            f"{num(q['diferenca'], 0 if q['unidade'] == 'n' else 2)}</td></tr>" for q in an["quadro"])
        out.append(
            f"<h3>Análise do CAR inscrito {e(an['cod_imovel'])}</h3>"
            f"<p>{e(s.get('tipo'))} · {e(s.get('status'))} · {e(s.get('situacao_analise') or 'situação da análise não informada')}"
            f" · inscrito em {e(s.get('inscrito_em') or '?')} · {e(_n_ret(s.get('retificacoes') or 0))}</p>"
            f"<p><b>{e(an['conclusao'])}</b></p><p class='obs'>{_resumo_sit(an['resumo'])}</p>"
            f"<table class='quadro'><thead><tr><th>Item (ha)</th><th>Declarado</th><th>Referência</th><th>Diferença</th></tr>"
            f"</thead><tbody>{quadro}</tbody></table>"
            "<p class='obs'>Declarado: consulta pública do CAR (consulta.car.gov.br). Referência: cálculo do CAR Fluxo com "
            "PRODES, IBGE e Copernicus. Diferenças pequenas vêm da escala das bases (30 m) e não são apontadas.</p>"
            + _itens_validacao(an["itens"]))
    out.append("</section>")
    return "".join(out)


def html_ficha(res) -> str:
    d = res.dados
    im, rl, ap, sob = d["imovel"], d["reserva_legal"], d["app"], d["sobreposicoes"]
    cad = d["cadastro"]
    titulo = f"Pré-cadastro CAR · {im.get('municipio') or ''}/{im.get('uf') or ''} · {num(im['area_ha'])} ha"
    blocos = []

    resumo_pend = {p: sum(1 for x in d["pendencias"] if x["prioridade"] == p and x["status"] != "feito")
                   for p in ("bloqueia", "importante", "conferir")}
    logo = _logo_data_uri()
    assinatura = f'<img src="{logo}" alt="Ambiental Pro" width="480" height="58">' if logo else ""
    bloq_forte = " class='forte'" if resumo_pend["bloqueia"] else ""
    blocos.append(f"""
<header>
  <div class="assin">{assinatura}<span>CAR Fluxo</span></div>
  <h1>{e(titulo)}</h1>
  <p class="sub">Gerado em {e(d['gerado_em'][:16].replace('T', ' '))} UTC · versão {e(d['versao'])} · regras {e(d['regras'])}
  · processamento {e(d['segundos'])} s{(' · retificação de ' + e(d['entrada']['cod_imovel'])) if d['entrada']['cod_imovel'] else ''}</p>
  <div class="kpis">
    <div><b>{cad['resumo']['pct_preenchido']:.0f}%</b><span>da ficha preenchida automaticamente</span></div>
    <div{bloq_forte}><b>{resumo_pend['bloqueia']}</b><span>pendências que bloqueiam o envio</span></div>
    <div><b>{resumo_pend['importante']}</b><span>pendências importantes</span></div>
    <div><b>{resumo_pend['conferir']}</b><span>itens para conferir</span></div>
  </div>
</header>""")

    biomas = ", ".join(f"{b['nome']} ({num(b['pct'], 1)}%)" for b in im["biomas"]) or "—"
    blocos.append(f"""
<section><h2>Imóvel</h2>
<div class="duas">
<div>{_svg(res)}</div>
<table class="kv">
<tr><th>Município</th><td>{e(im.get('municipio'))} ({e(im.get('cod_ibge'))}) / {e(im.get('uf'))}</td></tr>
<tr><th>Área</th><td>{num(im['area_ha'], 4)} ha · perímetro {num(im['perimetro_m'] / 1000, 2)} km</td></tr>
<tr><th>Módulo fiscal</th><td>{num(im.get('modulo_fiscal_ha'), 0)} ha · {num(im.get('modulos_fiscais'), 2)} MF ({e(im.get('faixa_tamanho'))})</td></tr>
<tr><th>Bioma</th><td>{e(biomas)}</td></tr>
<tr><th>Amazônia Legal</th><td>{'Sim' if im['amazonia_legal']['dentro'] else 'Não'}</td></tr>
<tr><th>Centroide</th><td>{im['centroide'][1]:.6f}, {im['centroide'][0]:.6f} (SIRGAS 2000)</td></tr>
<tr><th>Hidrografia</th><td>IBGE {e(im.get('escala_hidrografia'))}</td></tr>
<tr><th>Relevo</th><td>{num(d['relevo'].get('altitude_min_m'), 0)} a {num(d['relevo'].get('altitude_max_m'), 0)} m;
 declividade máx. {num(d['relevo'].get('declividade_max_graus'), 0)}°</td></tr>
</table></div></section>""")
    blocos.append(_imagens(res))

    linhas = "".join(
        f"<tr class='g-{e(q['grupo']).replace(' ', '')}'><td>{e(q['item'])}</td><td class='n'>{num(q['area_ha'], 4)}</td>"
        f"<td class='n'>{num(q['pct'], 2)}%</td></tr>" for q in d["quadro_areas"])
    notas_rl = "".join(f"<li>{e(n)}</li>" for n in rl.get("notas", []) + ap.get("notas", []))
    comp = "".join(f"<li>{e(c['situacao'])}: {num(c['area_ha'])} ha × {c['pct']}%</li>" for c in rl["composicao_percentual"])
    blocos.append(f"""
<section><h2>Quadro de áreas</h2>
<table class="quadro"><thead><tr><th>Item</th><th>ha</th><th>% do imóvel</th></tr></thead><tbody>{linhas}</tbody></table>
<h3>Reserva Legal</h3>
<p><b>{e(rl['situacao'][:1].upper() + rl['situacao'][1:])}.</b> Percentual mínimo {num(rl['percentual'], 1)}% sobre
{num(rl['base_calculo_ha'], 4)} ha.</p><ul>{comp}{notas_rl}</ul>
</section>""")

    sob_html = []
    for chave, rot in (("car", "Outros imóveis do CAR"), ("terras_indigenas", "Terras indígenas"),
                       ("unidades_conservacao", "Unidades de conservação"), ("embargos_ibama", "Embargos do Ibama"),
                       ("prodes_pos_2008", "Desmatamento PRODES após 2008")):
        itens = sob[chave]
        if not itens:
            sob_html.append(f"<li><b>{rot}:</b> nenhuma encontrada.</li>")
            continue
        det = "; ".join(
            f"{e(i.get('cod_imovel') or i.get('nome') or i.get('termo') or ('PRODES ' + str(i.get('ano_prodes'))))}"
            f" ({num(i.get('area_sobreposta_ha', i.get('area_no_imovel_ha')), 2)} ha)" for i in itens[:12])
        sob_html.append(f"<li><b>{rot} ({len(itens)}):</b> {det}</li>")
    blocos.append(f"<section><h2>Sobreposições e alertas</h2><ul>{''.join(sob_html)}</ul></section>")
    blocos.append(_validacao(d))

    abas = []
    for aba in ("Cadastrante", "Imóvel", "Domínio", "Documentação", "Geo", "Informações"):
        rows = [c for c in cad["campos"] if c["aba"] == aba]
        if not rows:
            continue
        trs = "".join(
            f"<tr><td>{e(c['campo'])}</td><td>{e(c['valor']) if c['valor'] not in (None, '') else '<span class=vazio>—</span>'}</td>"
            f"<td><span class='est {ESTADOS[c['estado']][1]}'>{ESTADOS[c['estado']][0]}</span></td>"
            f"<td class='obs'>{e(c.get('fonte') or '')}{(' · ' + e(c['obs'])) if c.get('obs') else ''}</td></tr>"
            for c in rows)
        abas.append(f"<h3>{aba}</h3><table class='ficha'><thead><tr><th>Campo</th><th>Valor</th><th>Estado</th>"
                    f"<th>Fonte / observação</th></tr></thead><tbody>{trs}</tbody></table>")
    blocos.append(f"<section><h2>Ficha por aba do Módulo de Cadastro</h2>{''.join(abas)}</section>")

    pend = []
    for etapa in ORDEM_ETAPAS:
        itens = [p for p in d["pendencias"] if p["etapa"] == etapa]
        if not itens:
            continue
        pend.append(f"<h3>{etapa}</h3>")
        for p in itens:
            passos = "".join(f"<li>{e(s)}</li>" for s in p["passos"])
            feito = " feito" if p["status"] == "feito" else ""
            pend.append(
                f"<div class='pend pb-{p['prioridade']}{feito}'><div class='ptop'><span class='pri {PRIOR[p['prioridade']][1]}'>"
                f"{PRIOR[p['prioridade']][0]}</span><b>{e(p['titulo'])}</b>{' ✓ feito' if feito else ''}</div>"
                f"<p>{e(p['motivo'])}</p><ol>{passos}</ol>"
                + (f"<p class='base'>Base: {e(p['base_legal'])}</p>" if p.get("base_legal") else "") + "</div>")
    blocos.append(f"<section><h2>Lista do analista</h2>{''.join(pend)}</section>")

    fontes = "".join(
        f"<tr><td>{e(f['titulo'])}</td><td>{e(f['orgao'])}</td><td>{e(f.get('escala') or '')}</td>"
        f"<td>{e((f.get('consultado_em') or '')[:16].replace('T', ' '))}</td><td>{e(f['status'])}</td></tr>"
        for f in d["fontes"])
    blocos.append(f"""<section><h2>Fontes consultadas</h2>
<table class="fontes"><thead><tr><th>Base</th><th>Órgão</th><th>Escala</th><th>Consulta (UTC)</th><th>Situação</th></tr></thead>
<tbody>{fontes}</tbody></table>
<p class="aviso">Proposta técnica gerada a partir de bases públicas. Não substitui vistoria, responsabilidade técnica
do analista nem a análise do órgão ambiental estadual. Fonte que não respondeu é tratada como "não avaliado",
nunca como ausência de achado.</p></section>""")

    return f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(titulo)}</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Montserrat:wght@400;500;600;700;800&display=swap">
<style>{CSS}</style></head><body><main>{''.join(blocos)}</main></body></html>"""


# Identidade Ambiental Pro na linha de documento: fundo branco, sem grid, assinatura + feixe em gradiente no
# cabeçalho, títulos em caixa alta, formas de dois cantos. Sem vermelho/amarelo: prioridade por contraste e rótulo.
# O mapa da ficha mantém as cores cartográficas das camadas (são dado, não interface).
CSS = """
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#010404;font:13.5px/1.55 "Montserrat",system-ui,-apple-system,"Segoe UI",Arial,sans-serif}
main{max-width:1060px;margin:0 auto;padding:30px 36px 60px}
header{position:relative;padding-bottom:18px;margin-bottom:8px;border-bottom:1px solid #E1E4E2}
header::after{content:"";position:absolute;left:0;bottom:-2px;width:160px;height:3px;border-radius:2px;
 background:linear-gradient(100deg,#6FB03A 0%,#58AE69 46%,#31A8A8 100%)}
.assin{display:flex;align-items:center;gap:14px;margin-bottom:16px}
.assin img{height:20px;width:auto;display:block}
.assin span{padding-left:14px;border-left:1px solid #C2C8C5;font-weight:800;font-size:12px;letter-spacing:.1em;text-transform:uppercase}
h1{font-size:22px;font-weight:800;margin:4px 0 4px;letter-spacing:-.01em;line-height:1.25}
h2{font-size:12.5px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;margin:32px 0 10px;padding-bottom:6px;
 border-bottom:1px solid #E1E4E2}
h3{font-size:13.5px;font-weight:700;margin:18px 0 6px}.sub{color:#4C5553;margin:0;font-size:12px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:16px}
.kpis div{border:1px solid #E1E4E2;border-radius:18px 4px 18px 4px;padding:11px 14px}
.kpis div:nth-child(even){border-radius:4px 18px 4px 18px}
.kpis b{font-size:22px;font-weight:700;display:block;font-variant-numeric:tabular-nums}
.kpis span{color:#4C5553;font-size:11.5px}
.kpis .forte{background:#010404;border-color:#010404;color:#E6E8E6}.kpis .forte span{color:#AEB6B4}
.duas{display:grid;grid-template-columns:1.25fr 1fr;gap:20px;align-items:start}
svg.mapa{width:100%;height:auto;border:1px solid #E1E4E2;border-radius:18px 4px 18px 4px}
.sats{display:grid;grid-template-columns:1fr 1fr;gap:14px 16px}
.sats figure{margin:0;page-break-inside:avoid}.sats svg{width:100%;height:auto;display:block;border:1px solid #E1E4E2}
.sats figcaption{font-size:11.5px;margin-top:5px;color:#4C5553}.sats figcaption b{color:#010404}
.legenda{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:8px;font-size:11.5px}
.leg i{display:inline-block;width:12px;height:12px;border-radius:4px 1px 4px 1px;margin-right:5px;vertical-align:-1px;
 box-shadow:inset 0 0 0 1px rgba(1,4,4,.25)}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #E1E4E2;vertical-align:top}
th{font-size:11px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#4C5553;background:#F4F5F4}
.kv th{width:34%;background:none;text-transform:none;letter-spacing:0;font-size:12.5px}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.quadro td:first-child{width:60%}.obs{color:#4C5553;font-size:11.5px}.vazio{color:#8A9391}
.est,.pri{font-size:10px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;padding:1px 7px;
 border-radius:6px 2px 6px 2px;white-space:nowrap;color:#010404}
.est-auto,.est-info{background:rgba(111,176,58,.18)}.est-conf{background:rgba(49,168,168,.18)}
.est-pree,.p-bloq{background:#010404;color:#E6E8E6}.p-imp{background:rgba(49,168,168,.18)}.p-conf{background:rgba(111,176,58,.18)}
.p-nv{background:none;box-shadow:inset 0 0 0 1px #C2C8C5;color:#4C5553}
.val td.inc{width:52px;font-weight:800;color:#4C5553}.val td:last-child{width:120px}.val tr{page-break-inside:avoid}
.pend{border:1px solid #E1E4E2;border-left:4px solid #C2C8C5;border-radius:3px 14px 3px 14px;padding:11px 14px;margin:8px 0;
 page-break-inside:avoid}
.pend.pb-bloqueia{border-left-color:#010404}.pend.pb-importante{border-left-color:#31A8A8}.pend.pb-conferir{border-left-color:#6FB03A}
.pend.feito{opacity:.55}.pend p{margin:4px 0}.pend ol{margin:6px 0 4px 20px;padding:0}.pend li{margin:2px 0}
.ptop{display:flex;gap:10px;align-items:baseline}
.base{color:#4C5553;font-size:11.5px}.aviso{color:#4C5553;font-size:11.5px;margin-top:16px}
.fontes td{font-size:12px}
@media print{main{padding:0}h2{page-break-after:avoid}.duas{grid-template-columns:1fr 1fr}
 *{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
@media (max-width:760px){.duas,.kpis{grid-template-columns:1fr}}
"""
