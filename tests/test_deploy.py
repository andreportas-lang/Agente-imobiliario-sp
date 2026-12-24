"""Deploy com o processo do Streamlit no ar: o app.py novo não pode usar módulos antigos da memória."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent

# Roda em outro processo porque troca os módulos agente.* de sys.modules.
SCRIPT = """
import sys
import agente
from agente.busca import filtros
del filtros.chave_anuncio  # como na versão anterior do módulo
{antes}
from streamlit.testing.v1 import AppTest
at = AppTest.from_file("app.py", default_timeout=60).run()
assert not at.exception, at.exception[0].value
novo = sys.modules["agente.busca.filtros"]
assert novo is not filtros and hasattr(novo, "chave_anuncio")
at.run()
assert not at.exception
assert sys.modules["agente.busca.filtros"] is novo  # sem deploy novo, não recarrega
"""


@pytest.mark.parametrize("antes", ["del agente.VERSAO", "agente.VERSAO = ()"],
                         ids=["versao_sem_carimbo", "arquivos_mudaram"])
def test_app_recarrega_modulos_antigos(antes, tmp_path):
    r = subprocess.run([sys.executable, "-c", SCRIPT.format(antes=antes)], cwd=RAIZ, capture_output=True, text=True,
                       timeout=120, env={**os.environ, "DB_PATH": str(tmp_path / "t.db")})
    assert r.returncode == 0, r.stderr[-2000:]
