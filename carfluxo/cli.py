"""Linha de comando do CAR Fluxo.

    python -m carfluxo gerar RJ-3305406-77E7693004F54E9498DEBFF9D43E11D9
    python -m carfluxo gerar perimetro.kml --area-2008 180 --saida C:/clientes/fazenda_x
    python -m carfluxo gerar perimetro.zip --epsg 31983
    python -m carfluxo gerar RJ-3305406-77E7693004F54E9498DEBFF9D43E11D9 --analisar
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import entrada, gerador, saida, validacao
from .entrada import EntradaInvalida


def _entrada(alvo: str, epsg: int | None):
    p = Path(alvo)
    if p.suffix and p.exists():
        return entrada.de_arquivo(p.name, p.read_bytes(), epsg)
    return entrada.de_texto(alvo)


def gerar(args: argparse.Namespace) -> int:
    t0 = time.perf_counter()
    try:
        ent = _entrada(args.alvo, args.epsg)
    except EntradaInvalida as e:
        print(f"Entrada inválida: {e}", file=sys.stderr)
        return 2
    par = {"permitir_art15": not args.sem_art15}
    if args.area_2008:
        par["area_2008_ha"] = args.area_2008
    if args.servidao:
        par["servidao_confirmada_ha"] = args.servidao
    if args.analisar and args.analisar != "auto":
        cod = entrada.normalizar_codigo(args.analisar)
        if not cod:
            print(f"Código do CAR inválido em --analisar: {args.analisar}. "
                  "Formato: UF-1234567-32 caracteres hexadecimais.", file=sys.stderr)
            return 2
        par["analise_cod"] = cod
    elif args.analisar and ent.cod_imovel:
        par["analise_cod"] = ent.cod_imovel

    def prog(msg: str, frac: float) -> None:
        if not args.quieto:
            print(f"  {frac:4.0%}  {msg}", flush=True)

    res = gerador.gerar(ent, par, prog, id_=args.id)
    if args.analisar == "auto" and not ent.cod_imovel:  # perímetro: o código só aparece depois da busca no SICAR
        cod = validacao.cod_sugerido(res.dados)
        if cod:
            res.parametros["analise_cod"] = cod
            res.dados["analise"] = validacao.executar(res, cod)
        else:
            print("Análise: nenhum CAR inscrito coincide com o perímetro; informe o código em --analisar COD.")
    pasta = saida.exportar(res, Path(args.saida) if args.saida else None)
    d = res.dados
    im, rl, ap = d["imovel"], d["reserva_legal"], d["app"]
    abertas = [p for p in d["pendencias"] if p["status"] != "feito"]
    bloq = sum(p["prioridade"] == "bloqueia" for p in abertas)
    print()
    print(f"{im['municipio']}/{im['uf']} · {im['area_ha']:.2f} ha · {im.get('modulos_fiscais') or 0:.2f} módulos fiscais")
    print(f"APP {ap['total_ha']:.2f} ha (a recompor {ap['recompor_61a_ha']:.2f} ha) · "
          f"RL proposta {rl['rl_proposta_ha']:.2f} ha de {rl['rl_minima_ha']:.2f} ha · déficit {rl['deficit_final_ha']:.2f} ha")
    print(f"Pendências: {len(abertas)} ({bloq} bloqueiam o envio) · ficha {d['cadastro']['resumo']['pct_preenchido']:.0f}% preenchida")
    pa = d["pre_analise"]["resumo"]
    print(f"Pré-análise (IN MMA 2/2014, art. 43): {pa['pendencia']} pendência(s), {pa['atencao']} atenção, "
          f"{pa['conforme']} conforme, {pa['nao_verificavel']} não verificável")
    an = d.get("analise")
    if an and an.get("erro"):
        print(f"Análise de {an['cod_imovel']}: {an['erro']}")
    elif an:
        r = an["resumo"]
        print(f"Análise de {an['cod_imovel']} ({an['situacao'].get('situacao_analise') or 'situação ?'}): "
              f"{r['pendencia']} pendência(s), {r['atencao']} atenção, {r['conforme']} conforme")
    for a in d["avisos"]:
        print(f"Aviso: {a}")
    print(f"Pacote em {pasta} ({time.perf_counter() - t0:.1f} s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="carfluxo", description="Pré-cadastro do CAR a partir do perímetro ou do código.")
    sub = ap.add_subparsers(dest="comando", required=True)
    g = sub.add_parser("gerar", help="gera o pré-cadastro e o pacote de arquivos")
    g.add_argument("alvo", help="código do CAR, arquivo (.kml, .kmz, .zip, .geojson, .gpkg) ou WKT/GeoJSON entre aspas")
    g.add_argument("--epsg", type=int, help="EPSG do shapefile sem .prj (ex.: 31983)")
    g.add_argument("--area-2008", type=float, help="área do imóvel em 22/07/2008, em ha")
    g.add_argument("--servidao", type=float, help="servidão administrativa confirmada, em ha")
    g.add_argument("--sem-art15", action="store_true", help="não computar APP na Reserva Legal")
    g.add_argument("--analisar", nargs="?", const="auto", metavar="COD",
                   help="cruza com o que está declarado no SICAR; sem COD, usa o código da entrada ou o CAR "
                        "inscrito com o mesmo perímetro")
    g.add_argument("--saida", help="pasta de saída (padrão: dados/processos/<id>)")
    g.add_argument("--id", help="identificador do processo (padrão: aleatório)")
    g.add_argument("-q", "--quieto", action="store_true", help="não mostrar o progresso")
    g.set_defaults(func=gerar)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
