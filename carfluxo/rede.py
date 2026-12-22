"""Acesso HTTP às fontes públicas, com cache em disco.

Cada resposta fica em dados/cache/<familia>/<sha1>.bin com um .json ao lado
(URL, parâmetros, data). O cache torna a segunda execução rápida e permite
reproduzir um processamento: o pacote final registra a data de cada consulta.
"""
from __future__ import annotations

import hashlib
import json
import ssl
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from .config import CACHE, TIMEOUT, USER_AGENT, VALIDADE_CACHE


class FonteIndisponivel(RuntimeError):
    """A fonte não respondeu ou respondeu algo inutilizável."""


@dataclass
class Resposta:
    conteudo: bytes
    url: str
    consultado_em: str
    do_cache: bool

    def json(self):
        return json.loads(self.conteudo.decode("utf-8"))


_cliente: httpx.Client | None = None
_lock = threading.Lock()


def cliente() -> httpx.Client:
    with _lock:
        return _criar()


def _criar() -> httpx.Client:
    global _cliente
    if _cliente is None:
        # O GeoServer do SICAR só negocia cifras que o OpenSSL 3 recusa no nível
        # de segurança padrão. O nível 1 aceita essas cifras e continua validando
        # o certificado.
        ctx = ssl.create_default_context()
        ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
        _cliente = httpx.Client(
            verify=ctx,
            headers={"User-Agent": USER_AGENT},
            timeout=httpx.Timeout(TIMEOUT, connect=20),
            follow_redirects=True,
        )
    return _cliente


def _chave(url: str, params: dict | None, data: dict | None) -> str:
    bruto = json.dumps([url, sorted((params or {}).items()), sorted((data or {}).items())], default=str)
    return hashlib.sha1(bruto.encode("utf-8")).hexdigest()


def buscar(
    url: str,
    params: dict | None = None,
    *,
    familia: str = "padrao",
    data: dict | None = None,
    tentativas: int = 3,
    usar_cache: bool = True,
) -> Resposta:
    """GET (ou POST de formulário, se `data`) com cache em disco e novas tentativas."""
    pasta = CACHE / familia
    pasta.mkdir(parents=True, exist_ok=True)
    chave = _chave(url, params, data)
    arq, meta = pasta / f"{chave}.bin", pasta / f"{chave}.json"
    validade = VALIDADE_CACHE.get(familia, VALIDADE_CACHE["padrao"]) * 86400
    if usar_cache and arq.exists() and meta.exists() and time.time() - arq.stat().st_mtime < validade:
        info = json.loads(meta.read_text(encoding="utf-8"))
        return Resposta(arq.read_bytes(), info["url"], info["consultado_em"], True)

    ultimo_erro: Exception | None = None
    for i in range(tentativas):
        try:
            if data is not None:
                r = cliente().post(url, params=params, data=data)
            else:
                r = cliente().get(url, params=params)
            if r.status_code >= 500 or r.status_code == 429:
                raise FonteIndisponivel(f"HTTP {r.status_code} em {url}")
            if r.status_code >= 400:
                raise FonteIndisponivel(f"HTTP {r.status_code} em {url}: {r.text[:200]}")
            agora = datetime.now(UTC).isoformat(timespec="seconds")
            arq.write_bytes(r.content)
            meta.write_text(
                json.dumps({"url": str(r.url), "params": params, "consultado_em": agora}, ensure_ascii=False),
                encoding="utf-8",
            )
            return Resposta(r.content, str(r.url), agora, False)
        except (httpx.HTTPError, FonteIndisponivel) as e:
            ultimo_erro = e
            if isinstance(e, FonteIndisponivel) and "HTTP 4" in str(e):
                break
            time.sleep(1.5 * (i + 1))
    raise FonteIndisponivel(str(ultimo_erro))


def buscar_json(url: str, params: dict | None = None, **kw):
    r = buscar(url, params, **kw)
    try:
        return r.json(), r
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        # GeoServer devolve XML de exceção com HTTP 200 quando o filtro é inválido.
        trecho = r.conteudo[:300].decode("utf-8", "replace")
        _apagar_cache(url, params, kw.get("familia", "padrao"), kw.get("data"))
        raise FonteIndisponivel(f"resposta não é JSON ({url}): {trecho}") from e


def _apagar_cache(url, params, familia, data) -> None:
    chave = _chave(url, params, data)
    for ext in (".bin", ".json"):
        p: Path = CACHE / familia / f"{chave}{ext}"
        p.unlink(missing_ok=True)
