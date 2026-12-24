"""Defesas do app: endereços internos, links, segredos em erros, textos externos e senha de acesso."""
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from agente import persistencia, seguranca as S
from agente.busca import coleta
from agente.busca.filtros import is_listing_url
from agente.ui.cards import card_html

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture
def dns(monkeypatch):
    """DNS simulado, sem proxy de saída."""
    nomes = {"publico.com": "8.8.8.8", "interno.com": "10.0.0.5", "misto.com": "8.8.8.8 127.0.0.1"}

    def resolver(host, porta, **kw):
        ips = nomes.get(host) or (host if host[0].isdigit() or ":" in host else None)
        if host == "localhost":
            ips = "127.0.0.1"
        if not ips:
            raise socket.gaierror
        return [(0, 0, 0, "", (ip, porta)) for ip in ips.split()]

    monkeypatch.setattr(S.socket, "getaddrinfo", resolver)
    monkeypatch.setattr(S, "getproxies", dict)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost:8501/", "http://169.254.169.254/latest/meta-data/", "http://interno.com/",
    "http://misto.com/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "file:///etc/passwd", "http://a:b@publico.com/",
    "http://naoexiste.com/"])
def test_bloqueia_rede_interna(dns, url):
    with pytest.raises(S.URLBloqueada):
        S.validar_destino(url)


def test_publico_fixa_o_ip(dns):
    assert S.validar_destino("https://publico.com/x") == ("publico.com", 443, "8.8.8.8")


def test_redirecionamento_para_rede_interna(dns):
    abertas = []

    def abrir(url, destino):
        abertas.append(url)
        return SimpleNamespace(status_code=302, headers={"location": "http://169.254.169.254/"})

    with pytest.raises(S.URLBloqueada):
        S.seguir("https://publico.com/", abrir)
    assert abertas == ["https://publico.com/"]


def test_dominio_parecido_e_esquema_perigoso_nao_sao_anuncio():
    assert is_listing_url("https://www.loft.com.br/imovel/x/abc")
    assert not is_listing_url("https://loft.com.br.golpe.com/imovel/x/abc")
    assert not is_listing_url("javascript://loft.com.br/imovel/%0aalert(1)")


def test_card_escapa_html_e_omite_link_perigoso():
    h = card_html({"titulo": "<script>alert(1)</script> casa", "fonte": "<b>x", "url": "javascript:alert(1)",
                   "foto": "javascript:alert(1)", "endereco": '"><img src=x onerror=alert(1)>'}, "comprar")
    assert "<script" not in h and "<b>x" not in h and "javascript:" not in h and "<img" not in h


def test_modelo_de_url_nao_acessa_atributos():
    assert S.preencher("{uf}/{uf.__class__}/{uf:>99}/{outro}", {"uf": "sp"}) == "sp/{uf.__class__}/{uf:>99}/{outro}"


def test_redigir(monkeypatch):
    segredos = {"DATABASE_URL": "postgresql://u:pa/ss-secreta@h:5432/db", "APIFY_TOKEN": "token-do-apify"}
    monkeypatch.setattr(S, "secret", segredos.get)
    t = S.redigir('invalid port "ss-secreta" token-do-apify http://x:senha@proxy https://a/?token=zzz&b=1')
    assert not any(x in t for x in ("ss-secreta", "token-do-apify", "senha", "zzz")) and "b=1" in t


def test_apify_token_fora_da_url_e_ator_validado(monkeypatch):
    visto = {}
    monkeypatch.setattr(coleta, "secret", lambda n: "tok")
    monkeypatch.setattr(coleta.requests, "post", lambda url, **kw: visto.update(url=url, **kw) or
                        SimpleNamespace(status_code=200, json=lambda: []))
    coleta.collect_apify("ZAP Imóveis", "joao/ator-zap", "", {}, "comprar")
    assert "joao~ator-zap" in visto["url"] and "token" not in visto["params"]
    with pytest.raises(ValueError):
        coleta.collect_apify("ZAP Imóveis", "x?y=1#", "", {}, "comprar")


def test_textos_externos():
    assert S.md("Casa ![x](http://e)") == r"Casa \!\[x\]\(http://e\)"
    assert "![" not in S.sem_imagens("oi ![x](https://e/?q=1)")
    assert S.csv_seguro("=HYPERLINK(1)") == "'=HYPERLINK(1)" and S.csv_seguro(-3) == -3


def test_tls_no_banco_remoto():
    f = persistencia._com_tls
    assert f("postgresql://u:p@db.x.co/postgres").endswith("?sslmode=require")
    assert f("postgresql://u:p@h/db?a=1").endswith("&sslmode=require")
    for url in ("postgresql://u:p@h/db?sslmode=verify-full", "postgresql://u:p@localhost/db"):
        assert f(url) == url


def test_senha_de_acesso(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("APP_PASSWORD", "senha-correta")
    monkeypatch.setattr("time.sleep", lambda s: None)
    at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60).run()
    assert not at.exception and len(at.text_input) == 1 and not at.chat_input
    at.text_input[0].input("errada")
    at.button[0].click().run()
    assert at.error and not at.chat_input
    at.text_input[0].input("senha-correta")
    at.button[0].click().run()
    assert not at.exception and at.chat_input
    persistencia.reset()
