"""Mini-motor de grafo (nós, arestas fixas e condicionais, trace p/ debug)."""
import time

from agente.infra import hint
from agente.seguranca import redigir


class Graph:
    def __init__(self, entry):
        self.nodes, self.edges, self.entry = {}, {}, entry

    def node(self, name, fn):
        self.nodes[name] = fn
        return self

    def edge(self, a, b):  # b: nome do nó, "END" ou função(state)->nome
        self.edges[a] = b
        return self

    def run(self, state, on_step=None, max_steps=20):
        cur = self.entry
        for _ in range(max_steps):
            if cur == "END":
                break
            if on_step:
                on_step(cur)
            t0 = time.perf_counter()
            note = ""
            try:
                note = self.nodes[cur](state) or ""
                nxt = self.edges.get(cur, "END")
                nxt = nxt(state) if callable(nxt) else nxt
            except Exception as e:  # erro em um nó -> vai para "fail"
                state["errors"].append(f"[{cur}] {type(e).__name__}: {redigir(e)}{hint(e)}")
                note, nxt = f"ERRO: {redigir(e)}", "fail"
                if cur == "fail":
                    nxt = "END"
            state["trace"].append(
                {"nó": cur, "ms": round((time.perf_counter() - t0) * 1000), "info": str(note)[:200], "próximo": nxt}
            )
            cur = nxt
        return state
