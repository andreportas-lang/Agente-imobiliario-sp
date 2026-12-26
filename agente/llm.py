"""Chamadas de LLM (OpenAI ou Claude) com contagem de tokens."""
import json
import re
import time

from agente.infra import secret


def call_raw(api, **kw):
    """Chama api.with_raw_response.create para obter também os headers (limites de uso restantes)."""
    raw = api.with_raw_response.create(**kw)
    return raw.parse(), dict(raw.headers)


def rl_parse(provider, hdr):
    h = {k.lower(): v for k, v in (hdr or {}).items()}
    if provider == "OpenAI":
        keys = {"requisições restantes": "x-ratelimit-remaining-requests", "limite de requisições": "x-ratelimit-limit-requests",
                "tokens restantes": "x-ratelimit-remaining-tokens", "limite de tokens": "x-ratelimit-limit-tokens",
                "renova em": "x-ratelimit-reset-tokens"}
    else:
        keys = {"requisições restantes": "anthropic-ratelimit-requests-remaining",
                "limite de requisições": "anthropic-ratelimit-requests-limit",
                "tokens restantes": "anthropic-ratelimit-tokens-remaining",
                "limite de tokens": "anthropic-ratelimit-tokens-limit", "renova em": "anthropic-ratelimit-tokens-reset"}
    return {k: h[v] for k, v in keys.items() if h.get(v) is not None}


def llm(state, node, system, user, max_tokens=600, as_json=False, images=None):
    """images: URLs de fotos enviadas junto com o texto (precisa de modelo com visão)."""
    provider, model = state["provider"], state["model"]
    images = images or []
    t0 = time.perf_counter()
    if provider == "OpenAI":
        key = secret("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY não encontrada nos secrets.")
        from openai import OpenAI

        kw = {"response_format": {"type": "json_object"}} if as_json else {}
        r, hdr = call_raw(OpenAI(api_key=key).chat.completions,
            model=model,
            max_completion_tokens=max_tokens,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": [{"type": "text", "text": user}] +
                       [{"type": "image_url", "image_url": {"url": u}} for u in images] if images else user}],
            **kw,
        )
        text = r.choices[0].message.content or ""
        stop = r.choices[0].finish_reason
        tin, tout = r.usage.prompt_tokens, r.usage.completion_tokens
    else:
        key = secret("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY não encontrada nos secrets.")
        import anthropic

        kw = {}
        if model == "claude-haiku-5-5":
            # O Haiku 5.5 pensa antes de responder e isso conta em max_tokens: esforço baixo e folga no limite.
            max_tokens = max(max_tokens, 4000)
            kw["extra_body"] = {"output_config": {"effort": "low"}}
        r, hdr = call_raw(anthropic.Anthropic(api_key=key).messages,
            model=model,
            max_tokens=max_tokens,
            system=system,
            **kw,
            messages=[{"role": "user", "content": [{"type": "image", "source": {"type": "url", "url": u}} for u in images] +
                       [{"type": "text", "text": user}] if images else user}],
        )
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        stop = f"{r.stop_reason} | blocos={[getattr(b, 'type', '?') for b in r.content]}"
        tin, tout = r.usage.input_tokens, r.usage.output_tokens
    state["ratelimit"] = rl_parse(provider, hdr)
    state["llm_log"].append(
        {"nó": node, "modelo": f"{provider}:{model}", "tokens_in": tin, "tokens_out": tout,
         "max_tokens": max_tokens, "parada": stop, "ms": round((time.perf_counter() - t0) * 1000),
         "enviado_system": system, "enviado_user": user, "resposta": text[:1500]}
    )
    if not text.strip():
        raise RuntimeError(
            f"Resposta vazia do LLM (parada={stop}; tokens_out={tout}/{max_tokens}). "
            "Provável: o modelo gastou o limite de tokens 'pensando'. Aumente max_tokens ou troque o modelo."
        )
    return text


def llm_web(state, node, system, user, domains, max_tokens=4000):
    """Chamada com busca web NATIVA do provedor (usada só como fallback do DuckDuckGo)."""
    provider, model = state["provider"], state["model"]
    t0 = time.perf_counter()
    if provider == "OpenAI":
        key = secret("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY não encontrada nos secrets.")
        from openai import OpenAI

        client = OpenAI(api_key=key)
        kw = dict(model=model, instructions=system, input=user, max_output_tokens=max_tokens)
        try:
            r, hdr = call_raw(client.responses, tools=[{"type": "web_search"}], **kw)
        except Exception:  # modelos antigos só aceitam a versão preview da ferramenta
            r, hdr = call_raw(client.responses, tools=[{"type": "web_search_preview"}], **kw)
        text = r.output_text or ""
        nsearch = sum(1 for o in r.output if getattr(o, "type", "") == "web_search_call")
        stop = str(r.status)
        tin, tout = r.usage.input_tokens, r.usage.output_tokens
    else:
        key = secret("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY não encontrada nos secrets.")
        import anthropic

        r, hdr = call_raw(anthropic.Anthropic(api_key=key).messages,
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 3,
                    **({"allowed_domains": domains} if domains else {})}],
        )
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        nsearch = getattr(getattr(r.usage, "server_tool_use", None), "web_search_requests", 0) or 0
        stop = f"{r.stop_reason} | blocos={[getattr(b, 'type', '?') for b in r.content]}"
        tin, tout = r.usage.input_tokens, r.usage.output_tokens
    state["ratelimit"] = rl_parse(provider, hdr)
    state["llm_log"].append(
        {"nó": node, "modelo": f"{provider}:{model}", "tokens_in": tin, "tokens_out": tout,
         "max_tokens": max_tokens, "web_searches": nsearch, "parada": stop,
         "ms": round((time.perf_counter() - t0) * 1000), "enviado_system": system, "enviado_user": user,
         "resposta": text[:1500]}
    )
    if not text.strip():
        raise RuntimeError(f"Busca nativa retornou vazio (parada={stop}; tokens_out={tout}/{max_tokens}).")
    return text


def falha_ia(e, provider):
    """Frase para o usuário sobre a falha da IA (sem dados da chave)."""
    code, msg = getattr(e, "status_code", None), str(e).lower()
    if "não encontrada nos secrets" in msg:
        motivo = f"a chave da {provider} não está configurada"
    elif code == 401:
        motivo = f"a chave da {provider} foi recusada"
    elif code == 429 or "credit" in msg or "quota" in msg:
        motivo = f"o limite de uso ou o crédito da {provider} acabou"
    elif code in (403, 404):
        motivo = f"o modelo escolhido não está disponível na sua conta da {provider}"
    else:
        motivo = f"a chamada à {provider} falhou"
    return f"**A IA não respondeu:** {motivo}. Confira em **Ajustes** (provedor, modelo e teste das chaves)."


def num(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def parse_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"LLM não retornou JSON: {text[:200]}")
    return json.loads(m.group(0))
