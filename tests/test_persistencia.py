import json
import os

import pytest

from agente import persistencia as P

BACKENDS = ["sqlite"] + (["postgres"] if os.environ.get("TEST_DATABASE_URL") else [])


@pytest.fixture(params=BACKENDS)
def db(request, tmp_path):
    if request.param == "sqlite":
        d = P.reset(path=tmp_path / "t.db")
    else:
        d = P.reset(url=os.environ["TEST_DATABASE_URL"])
        for t in ("carrinho", "descartados", "mensagens", "buscas", "uso_runs", "uso_cfg"):
            d.run(f"DELETE FROM {t}")
    yield d
    P.reset()


def test_carrinho_ida_e_volta_mantem_ordem_e_remove_duplicados(db):
    items = [{"url": "https://a", "titulo": "Apê A", "preco": 500000},
             {"url": "https://b", "titulo": "Casa B", "preco": None},
             {"url": "https://a", "titulo": "duplicado"}]
    assert P.cart_save(items)
    assert P.cart_load() == items[:2]
    P.cart_save(items[1:2])
    assert [c["url"] for c in P.cart_load()] == ["https://b"]
    P.cart_save([])
    assert P.cart_load() == []


def test_carrinho_sobrevive_a_nova_conexao(db, tmp_path):
    P.cart_save([{"url": "https://x", "titulo": "X"}])
    if not db.pg:
        P.reset(path=db.path)
    else:
        P.reset(url=os.environ["TEST_DATABASE_URL"])
    assert P.cart_load()[0]["titulo"] == "X"


def test_conversa(db):
    P.messages_add([{"role": "user", "content": "oi"}, {"role": "assistant", "content": "olá"}])
    P.messages_add([{"role": "user", "content": "apto em Pinheiros"}])
    assert [m["content"] for m in P.messages_load()] == ["oi", "olá", "apto em Pinheiros"]
    assert [m["content"] for m in P.messages_load(limit=2)] == ["olá", "apto em Pinheiros"]
    P.messages_clear()
    assert P.messages_load() == []


def test_historico_de_buscas(db):
    P.search_add("primeira", {"bairro": "Pinheiros"}, [{"url": "https://1"}])
    P.search_add("segunda", {"bairro": "Moema"}, [])
    h = P.search_list()
    assert [b["pergunta"] for b in h] == ["segunda", "primeira"]
    assert h[1]["perfil"] == {"bairro": "Pinheiros"} and h[1]["top3"] == [{"url": "https://1"}]
    P.search_clear()
    assert P.search_list() == []


def test_uso(db, monkeypatch):
    monkeypatch.setattr(P, "MAX_RUNS", 3)
    for i in range(5):
        P.usage_add_run({"ts": i, "provider": "Claude", "cost_usd": i / 100})
    u = P.usage_load()
    assert [r["ts"] for r in u["runs"]] == [2, 3, 4]
    u["budget"]["Claude"], u["since"]["Claude"] = 10.0, 3
    P.usage_save(u)
    u2 = P.usage_load()
    assert u2["budget"] == {"Claude": 10.0} and u2["since"] == {"Claude": 3}


def test_importa_json_antigo(tmp_path, monkeypatch):
    (tmp_path / "cart.json").write_text(json.dumps([{"url": "https://velho", "titulo": "Antigo"}]))
    (tmp_path / "usage_log.json").write_text(json.dumps({"budget": {"OpenAI": 5}, "since": {}, "runs": [{"ts": 1}]}))
    monkeypatch.setattr(P, "ROOT", tmp_path)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "novo.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    P.reset()
    try:
        assert P.cart_load()[0]["titulo"] == "Antigo"
        u = P.usage_load()
        assert u["budget"] == {"OpenAI": 5} and len(u["runs"]) == 1
    finally:
        P.reset()


def test_falha_no_banco_nao_derruba_o_app(monkeypatch):
    def boom():
        raise RuntimeError("sem banco")
    monkeypatch.setattr(P, "db", boom)
    assert P.cart_load() == [] and P.cart_save([{"url": "u"}]) is False
    assert P.messages_load() == [] and P.search_list() == []
    assert P.usage_load()["runs"] == []


def test_descartados(db):
    a, b = {"url": "https://a", "titulo": "A"}, {"url": "https://b", "titulo": "B"}
    assert P.discard_add(a) and P.discard_add(b) and P.discard_add(a)  # repetir não duplica
    assert P.discard_load() == [a, b]
    P.messages_clear()
    assert P.discard_remove("https://a")
    assert P.discard_load() == [b]
