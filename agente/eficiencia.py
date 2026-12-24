"""Custo e tempo de cada consulta (Ajustes > Custos)."""
import time

from agente.config import APIFY_PRICE_1K, SEARCH_FEE


PHASES = {"extract": "IA · entender pedido", "collect": "Coletores diretos", "queries": "Busca web", "search": "Busca web",
          "native": "Busca nativa (IA)", "rank": "Ranking", "enrich": "Leitura dos anúncios",
          "select": "IA · escolher as 3", "answer": "IA · responder", "ask": "Resposta", "compose": "Resposta",
          "fail": "Resposta"}


def compute_eff(state, pin, pout):
    log = state["llm_log"]
    tin, tout = sum(x["tokens_in"] for x in log), sum(x["tokens_out"] for x in log)
    searches = sum(x.get("web_searches", 0) for x in log)
    # OpenAI cobra um bloco fixo de ~8.000 tokens de entrada por busca nos modelos "mini" (estimativa)
    extra_in = 8000 * searches if state["provider"] == "OpenAI" and "mini" in state["model"].lower() else 0
    cost_tok = (tin + extra_in) * pin / 1e6 + tout * pout / 1e6
    cost_search = searches * SEARCH_FEE + state.get("apify_items", 0) * APIFY_PRICE_1K / 1000
    phases = {}
    for t in state["trace"]:
        k = PHASES.get(t["nó"], t["nó"])
        phases[k] = phases.get(k, 0) + t["ms"]
    busca = sum(phases.get(k, 0) for k in ("Coletores diretos", "Busca web", "Busca nativa (IA)", "Leitura dos anúncios"))
    return {"ts": time.time(), "provider": state["provider"], "model": state["model"],
            "cost_usd": cost_tok + cost_search, "cost_tokens": cost_tok, "cost_search": cost_search,
            "tin": tin, "tout": tout, "searches": searches, "llm_calls": len([x for x in log if x["nó"] != "native"]),
            "wall_ms": state.get("wall_ms") or sum(phases.values()), "busca_ms": busca, "phases": phases,
            "opcoes": len(state["top3"]), "ddg_queries": len(state["search_log"]),
            "cache_hits": sum(1 for x in state["search_log"] if x.get("cache"))}
