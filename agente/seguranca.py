"""Defesas do app: URLs não confiáveis (SSRF e links), segredos em mensagens de erro, textos externos na tela e CSV.

Os endereços que o app abre vêm de fora: resultados de busca, anúncios, redirecionamentos e a tabela de URLs da
página Ajustes. Nenhum deles pode alcançar a rede interna do servidor (localhost, IPs privados, metadados de nuvem).
"""
import ipaddress
import re
import socket
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import getproxies

from agente.infra import secret

MAX_REDIRECTS = 8
MAX_BYTES = 20_000_000  # resposta maior que isso é interrompida
SEGREDOS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "APIFY_TOKEN", "TAVILY_API_KEY", "SERPER_API_KEY", "BRAVE_API_KEY",
            "APP_PASSWORD", "DATABASE_URL", "DDG_PROXY", "SEARXNG_URL")


class URLBloqueada(ValueError):
    """Endereço que o app não pode abrir."""


# ---------------------------------------------------------------------------
# URLs
# ---------------------------------------------------------------------------
def url_segura(url):
    """A URL, se for http(s) comum; senão "". Barra javascript:, data:, usuário/senha embutidos e caracteres de controle."""
    url = str(url or "").strip()
    if re.search(r"[\s\x00-\x1f\x7f<>\"\\]", url):
        return ""
    try:
        u = urlparse(url)
        ok = u.scheme.lower() in ("http", "https") and u.hostname and "@" not in u.netloc
        u.port  # porta inválida levanta ValueError
    except ValueError:
        return ""
    return url if ok else ""


def foto_segura(url):
    """URL de foto que pode ir para a tela: https comum, e não a imagem genérica do portal; senão ""."""
    url = url_segura(url)
    if not url.lower().startswith("https://") or re.search(r"(?i)open-graph|logo|\.svg\b|/icons?/", url):
        return ""
    return url


def dominio_confere(url, dominio):
    """O host é o domínio ou um subdomínio dele? ("loft.com.br.golpe.com" não é "loft.com.br")"""
    try:
        host = (urlparse(str(url or "")).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host == dominio or host.endswith("." + dominio)


def _ip_publico(ip):
    ip = ipaddress.ip_address(ip.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


def validar_destino(url):
    """Confere o destino antes de abrir. Devolve (host, porta, ip) para fixar a conexão no IP conferido; o ip é None
    quando um proxy de saída resolve os nomes. Levanta URLBloqueada se apontar para a rede interna."""
    if not url_segura(url):
        raise URLBloqueada("endereço inválido ou não permitido")
    u = urlparse(url)
    host, porta = u.hostname.rstrip("."), u.port or (443 if u.scheme.lower() == "https" else 80)
    via_proxy = bool(getproxies().get(u.scheme.lower()))
    try:
        ips = list(dict.fromkeys(i[4][0] for i in socket.getaddrinfo(host, porta, type=socket.SOCK_STREAM)))
    except (OSError, UnicodeError):
        if via_proxy and host != "localhost" and "." in host:
            return host, porta, None
        raise URLBloqueada("não foi possível localizar o site") from None
    if not ips or not all(_ip_publico(ip) for ip in ips):
        raise URLBloqueada("o endereço aponta para uma rede interna")
    return host, porta, None if via_proxy else ips[0]


def seguir(url, abrir):
    """Abre a URL seguindo redirecionamentos um a um, com cada destino conferido. abrir(url, destino) -> resposta."""
    for _ in range(MAX_REDIRECTS + 1):
        url = url.strip().replace(" ", "%20")
        r = abrir(url, validar_destino(url))
        destino = r.headers.get("location") if r.status_code in (301, 302, 303, 307, 308) else None
        if not destino:
            return r
        url = urljoin(url, destino)
    raise URLBloqueada("redirecionamentos demais")


def preencher(modelo, ctx):
    """Troca {nome} pelo valor de ctx. Não usa str.format: o modelo é digitado na tela e o format aceitaria
    atributos ({x.__class__}) e larguras gigantes ({x:>999999999})."""
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx.get(m.group(1), m.group(0))), str(modelo))


# ---------------------------------------------------------------------------
# Segredos em mensagens de erro
# ---------------------------------------------------------------------------
def redigir(texto):
    """Tira chaves, senhas e tokens de um texto que vai para a tela (erros de API, banco e proxy)."""
    texto = str(texto)
    partes = set()
    for nome in SEGREDOS:
        v = secret(nome)
        if not isinstance(v, str):
            continue
        if "://" in v:  # de uma URL, são sigilosas a URL inteira e a senha (mesmo quebrada por caractere especial)
            partes.add(v)
            m = re.match(r"[^:/]+://[^:/@]*:(.+)@", v)
            if m:
                partes |= {m.group(1), unquote(m.group(1)), *re.split(r"[/?#@:]", m.group(1))}
        else:
            partes.add(v)
    for p in sorted((p for p in partes if len(p) >= 6), key=len, reverse=True):
        texto = texto.replace(p, "•••")
    texto = re.sub(r"(://[^:/@\s]*:)[^@\s]+@", r"\1•••@", texto)
    texto = re.sub(r"(?i)([?&](?:token|key|api_?key|password)=)[^&\s]+", r"\1•••", texto)
    return re.sub(r"\b(sk-|tvly-|apify_api_)[\w-]{8,}", r"\1•••", texto)


# ---------------------------------------------------------------------------
# Textos externos na tela e no CSV
# ---------------------------------------------------------------------------
def md(texto):
    """Texto de fora (título de anúncio) dentro de markdown: escapa o que viraria link, imagem ou HTML."""
    return re.sub(r"([\\`*_\[\]()<>#|!~$])", r"\\\1", re.sub(r"\s+", " ", str(texto or "")))


def sem_imagens(texto):
    """Resposta da IA sem imagens: um anúncio malicioso poderia induzi-la a carregar uma imagem que leva dados embora."""
    texto = re.sub(r"!(?=\[)", "", str(texto or ""))
    return re.sub(r"(?i)<\s*img\b", "&lt;img", texto)


def csv_seguro(v):
    """Célula de texto que o Excel leria como fórmula ganha um apóstrofo na frente."""
    return "'" + v if isinstance(v, str) and v.lstrip()[:1] in ("=", "+", "-", "@") else v
