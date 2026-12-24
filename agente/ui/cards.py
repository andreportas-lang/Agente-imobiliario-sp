"""HTML dos cartões de imóveis."""
import html as htmllib

from agente.busca.filtros import brl
from agente.seguranca import url_segura
from agente.titulos import titulo_limpo


def money_html(v, fin):
    """Valor abreviado e sem corte: R$ 1,1MM / R$ 850 mil / R$ 4.500."""
    if not v:
        return '<span class="muted">Não informado</span>'
    exato = brl(v)
    if v >= 1_000_000:
        n = f"{v / 1e6:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        body = f"R$&nbsp;{n}<small>MM</small>"
    elif v >= 10_000:
        n = f"{v / 1e3:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        body = f"R$&nbsp;{n}<small>mil</small>"
    else:
        body = f"R$&nbsp;{v:,.0f}".replace(",", ".")
    return f'<span title="{exato}">{body}</span>'


def card_html(i, o, fin):
    e = lambda x: htmllib.escape(str(x), quote=True)
    area = o.get("area_m2")
    score = min(max(int(o.get("aderencia") or 0), 0), 100)
    quartos, vagas = o.get("quartos"), o.get("vagas")
    parts = [
        '<div class="card"><div class="card-top">',
        f'<div class="rank">{i}</div><h4>{e(titulo_limpo(o))}</h4>',
        f'<span class="pill">{e(o["fonte"])}</span></div>',
        '<div class="stats">',
        f'<div class="stat"><div class="lbl">{"Aluguel" if fin == "alugar" else "Valor"}</div>'
        f'<div class="val">{money_html(o.get("preco"), fin)}</div></div>',
        '<div class="stat"><div class="lbl">Área</div><div class="val">'
        + (f"{area}<small>m²</small>" if area else '<span class="muted">Não confirmada</span>') + "</div></div>",
        '<div class="stat"><div class="lbl">Quartos</div><div class="val">'
        + (f"{int(quartos)}" if quartos else '<span class="muted">—</span>') + "</div></div>",
        '<div class="stat"><div class="lbl">Vagas</div><div class="val">'
        + (f"{int(vagas)}" if vagas is not None else '<span class="muted">—</span>') + "</div></div>",
        "</div>",
        f'<div class="score">Aderência ao pedido · <b>{score}%</b></div><div class="bar"><i style="width:{score}%"></i></div>',
        f'<div class="why">{e(o.get("motivo", ""))}</div>',
    ]
    pills = []
    if o.get("endereco"):
        pills.append(f'<span class="pill">📍 {e(o["endereco"])}</span>')
    for x in o.get("proximidade") or []:
        pills.append(f'<span class="pill">🚶 {e(x["texto"])}</span>')
    if o.get("tipo_detectado"):
        pills.append(f'<span class="pill">🏷️ {e(o["tipo_detectado"])}</span>')
    est = o.get("estado") or {}
    if est.get("estado") and est.get("confianca") != "baixa":
        idade = f", ~{est['idade']} anos" if est.get("idade") is not None else ""
        pills.append(f'<span class="pill" title="{e("; ".join(est.get("motivos") or []))}">🔧 {e(est["estado"])}{e(idade)}</span>')
    if o.get("reforma_estimada"):
        pills.append(f'<span class="pill">🧱 reforma ~{e(brl(o["reforma_estimada"]))}</span>')
    if o.get("similaridade"):
        pills.append(f'<span class="pill" title="{e(o.get("parecido_com") or "")}">🛒 {int(o["similaridade"])}% parecido com o carrinho</span>')
    if o.get("verificado"):
        pills.append('<span class="pill">✅ anúncio confirmado no ar</span>')
    if pills:
        parts.append('<div class="tags">' + " ".join(pills) + "</div>")
    if o.get("verificado") is False:
        parts.append('<div class="alert">⚠️ Não consegui confirmar se o anúncio ainda está no ar (o site bloqueia a checagem '
                     'automática). Se abrir “página não encontrada”, ele já saiu do ar.</div>')
    if o.get("preco_busca"):
        parts.append(f'<div class="alert">ℹ️ A busca indicava {e(brl(o["preco_busca"]))}; usei o valor atual lido na página.</div>')
    elif o.get("preco") and o.get("preco_origem") == "busca":
        parts.append('<div class="alert">⚠️ Preço lido do resultado de busca; pode estar desatualizado. Confirme no anúncio.</div>')
    if o.get("tipo_flag"):
        parts.append(f'<div class="alert">⚠️ {e(o["tipo_flag"])}</div>')
    if not o.get("preco"):
        parts.append('<div class="warn">💲 Valor não identificado no anúncio — confirme no link.</div>')
    for a in o.get("alertas") or []:
        parts.append(f'<div class="alert">⚠️ {e(a)}</div>')
    if url_segura(o["url"]):
        parts.append(f'<a class="cta" href="{e(o["url"])}" target="_blank" rel="noopener noreferrer">Abrir anúncio ↗</a>')
    parts.append("</div>")
    return "".join(parts)
