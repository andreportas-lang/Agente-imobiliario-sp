"""Nome e logo do app: cabeçalho, tela inicial, tela de acesso e aba do navegador."""
import base64
from pathlib import Path

PASTA = Path(__file__).resolve().parents[2] / "assets"
NOME = "Agente Imobiliário"
ICONE = str(PASTA / "icone.svg")
ICONE_ABA = str(PASTA / "icone.png")  # PNG: nem todo Safari aceita SVG no ícone da aba
MARCA = str(PASTA / "marca.svg")      # ícone + nome, com o texto em curvas (não depende da fonte carregar)


def titulo_aba(pagina):
    return f"{pagina} · {NOME}"


def logo_html(arquivo, classe, alt=NOME):
    dados = base64.b64encode(Path(arquivo).read_bytes()).decode()
    return f'<img class="{classe}" src="data:image/svg+xml;base64,{dados}" alt="{alt}">'
