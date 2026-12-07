"""Acesso às funções dos coletores para os testes e para o script de captura.

Hoje elas moram em app.py; se forem para um pacote (agente/busca/coleta.py), basta ajustar aqui.
"""
import logging
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "portais"
sys.path.insert(0, str(RAIZ))
logging.getLogger("streamlit").setLevel(logging.ERROR)

try:  # layout futuro (pacote)
    from agente.busca import coleta as app  # noqa: F401
except ImportError:  # layout atual: tudo em app.py (importa em "bare mode" do Streamlit)
    import app  # noqa: F401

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
