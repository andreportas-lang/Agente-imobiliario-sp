"""Leitura dos critérios de busca sem IA: usada quando a chamada de IA falha, para a conversa não travar."""
import re

from agente.busca.filtros import AREA_RE, canon_tipo, find_vagas, norm
from agente.config import CITY_UF

_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+(?:[.,]\d+)?"
VALOR_RE = re.compile(rf"(?P<rs>r\$\s*)?(?<![\d.,])(?P<n>{_NUM})(?![\d])\s*(?P<u>milh(?:ão|ao|ões|oes)|mi\b|mil\b|k\b)?"
                      r"(?!\s*(?:m²|m2\b|m\b|metros|quartos?|dorm|qtos?|su[ií]tes?|vagas?|anos?|banheiros?))", re.I)
AREA_CURTA_RE = re.compile(r"(?<![\d.,])(\d{2,4})\s?m(?:ts?)?\b", re.I)
QUARTOS_RE = re.compile(r"\b(\d{1,2}|um|dois|tr[eê]s|quatro)\s*(?:quartos?|dorm\w*|qtos?)\b", re.I)
_EXTENSO = {"um": 1, "dois": 2, "tres": 3, "três": 3, "quatro": 4}
_FIM = (r"(?=\s*(?:[,.;:!?\n\d(]|r\$|$)|\s+(?:até|ate|com|sem|para|pra|por|perto|próximo|proximo|entre|acima|abaixo|de\s+\d|"
        r"no|na|em|que|valor|e)\b)")
BAIRRO_RES = [re.compile(rf"\bbairro\s*(?::|é\b|d[eoa]\b)?\s*([^\W\d_].*?){_FIM}", re.I),
              re.compile(rf"\b(?:em|no|na|nos|nas)\s+([^\W\d_].*?){_FIM}", re.I)]
# palavras que mostram que o trecho não é nome de bairro ("no máximo", "na planta", "quero comprar")
NAO_BAIRRO = set("""maximo minimo valor planta condominio total predio andar mes bairro cidade regiao imovel imoveis apartamento
    apto casa sobrado cobertura studio kitnet terreno flat quero queria busco busca buscar procuro procurar preciso comprar compra
    alugar aluguel venda quarto quartos vaga vagas area tamanho metros reais mil milhao milhoes sim nao ok oi ola mais outro outros
    outra outras opcoes tanto faz ver mostre pode aceito prefiro qualquer nova novo obrigado obrigada bom boa dia tarde noite
    """.split())


def _valor(msg):
    achados = []
    for m in VALOR_RE.finditer(msg):
        if re.search(r"(?i)(?:condom[ií]nio|iptu|taxa)\D{0,12}$", msg[:m.start()]):
            continue
        n, u = m["n"], (m["u"] or "").lower()
        if u:
            v = float(n.replace(".", "").replace(",", ".") if re.search(r"\.\d{3}", n) else n.replace(",", "."))
            v *= 1_000_000 if u.startswith("mi") and u != "mil" else 1_000
        else:
            v = float(re.sub(r",\d+$", "", n).replace(".", ""))
        if v >= (300 if m["rs"] else 1000):
            achados.append((bool(m["rs"] or u), int(round(v))))
    achados.sort(key=lambda a: not a[0])  # com "R$" ou "mil/milhão" vale mais que um número solto
    return achados[0][1] if achados else None


def _area(msg, falta_so_area):
    m = AREA_RE.search(msg) or AREA_CURTA_RE.search(msg) or (falta_so_area and re.fullmatch(r"\s*(\d{2,4})\s*", msg))
    return int(m.group(1)) if m and 10 <= int(m.group(1)) <= 2000 else None


def _nome(trecho):
    """O trecho parece nome de bairro? Devolve o nome, ou None."""
    trecho = trecho.strip(" \"'“”")
    palavras = norm(trecho).split("-")
    return trecho if trecho and len(palavras) <= 5 and not NAO_BAIRRO & set(palavras) else None


def _lugares(msg, falta_bairro):
    """(bairro, cidade) citados. Cidade só é reconhecida se estiver na lista interna."""
    nomes = [n for rx in BAIRRO_RES for m in rx.finditer(msg) if (n := _nome(m.group(1)))]
    partes = [p for p in re.split(r"[,;/\n]|\s+-\s+", msg) if p.strip()]
    nomes_soltos = [n for p in partes if not re.search(r"\d|[?!]", p) and (n := _nome(p.strip(" .")))]
    cidade = next((n for n in nomes + nomes_soltos if norm(n) in CITY_UF), None)
    bairro = next((n for n in nomes if norm(n) not in CITY_UF), None)
    if not bairro and falta_bairro:  # resposta direta: "Pinheiros" ou "Pinheiros, 1 milhão, 70 m²"
        bairro = next((n for n in nomes_soltos if norm(n) not in CITY_UF), None)
    return bairro, cidade


def ler_criterios(msg, perfil=None):
    """Critérios encontrados na mensagem, no mesmo formato da extração por IA (None = não citado)."""
    perfil = perfil or {}
    n = norm(msg)
    bairro, cidade = _lugares(msg, not perfil.get("bairro"))
    quartos = QUARTOS_RE.search(msg)
    falta_so_area = bool(perfil.get("bairro") and perfil.get("valor_max") and not perfil.get("area_m2"))
    d = {"bairro": bairro, "cidade": cidade, "valor_max": _valor(msg), "area_m2": _area(msg, falta_so_area),
         "quartos": (_EXTENSO.get(quartos[1].lower()) or int(quartos[1])) if quartos else None,
         "vagas": find_vagas(msg), "tipo": canon_tipo(msg),
         "finalidade": "alugar" if re.search(r"alug|locacao", n) else "comprar" if re.search(r"compra|venda", n) else None}
    pergunta = "?" in msg and not any(d.values())
    return {"intent": "conversa" if pergunta else "busca", **d}
