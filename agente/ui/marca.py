"""Nome e logo do app: cabeçalho, tela inicial, tela de acesso e aba do navegador."""
import base64
from pathlib import Path

PASTA = Path(__file__).resolve().parents[2] / "assets"
NOME = "Agente Imobiliário"
ICONE = str(PASTA / "icone.svg")
# Ícone da aba embutido na própria página: um caminho de arquivo vira um endereço temporário do servidor, que a página
# externa do Streamlit Community Cloud pode não conseguir abrir. PNG porque nem todo Safari aceita SVG na aba.
ICONE_ABA = "data:image/png;base64," + base64.b64encode((PASTA / "icone.png").read_bytes()).decode()
MARCA = str(PASTA / "marca.svg")      # ícone + nome, com o texto em curvas (não depende da fonte carregar)


def titulo_aba(pagina):
    return f"{pagina} · {NOME}"


def logo_html(arquivo, classe, alt=NOME):
    dados = base64.b64encode(Path(arquivo).read_bytes()).decode()
    return f'<img class="{classe}" src="data:image/svg+xml;base64,{dados}" alt="{alt}">'
