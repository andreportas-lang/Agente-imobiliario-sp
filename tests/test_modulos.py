"""Garante que os módulos importam sem a interface e que o grafo monta."""
import importlib

import pytest


@pytest.mark.parametrize("mod", ["agente.config", "agente.infra", "agente.motor", "agente.llm", "agente.pagamento",
                                 "agente.persistencia", "agente.eficiencia", "agente.busca.filtros", "agente.busca.web",
                                 "agente.busca.coleta", "agente.busca.grafo", "agente.ui.cards",
                                 "agente.ui.formatacao", "agente.ui.estilo"])
def test_importa(mod):
    importlib.import_module(mod)


def test_grafo_monta():
    from agente.busca.grafo import build_graph

    assert build_graph() is not None
