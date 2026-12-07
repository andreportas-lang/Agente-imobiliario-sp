"""Avaliação de pagamento: à vista, financiamento (SAC/Price) e consórcio. Sem Streamlit."""


from agente.busca.filtros import brl


RATES_DATE_DEFAULT = "out/2026 (reportagens)"
BANKS_DEFAULT = [  # taxas mínimas nominais a.a. + TR; dependem de renda, relacionamento e entrada
    {"Banco": "Caixa", "Taxa a.a. (%)": 10.26, "Obs": "mín. c/ relacionamento, jun/2026; reajuste não confirmado"},
    {"Banco": "Banco do Brasil", "Taxa a.a. (%)": 11.60, "Obs": "mín., jun/2026; reajuste não confirmado"},
    {"Banco": "Santander", "Taxa a.a. (%)": 12.49, "Obs": "reajuste de out/2026"},
    {"Banco": "Itaú", "Taxa a.a. (%)": 12.95, "Obs": "reajuste de out/2026"},
    {"Banco": "Bradesco", "Taxa a.a. (%)": 15.00, "Obs": "reajuste de out/2026"},
]
CONS_DEFAULT = [  # taxa de administração total; fundo de reserva típico de 1% a 3%
    {"Administradora": "Caixa Consórcios", "Taxa adm. (%)": 18.0, "Prazo máx. (meses)": 200, "Fundo reserva (%)": 2.0},
    {"Administradora": "Porto Seguro", "Taxa adm. (%)": 20.0, "Prazo máx. (meses)": 200, "Fundo reserva (%)": 2.0},
    {"Administradora": "Ademicon", "Taxa adm. (%)": 18.0, "Prazo máx. (meses)": 180, "Fundo reserva (%)": 2.0},
    {"Administradora": "Itaú", "Taxa adm. (%)": 19.0, "Prazo máx. (meses)": 200, "Fundo reserva (%)": 2.0},
    {"Administradora": "Sicredi", "Taxa adm. (%)": 17.0, "Prazo máx. (meses)": 180, "Fundo reserva (%)": 2.0},
]


def _npv(flows, r):
    return sum(cf / (1 + r) ** t for t, cf in flows)


def irr_monthly(flows):
    """Menor taxa mensal > 0 que zera o fluxo [(mês, valor)]. Varre uma grade e refina por bisseção
    (o fluxo do consórcio tem várias trocas de sinal, então a bisseção direta não serve).
    Devolve None quando não existe taxa positiva que zere o fluxo (ex.: consórcio contemplado
    depois de ~1/3 do prazo, em que se paga mais antes de receber do que depois)."""
    if _npv(flows, 0.0) >= 0:
        return 0.0
    prev = 0.0
    for k in range(1, 401):  # até 20% ao mês, passos de 0,05%
        r = k * 0.0005
        if _npv(flows, r) >= 0:
            lo, hi = prev, r
            for _ in range(60):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if _npv(flows, mid) < 0 else (lo, mid)
            return (lo + hi) / 2
        prev = r
    return None


def annualize(r_month):
    if r_month is None:
        return None
    return ((1 + r_month) ** 12 - 1) * 100


