"""Grava as respostas REAIS dos portais para os testes de regressão.

Roda os coletores de verdade (QuintoAndar, Loft, Chaves na Mão, ZAP, Viva Real) para as consultas de
tests/coletores.py::CASOS e salva cada resposta HTTP em tests/fixtures/portais/, junto com um resumo
do que cada coletor extraiu. Rode de uma máquina com acesso aos sites:

    python tests/capturar_paginas.py            # todos
    python tests/capturar_paginas.py Loft       # só um portal
"""
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coletores import CASOS, FIXTURES, GLUE, PAGINAS, app, slug  # noqa: E402

import curl_cffi.requests as creq  # noqa: E402


TELEFONE_RE = re.compile(
    r'(\\?"(?:whatsappNumber|whatsapp|mobile|telephone|phone|phoneNumber|primary)\\?"\s*:\s*\\?")([^"\\]*)'
    r"|(wa\.me/|tel:|phone=)([+\d%() -]+)|()(\(\d{2}\)\s?9?\d{4}-?\d{4})")
LISTA_TEL_RE = re.compile(r'(\\?"(?:phones|whatsapp|\w*phone)\\?"\s*:\s*(?:\[|\{\\?"number\\?":\\?"))([^\]}]*)')
CHAVE_RE = re.compile(r"AIza[\w-]{35}")
TOKEN_RE = re.compile(r'((?:api_?key|token)\\?"?\s*:\s*\\?")([\w-]{20,})', re.I)


def anonimiza(texto):
    """Tira das páginas gravadas os telefones de corretores e as chaves dos sites (o repositório é público).
    Mantém o tamanho dos valores para não mudar a estrutura da página."""
    zera = lambda t: re.sub(r"\d", "0", t)
    texto = TELEFONE_RE.sub(lambda m: "".join(zera(g) if i % 2 else g for i, g in enumerate(m.groups()) if g), texto)
    texto = LISTA_TEL_RE.sub(lambda m: m.group(1) + zera(m.group(2)), texto)
    texto = CHAVE_RE.sub("CHAVE_REMOVIDA", texto)
    return TOKEN_RE.sub(lambda m: m.group(1) + "REMOVIDO", texto)


class Gravador:
    """Envolve http_get (páginas) e curl_cffi.get (API glue) e guarda cada resposta."""

    def __init__(self, prefixo):
        self.prefixo, self.chamadas = prefixo, []
        self._http_get, self._cget = app.http_get, creq.get

    def _guarda(self, url, params, r):
        ct = (r.headers.get("content-type") or "").lower()
        ext = "json" if "json" in ct else "html"
        arq = f"{self.prefixo}_{len(self.chamadas)}.{ext}"
        (FIXTURES / arq).write_text(anonimiza(r.text), encoding="utf-8")
        self.chamadas.append({"url": url, "params": params, "status": r.status_code, "final_url": str(r.url),
                              "content_type": ct, "arquivo": arq, "bytes": len(r.content)})
        return r

    def http_get(self, url):
        creq.get = self._cget  # http_get chama curl_cffi por dentro: não gravar a mesma resposta duas vezes
        try:
            r = self._http_get(url)
        finally:
            creq.get = self.cget
        return self._guarda(url, None, r)

    def cget(self, url, params=None, **kw):
        return self._guarda(url, params, self._cget(url, params=params, **kw))

    def __enter__(self):
        app.http_get, creq.get = self.http_get, self.cget
        return self

    def __exit__(self, *exc):
        app.http_get, creq.get = self._http_get, self._cget


def captura(site, fin):
    p = dict(CASOS[fin])
    ctx = app.coll_ctx(p)
    prefixo = f"{slug(site)}_{fin}"
    for velho in FIXTURES.glob(f"{prefixo}_*"):
        velho.unlink()
    t0, erro, itens, onde = time.time(), "", [], ""
    with Gravador(prefixo) as g:
        try:
            if site in GLUE:
                itens, onde = app.collect_glue(site, ctx, fin)
            else:
                itens, onde = app.collect_page(site, app.PAGE_COLLECTORS_DEFAULT[site], ctx, fin)
        except Exception as e:  # noqa: BLE001 - queremos registrar qualquer falha
            erro = f"{type(e).__name__}: {e}"[:300]
    resumo = {"site": site, "finalidade": fin, "consulta": CASOS[fin],
              "capturado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "segundos": round(time.time() - t0, 1), "erro": erro, "onde": onde, "anuncios": len(itens),
              "com_preco": sum(1 for i in itens if i.get("preco")), "com_area": sum(1 for i in itens if i.get("area")),
              "exemplos": itens[:3], "chamadas": g.chamadas}
    (FIXTURES / f"{prefixo}.json").write_text(anonimiza(json.dumps(resumo, ensure_ascii=False, indent=1)), encoding="utf-8")
    return resumo


def main(filtro):
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for site in PAGINAS + GLUE:
        if filtro and site not in filtro:
            continue
        for fin in CASOS:
            r = captura(site, fin)
            st = ", ".join(str(c["status"]) for c in r["chamadas"]) or "-"
            print(f"{site:14} {fin:8} HTTP[{st}] anúncios={r['anuncios']} preço={r['com_preco']} "
                  f"área={r['com_area']} {r['erro']}")


if __name__ == "__main__":
    main(set(sys.argv[1:]))
