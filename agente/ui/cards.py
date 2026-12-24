"""HTML dos cartões de imóveis (resultado e salvos). Os botões são componentes do Streamlit, em app.py."""
import html as htmllib

from agente.busca.filtros import brl
from agente.seguranca import foto_segura
from agente.titulos import titulo_limpo
from agente.ui.logos import fonte_html


def money_html(v, fin):
    """Valor abreviado e sem corte: R$ 1,1MM / R$ 850 mil / R$ 4.500."""
    if not v:
        return '<span class="muted">Não informado</span>'
    exato = brl(v)
    if v >= 1_000_000:
        n = f"{v / 1e6:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        body = f"R$&nbsp;{n}<small>mi</small>"
    elif v >= 10_000:
        n = f"{v / 1e3:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        body = f"R$&nbsp;{n}<small>mil</small>"
    else:
        body = f"R$&nbsp;{v:,.0f}".replace(",", ".")
    return f'<span title="{exato}">{body}</span>'


def _e(x):
    return htmllib.escape(str(x), quote=True)


def preco_html(v, fin):
    """Valor completo (R$ 1.480.000); aluguel ganha "/mês"."""
    if not v:
        return "Valor não informado"
    return _e(brl(v)).replace(" ", "&nbsp;") + ('<small class="muted">/mês</small>' if fin == "alugar" else "")


def foto_html(o):
    """Foto do anúncio. O texto fica atrás da imagem: aparece se não houver foto ou se ela não carregar."""
    foto = foto_segura(o.get("foto"))
    img = f'<img src="{_e(foto)}" alt="" loading="lazy" referrerpolicy="no-referrer">' if foto else ""
    return f'<div class="foto"><span>Sem foto</span>{img}</div>'


def selos(itens):
    """Destaque de cada opção, só com dados comparáveis: a 1ª é a mais aderente; depois menor preço e maior área."""
    out = [""] * len(itens)
    if not itens:
        return out
    out[0] = "Mais aderente"
    for rotulo, campo, fn in (("Menor preço", "preco", min), ("Maior área", "area_m2", max)):
        vals = [o.get(campo) for o in itens]
        if len(vals) > 1 and all(vals) and vals.count(fn(vals)) == 1 and not out[vals.index(fn(vals))]:
            out[vals.index(fn(vals))] = rotulo
    return out


def _plural(n, um, varios):
    return f"{int(n)} {um if int(n) == 1 else varios}"


def avisos(o):
    """O que o usuário precisa conferir no anúncio."""
    out = []
    if o.get("verificado") is False:
        out.append("Não consegui confirmar se o anúncio ainda está no ar, porque o site bloqueia a checagem.")
    if o.get("preco_busca"):
        out.append(f"A busca indicava {brl(o['preco_busca'])}; usei o valor atual da página.")
    elif o.get("preco") and o.get("preco_origem") == "busca":
        out.append("Preço lido do resultado de busca; pode estar desatualizado.")
    if o.get("tipo_flag"):
        out.append(o["tipo_flag"])
    if not o.get("preco"):
        out.append("Valor não identificado; confirme no anúncio.")
    return out + list(o.get("alertas") or [])


def card_html(o, fin, selo=""):
    """Foto e dados de uma opção do resultado."""
    preco, area = o.get("preco"), o.get("area_m2")
    score = min(max(int(o.get("aderencia") or 0), 0), 100)
    dados = [f"{area}&nbsp;m²" if area else "Área não confirmada"]
    if o.get("quartos"):
        dados.append(_plural(o["quartos"], "quarto", "quartos"))
    if o.get("vagas") is not None:
        dados.append(_plural(o["vagas"], "vaga", "vagas"))
    extras = [fonte_html(o["fonte"]) + (", anúncio no ar" if o.get("verificado") else "")]
    if o.get("tambem_em"):
        extras.append("também em " + _e(", ".join(o["tambem_em"])))
    if score:
        extras.append(f"{score}% de aderência")
    if o.get("similaridade"):
        extras.append(f"{int(o['similaridade'])}% parecido com seus salvos")
    detalhes = [x for x in [o.get("endereco"), *(x["texto"] for x in o.get("proximidade") or [])] if x]
    est = o.get("estado") or {}
    if est.get("estado") and est.get("confianca") != "baixa":
        detalhes.append(f"estado {est['estado']}" + (f", cerca de {est['idade']} anos" if est.get("idade") is not None else ""))
    if o.get("reforma_estimada"):
        detalhes.append(f"reforma estimada em {brl(o['reforma_estimada'])}")
    m2 = f'<span class="muted">{_e(brl(preco / area))}/m²</span>' if preco and area and fin != "alugar" else ""
    h = [foto_html(o), f'<div class="linha"><span class="preco">{preco_html(preco, fin)}</span>{m2}',
         f'<span class="selo">{_e(selo)}</span>' if selo else "", "</div>",
         f'<div class="nome">{_e(titulo_limpo(o))}</div>',
         '<div class="dados">' + "".join(f"<span>{x}</span>" for x in dados)
         + "".join(f'<span class="muted">{x}</span>' for x in extras) + "</div>"]
    if o.get("motivo"):
        h.append(f'<div class="porque">{_e(o["motivo"])}</div>')
    if detalhes:
        h.append('<div class="dados porque">' + "".join(f"<span>{_e(x)}</span>" for x in detalhes) + "</div>")
    av = avisos(o)
    if av:
        h.append('<div class="avisos">' + "".join(f"<div>{_e(a)}</div>" for a in av) + "</div>")
    return "".join(h)


def m2_de(o):
    return round(o["preco"] / o["area_m2"]) if o.get("preco") and o.get("area_m2") else None


def melhores(itens):
    """{campo: melhor valor} entre imóveis da mesma finalidade; vazio se houver só um."""
    out = {}
    for campo, ler, fn in (("preco", lambda o: o.get("preco"), min), ("area_m2", lambda o: o.get("area_m2"), max),
                           ("m2", m2_de, min)):
        vals = [v for v in map(ler, itens) if v]
        if len(vals) > 1 and len(set(vals)) > 1:
            out[campo] = fn(vals)
    return out


def salvo_html(o, melhor):
    """Foto e ficha de um imóvel salvo. As linhas são sempre as mesmas, para comparar lado a lado."""
    fin, area, m2 = o.get("finalidade"), o.get("area_m2"), m2_de(o)
    est = (o.get("estado") or {}).get("estado")
    linhas = [("Preço", preco_html(o.get("preco"), fin) if o.get("preco") else "—", o.get("preco"), "preco"),
              ("Área", f"{area}&nbsp;m²" if area else "—", area, "area_m2"),
              ("Por m²", _e(brl(m2)) if m2 else "—", m2, "m2"),
              ("Quartos", str(int(o["quartos"])) if o.get("quartos") else "—", None, ""),
              ("Vagas", str(int(o["vagas"])) if o.get("vagas") is not None else "—", None, ""),
              ("Estado", _e(est or "—"), None, ""),
              ("Aderência", f"{int(o['aderencia'])}%" if o.get("aderencia") else "—", None, ""),
              ("Site", fonte_html(o.get("fonte")), None, "")]
    ficha = "".join(f'<div{" class=melhor" if v and melhor.get(c) == v else ""}><dt>{r}</dt><dd>{x}</dd></div>'
                    for r, x, v, c in linhas)
    return f'{foto_html(o)}<div class="nome">{_e(titulo_limpo(o))}</div><dl class="ficha">{ficha}</dl>'