def fin_calc(pv, n, taxa_aa, sistema, seg_pct_m, adm_m, tarifa, extra_aa=0.0, modo="prazo"):
    """Financiamento SAC ou Price (taxa nominal a.a.; juros mensais = taxa/12).
    extra_aa: amortização extra fixa, paga no 12º mês de cada ano sobre o saldo devedor.
    modo: "prazo" (mantém a parcela e quita antes) ou "parcela" (mantém o prazo e reduz a parcela)."""
    i = taxa_aa / 100 / 12
    amort_fix = pv / n
    pmt = (pv * i / (1 - (1 + i) ** -n)) if i > 0 else pv / n
    saldo, parcelas, extras, juros_tot, seg_tot = pv, [], [], 0.0, 0.0
    for t in range(1, n + 1):
        if saldo <= 0.005:
            break
        juros, seg = saldo * i, saldo * seg_pct_m / 100
        amort = amort_fix if sistema == "SAC" else pmt - juros
        amort = saldo if t >= n else min(amort, saldo)
        parcelas.append(amort + juros + seg + adm_m)
        juros_tot += juros
        seg_tot += seg
        saldo -= amort
        if extra_aa > 0 and t % 12 == 0 and saldo > 0.005 and t < n:
            ex = min(extra_aa, saldo)
            saldo -= ex
            extras.append((t, ex))
            if modo == "parcela" and saldo > 0.005:  # recalcula a parcela para o prazo restante
                rem = n - t
                amort_fix = saldo / rem
                pmt = (saldo * i / (1 - (1 + i) ** -rem)) if i > 0 else saldo / rem
    flows = [(0, pv - tarifa)] + [(k + 1, -x) for k, x in enumerate(parcelas)] + [(t, -ex) for t, ex in extras]
    return {"primeira": parcelas[0], "ultima": parcelas[-1], "total_parcelas": sum(parcelas),
            "extras": sum(ex for _, ex in extras), "juros": juros_tot, "seguros": seg_tot + adm_m * len(parcelas),
            "meses": len(parcelas), "cet": annualize(irr_monthly(flows))}


def cons_calc(carta, n, adm_pct, fr_pct, seg_pct_m, mes_cont):
    """Consórcio: parcela = (crédito + taxa adm + fundo de reserva)/prazo + seguro. CET considera a contemplação no mês informado."""
    if carta <= 0 or n < 2:
        return None
    adm, fr = carta * adm_pct / 100, carta * fr_pct / 100
    parcela = (carta + adm + fr) / n + carta * seg_pct_m / 100
    m = min(max(int(mes_cont), 1), n - 1)
    flows = [(m, carta)] + [(t, -parcela) for t in range(1, n + 1)]
    return {"parcela": parcela, "total": parcela * n, "adm": adm, "fr": fr, "mes": m,
            "cet": annualize(irr_monthly(flows))}


