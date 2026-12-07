"""Acesso às funções dos coletores para os testes e para o script de captura.

Os coletores moram em agente/busca/coleta.py. `app` aponta para esse módulo (é nele que os testes trocam
`http_get`); os nomes de configuração usados pelos testes são expostos nele também.
"""
import logging
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "portais"
sys.path.insert(0, str(RAIZ))
logging.getLogger("streamlit").setLevel(logging.ERROR)

from agente import config  # noqa: E402
from agente.busca import coleta as app  # noqa: E402

for _nome in ("PAGE_COLLECTORS_DEFAULT", "SITES"):
    if not hasattr(app, _nome):
        setattr(app, _nome, getattr(config, _nome))

# Consultas de referência: as mesmas da captura e dos testes ao vivo.
CASOS = {
    "alugar": {"cidade": "São Paulo", "bairro": "Pinheiros", "tipo": "apartamento", "valor_max": 6000,
               "area_m2": 60, "finalidade": "alugar"},
    "comprar": {"cidade": "São Paulo", "bairro": "Pinheiros", "tipo": "apartamento", "valor_max": 1500000,
                "area_m2": 70, "finalidade": "comprar"},
}
PAGINAS = ("QuintoAndar", "Loft", "Chaves na Mão")
GLUE = ("Viva Real", "ZAP Imóveis")
FAIXA_PRECO = {"alugar": (400, 150_000), "comprar": (50_000, 50_000_000)}


def slug(site):
    return app.norm(site).replace(" ", "_")
