"""Pacote do agente. VERSAO identifica os arquivos que estavam no disco quando o pacote foi importado."""
from pathlib import Path


def versao():
    """Impressão dos .py do pacote (caminho, data e tamanho); muda quando um deploy troca algum arquivo."""
    arquivos = []
    for p in sorted(Path(__file__).parent.rglob("*.py")):
        try:
            st = p.stat()
        except OSError:  # arquivo trocado no meio do deploy
            continue
        arquivos.append((str(p), st.st_mtime_ns, st.st_size))
    return tuple(arquivos)


VERSAO = versao()
