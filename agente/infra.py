"""Cache em memória, leitura de secrets e dicas de erro de API."""
import os
import streamlit as st
import time

from agente.config import CACHE_TTL


@st.cache_resource
def _cache_store():
    return {}


CACHE = _cache_store()


def cached(key, fn, ttl=CACHE_TTL):
    hit = CACHE.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1], True
    val = fn()
    CACHE[key] = (time.time(), val)
    return val, False


def secret_info(name):
    try:
        v, src = st.secrets.get(name), "st.secrets"
    except Exception:
        v, src = None, ""
    if not v:
        v, src = os.environ.get(name), "variável de ambiente"
    if isinstance(v, str):
        v = v.strip().strip("\"'").strip()  # remove espaços/aspas coladas por engano
    return (v, src) if v else (None, "")


def secret(name):
    return secret_info(name)[0]


def hint(e):
    """Dica amigável para erros comuns de API."""
    code = getattr(e, "status_code", None)
    msg = str(e)
    if code == 401 or "401" in msg or "AuthenticationError" in type(e).__name__:
        return (" → CHAVE RECUSADA (401): chave inválida, revogada ou de outro projeto/organização. "
                "Veja 'Diagnóstico das chaves' na barra lateral.")
    if code == 429 or "RateLimit" in type(e).__name__:
        return " → limite de uso/crédito atingido (429)."
    return ""
