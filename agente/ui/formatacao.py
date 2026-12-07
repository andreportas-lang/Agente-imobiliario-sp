"""Formatação de valores e blocos de estatística em HTML."""



def usd(v):
    return "US$&nbsp;" + (f"{v:.4f}" if v < 0.1 else f"{v:.2f}").replace(".", ",")


def brl2(v):
    return "R$&nbsp;" + (f"{v:.3f}" if v < 0.1 else f"{v:.2f}").replace(".", ",")


def secs(ms):
    return f"{ms / 1000:.1f}<small>s</small>"


def tiles(items):
    h = '<div class="stats">'
    for lbl, val, sub in items:
        h += f'<div class="stat"><div class="lbl">{lbl}</div><div class="val">{val}</div>'
        h += (f'<div class="score">{sub}</div>' if sub else "") + "</div>"
    return h + "</div>"
