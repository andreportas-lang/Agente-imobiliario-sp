"""Conversa completa no app: quem informa bairro, valor e tamanho recebe a busca, mesmo se a IA falhar."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from agente import persistencia as P
from agente.busca import grafo
from agente.criterios import ler_criterios

RAIZ = Path(__file__).parent.parent
PEDIDO = "Apartamento para comprar em Pinheiros, até R$ 1,2 milhão, 70 m²"


@pytest.mark.parametrize("msg,perfil,esperado", [
    (PEDIDO, {}, ("Pinheiros", 1_200_000, 70)),
    ("Apartamento para alugar na Vila Mariana, até R$ 4.500, 60 m², perto do metrô", {}, ("Vila Mariana", 4500, 60)),
    ("Casa para comprar no Butantã, até R$ 1,5 milhão, 120 m², com 2 vagas", {}, ("Butantã", 1_500_000, 120)),
    ("quero apto em alto de pinheiros até 800 mil com 65m2", {}, ("alto de pinheiros", 800_000, 65)),
    ("bairro Moema, São Paulo, valor 1.200.000, 80 metros", {}, ("Moema", 1_200_000, 80)),
    ("em São Paulo, no bairro Vila Madalena, 2 milhões, no mínimo 90 m²", {}, ("Vila Madalena", 2_000_000, 90)),
    ("Pinheiros, 1.2 mi, 70 m", {}, ("Pinheiros", 1_200_000, 70)),
    ("Pinheiros", {}, ("Pinheiros", None, None)),
    ("até 900 mil", {"bairro": "Moema"}, (None, 900_000, None)),
    ("70", {"bairro": "Moema", "valor_max": 900_000}, (None, None, 70)),
    ("quero comprar um apartamento de 3 quartos", {}, (None, None, None)),
    ("no máximo 1.000.000, condomínio até R$ 900", {"bairro": "Moema"}, (None, 1_000_000, None))])
def test_criterios_sem_ia(msg, perfil, esperado):
    d = ler_criterios(msg, perfil)
    assert (d["bairro"], d["valor_max"], d["area_m2"]) == esperado and d["intent"] == "busca"


def test_criterios_sem_ia_demais_campos():
    d = ler_criterios("Casa para alugar em Moema, São Paulo, 3 quartos, 2 vagas")
    assert (d["cidade"], d["finalidade"], d["quartos"], d["vagas"], d["tipo"]) == ("São Paulo", "alugar", 3, 2, "casa")
    assert ler_criterios("qual deles tem varanda?", {"bairro": "Moema"})["intent"] == "conversa"


@pytest.fixture
def app(tmp_path, monkeypatch):
    for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "APP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    P.reset(path=tmp_path / "t.db")
    monkeypatch.setattr(grafo, "run_collectors", lambda p, sites, cfg: grafo.ensure_fin(p) and ([
        {"url": f"https://www.quintoandar.com.br/imovel/{i}", "fonte": "QuintoAndar", "titulo": "Apartamento", "trecho": "",
         "preco": 900_000, "area": 80, "bairro_item": p["bairro"]} for i in range(100, 110)], [], 0))
    yield lambda: AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60).run()
    P.reset()


def enviar(at, msg):
    at.chat_input[0].set_value(msg).run()
    assert not at.exception
    return at.session_state["last_state"]


def test_conversa_com_ia(app, monkeypatch):
    def ia(s, no, system, user, **k):
        if no == "extract":  # valores em texto também acontecem
            return json.dumps({"intent": "busca", "bairro": "Pinheiros", "valor_max": "1200000", "area_m2": 70})
        return json.dumps({"opcoes": [{"id": i, "aderencia": 90, "motivo": "ok"} for i in range(3)]})
    monkeypatch.setattr(grafo, "llm", ia)
    s = enviar(app(), PEDIDO)
    assert not s["missing"] and not s["errors"] and len(s["top3"]) == 3


@pytest.mark.parametrize("mensagens", [[PEDIDO], ["Pinheiros", "comprar até 1,2 milhão", "70"]])
def test_conversa_sem_ia_busca_mesmo_assim(app, mensagens):
    """Regressão: com a IA fora do ar, o app pedia bairro e valor para sempre e não dizia o motivo."""
    at = app()
    for m in mensagens:
        s = enviar(at, m)
        assert "A IA não respondeu" in s["reply"] and "chave da Claude não está configurada" in s["reply"]
    assert not s["missing"] and len(s["top3"]) == 3 and "Encontrei **3 opções**" in s["reply"]


def test_provedor_inicial_e_o_que_tem_chave(app, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    assert app().session_state["aj_provider"] == "Claude"


def test_escolha_de_provedor_vale_na_proxima_visita(app, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "chave-de-teste")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    u = P.usage_load()
    u["ia"] = {"aj_provider": "Claude", "aj_modelo_Claude": "claude-sonnet-5-5", "padrao": "claude"}
    P.usage_save(u)
    at = app()
    assert (at.session_state["aj_provider"], at.session_state["aj_modelo_Claude"]) == ("Claude", "claude-sonnet-5-5")


def test_padrao_e_claude_haiku(app, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "chave-de-teste")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    u = P.usage_load()
    u["ia"] = {"aj_provider": "OpenAI"}  # gravado quando a OpenAI ainda era o padrão
    P.usage_save(u)
    at = app()
    assert (at.session_state["aj_provider"], at.session_state["aj_modelo_Claude"]) == ("Claude", "claude-haiku-5-5")


def test_escolher_openai_em_ajustes_continua_valendo(app, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "chave-de-teste")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    u = P.usage_load()
    u["ia"] = {"aj_provider": "OpenAI", "padrao": "claude"}
    P.usage_save(u)
    assert app().session_state["aj_provider"] == "OpenAI"