def pay_scenarios(preco, entrada, banks, cons, anos, n_cons, mes_cont, cota, itbi, desc, seg_f, tarifa, adm_m, tr,
                  seg_c, incluir, inc_cons=0.0, extra_aa=0.0, modo_am="prazo", reforma=0.0, reforma_sem=0, reforma_consorcio=False,
                  reforma_fin=False, taxa_ref_aa=18.0, anos_ref=10, cota_ref=80.0):
    """Monta as linhas do comparativo: à vista, financiamento (SAC/Price por banco) e consórcio (por administradora).
    reforma: custo da obra, pago com recursos próprios logo após a compra (entra no total de todas as opções).
    reforma_consorcio: soma a reforma à carta de crédito do consórcio (paga em parcelas, com taxa de administração e
    fundo de reserva, em vez de à vista). Financiamento e à vista continuam pagando a obra com recursos próprios.
    reforma_fin: financia a reforma nas linhas de financiamento, como um empréstimo À PARTE (Price, taxa_ref_aa a.a.,
    anos_ref anos, até cota_ref % da obra; o resto sai do bolso). O financiamento imobiliário comum só cobre a compra
    (e até a cota do imóvel), então a obra vem de linha de reforma/crédito com garantia. A parcela dele soma à 1ª parcela."""
    import pandas as pd

    aquisicao = preco * itbi / 100 if incluir else 0.0
    custos = aquisicao + reforma
    preco_vista = preco * (1 - desc / 100)
    rows = [{"Opção": "À vista", "Detalhe": f"desconto de {desc:g}%" if desc else "pagamento integral",
             "Entrada": preco_vista, "1ª parcela": None, "Última": None, "Total": preco_vista + custos, "CET": None,
             "Renda mín.": None, "Posse": "Imediata", "Prazo": "—", "Economia": None,
             "Alerta": f"Faltam {brl(preco_vista + custos - entrada)}" if entrada < preco_vista + custos else ""}]
    n_fin, ent_min = anos * 12, preco * (1 - cota / 100)
    ent_fin = max(entrada, ent_min)
    if ent_fin < preco:
        for _, b in banks.dropna(subset=["Banco", "Taxa a.a. (%)"]).iterrows():
            taxa = float(b["Taxa a.a. (%)"]) + tr
            for sis in ("SAC", "Price"):
                r = fin_calc(preco - ent_fin, n_fin, taxa, sis, seg_f, adm_m, tarifa, extra_aa, modo_am)
                econ, det = None, f"{taxa:.2f}% a.a. + TR · {anos} anos"
                if extra_aa > 0:  # compara com o mesmo financiamento sem a amortização extra
                    r0 = fin_calc(preco - ent_fin, n_fin, taxa, sis, seg_f, adm_m, tarifa)
                    econ = r0["total_parcelas"] - (r["total_parcelas"] + r["extras"])
                    det += f" · amort. {brl(extra_aa)}/ano ({'reduz prazo' if modo_am == 'prazo' else 'reduz parcela'})"
                primeira, total, alerta = r["primeira"], ent_fin + r["total_parcelas"] + r["extras"] + tarifa + custos, \
                    f"Entrada ajustada ao mínimo ({brl(ent_min)})" if entrada < ent_min else ""
                if reforma_fin and reforma > 0:
                    emp = reforma * cota_ref / 100
                    rr = fin_calc(emp, anos_ref * 12, taxa_ref_aa, "Price", 0.0, 0.0, 0.0)
                    primeira += rr["primeira"]
                    total += rr["total_parcelas"] - emp  # a obra já está em custos; troca o principal pelo que se paga
                    det += f" · reforma financiada {brl(emp)} ({taxa_ref_aa:g}% a.a., {anos_ref} anos: {brl(rr['primeira'])}/mês)"
                    alerta = alerta or f"CET não inclui o empréstimo da reforma; sobram {brl(reforma - emp)} da obra com recursos próprios"
                rows.append({"Opção": f"Financiamento {b['Banco']} · {sis}", "Detalhe": det,
                             "Entrada": ent_fin, "1ª parcela": primeira, "Última": r["ultima"],
                             "Total": total, "CET": r["cet"],
                             "Renda mín.": primeira / 0.30, "Posse": "Imediata",
                             "Prazo": f"{r['meses'] / 12:.1f} anos".replace(".", ","), "Economia": econ,
                             "Alerta": alerta, "obra_na_carta": bool(reforma_fin and reforma > 0)})
    no_cons = reforma if reforma_consorcio else 0.0  # parte da obra financiada pela carta
    carta = preco - entrada + no_cons
    if carta > 0:
        for _, c in cons.dropna(subset=["Administradora", "Taxa adm. (%)"]).iterrows():
            pm, fr = c.get("Prazo máx. (meses)"), c.get("Fundo reserva (%)")
            n = int(min(n_cons, pm if pd.notna(pm) and pm else n_cons))
            r = cons_calc(carta, n, float(c["Taxa adm. (%)"]), float(fr) if pd.notna(fr) else 0.0, seg_c, mes_cont)
            if r:
                rows.append({"Opção": f"Consórcio {c['Administradora']}", "Detalhe": f"adm. {c['Taxa adm. (%)']:g}% · {n} meses",
                             "Entrada": entrada, "1ª parcela": r["parcela"], "Última": r["parcela"],
                             "Total": entrada + r["total"] + custos - no_cons,
                             "CET": None if r["cet"] is None else ((1 + r["cet"] / 100) * (1 + inc_cons / 100) - 1) * 100, "Renda mín.": r["parcela"] / 0.30,
                             "Posse": f"~mês {r['mes']} (não garantido)", "Prazo": f"{n / 12:.1f} anos".replace(".", ","),
                             "Economia": None, "Alerta": "", "obra_na_carta": bool(no_cons)})
                if no_cons:
                    rows[-1]["Detalhe"] += f" · carta + reforma {brl(no_cons)}"
    if reforma_sem:  # a obra atrasa a mudança
        for r in rows:
            r["Posse"] += f" + obra ~{reforma_sem} sem."
    if reforma > 0:
        for r in rows[1:]:
            if not r["Alerta"] and not r.get("obra_na_carta"):
                r["Alerta"] = f"Reforma ({brl(reforma)}) exige caixa além da entrada"
    return rows
