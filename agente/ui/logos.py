"""Ícone pequeno do portal ao lado do nome. Tudo local: nada é carregado de terceiros ao abrir a página."""
import base64
import html
from functools import lru_cache
from pathlib import Path

from agente.busca.filtros import norm

PASTA = Path(__file__).resolve().parents[2] / "assets" / "portais"
# sem arquivo do portal: inicial sobre a cor da marca
CORES = {"quintoandar": "#3B5BDB", "viva-real": "#1F7A4D", "zap-imoveis": "#6D28D9", "olx": "#6E0AD6",
         "imovelweb": "#C2410C"}


@lru_cache(maxsize=64)
def logo_html(fonte):
    nome = norm(fonte)
    arquivo = PASTA / f"{nome}.png"
    if nome and arquivo.is_file():
        dados = base64.b64encode(arquivo.read_bytes()).decode()
        return f'<img class="logo" src="data:image/png;base64,{dados}" alt="">'
    inicial = (nome[:1] or "?").upper()
    return f'<span class="logo" style="background:{CORES.get(nome, "#55625F")}" aria-hidden="true">{html.escape(inicial)}</span>'


def fonte_html(fonte):
    return f'<span class="fonte">{logo_html(str(fonte or ""))}{html.escape(str(fonte or "—"), quote=True)}</span>'
