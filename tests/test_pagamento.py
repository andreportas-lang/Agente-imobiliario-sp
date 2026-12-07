"""Testes dos cálculos financeiros (valores conferidos à mão / fórmula fechada)."""
import pandas as pd
import pytest

from agente.pagamento import annualize, cons_calc, fin_calc, irr_monthly, pay_scenarios


# --- TIR e anualização --------------------------------------------------------
def test_irr_fluxo_simples():
    assert irr_monthly([(0, 100), (1, -110)]) == pytest.approx(0.10, abs=1e-9)


def test_irr_sem_custo_e_zero():
    assert irr_monthly([(0, 100), (1, -50), (2, -50)]) == 0.0


def test_annualize_juros_compostos():
    assert annualize(0.01) == pytest.approx(12.682503, abs=1e-6)


# --- Financiamento ------------------------------------------------------------
def test_price_parcela_constante_e_cet_igual_a_taxa():
    r = fin_calc(100_000, 12, 12.0, "Price", 0, 0, 0)
    pmt = 100_000 * 0.01 / (1 - 1.01 ** -12)
    assert r["primeira"] == pytest.approx(pmt, abs=1e-6)
    assert r["ultima"] == pytest.approx(pmt, abs=1e-6)
    assert r["meses"] == 12
    assert r["total_parcelas"] == pytest.approx(12 * pmt, abs=1e-4)
    assert r["juros"] == pytest.approx(12 * pmt - 100_000, abs=1e-4)
    assert r["cet"] == pytest.approx(annualize(0.01), abs=1e-6)  # sem tarifa/seguro, CET = taxa efetiva


def test_sac_amortizacao_constante():
    r = fin_calc(120_000, 12, 12.0, "SAC", 0, 0, 0)
    assert r["primeira"] == pytest.approx(10_000 + 1_200)
    assert r["ultima"] == pytest.approx(10_000 + 100)
    assert r["juros"] == pytest.approx(sum(range(100, 1_201, 100)))  # 7.800
    assert r["total_parcelas"] == pytest.approx(127_800)


def test_sac_paga_menos_juros_que_price():
    sac = fin_calc(300_000, 360, 11.0, "SAC", 0, 0, 0)
    price = fin_calc(300_000, 360, 11.0, "Price", 0, 0, 0)
    assert sac["juros"] < price["juros"]
    assert sac["primeira"] > price["primeira"]


def test_taxa_zero():
    r = fin_calc(12_000, 12, 0.0, "Price", 0, 0, 0)
    assert r["primeira"] == pytest.approx(1_000)
    assert r["juros"] == 0
    assert r["cet"] == 0


def test_seguro_taxa_adm_e_tarifa_entram_no_cet():
    base = fin_calc(100_000, 120, 12.0, "SAC", 0, 0, 0)
    cheio = fin_calc(100_000, 120, 12.0, "SAC", 0.03, 25, 2_000)
    assert cheio["primeira"] == pytest.approx(base["primeira"] + 100_000 * 0.0003 + 25)
    assert cheio["seguros"] > 0
    assert cheio["cet"] > base["cet"]


def test_amortizacao_extra_reduz_prazo():
    sem = fin_calc(200_000, 240, 12.0, "Price", 0, 0, 0)
    com = fin_calc(200_000, 240, 12.0, "Price", 0, 0, 0, extra_aa=10_000, modo="prazo")
    assert com["meses"] < sem["meses"]
    assert com["primeira"] == pytest.approx(sem["primeira"])
    assert com["juros"] < sem["juros"]
    assert com["total_parcelas"] + com["extras"] < sem["total_parcelas"]


def test_amortizacao_extra_reduz_parcela():
    sem = fin_calc(200_000, 240, 12.0, "Price", 0, 0, 0)
    com = fin_calc(200_000, 240, 12.0, "Price", 0, 0, 0, extra_aa=2_000, modo="parcela")
    assert com["meses"] == sem["meses"]
    assert com["ultima"] < sem["ultima"]
    assert com["juros"] < sem["juros"]


def test_amortizacao_extra_grande_quita_antes_mesmo_reduzindo_parcela():
    com = fin_calc(200_000, 240, 12.0, "Price", 0, 0, 0, extra_aa=10_000, modo="parcela")
    assert com["meses"] < 240


def test_saldo_quitado_por_completo():
    for sis in ("SAC", "Price"):
        r = fin_calc(150_000, 180, 10.0, sis, 0, 0, 0, extra_aa=5_000)
        amortizado = r["total_parcelas"] + r["extras"] - r["juros"]
        assert amortizado == pytest.approx(150_000, abs=0.01)


# --- Consórcio ----------------------------------------------------------------
def test_consorcio_parcela_e_total():
    r = cons_calc(100_000, 100, 20.0, 2.0, 0, 12)
    assert r["parcela"] == pytest.approx(1_220)
    assert r["total"] == pytest.approx(122_000)
    assert r["adm"] == pytest.approx(20_000)
    assert r["fr"] == pytest.approx(2_000)
    assert r["cet"] > 0


def test_consorcio_cet_sobe_com_a_contemplacao_ate_onde_existe():
    cets = [cons_calc(100_000, 200, 20.0, 2.0, 0, m)["cet"] for m in (1, 12, 24, 36, 48, 60)]
    assert cets == sorted(cets) and cets[0] > 0


def test_consorcio_contemplado_tarde_nao_tem_cet():
    # Antes da divisão em módulos devolvia 0,0%, e o app apontava esse consórcio como "Menor CET".
    assert irr_monthly([(t, -1_220) for t in range(1, 101)] + [(60, 100_000)]) is None
    assert cons_calc(100_000, 120, 20.0, 2.0, 0, 48)["cet"] is None


def test_cenarios_consorcio_sem_cet_vira_none():
    kw = {**KW, "mes_cont": 60, "cons": CONS}
    assert pay_scenarios(500_000, 100_000, **kw)[-1]["CET"] is None


def test_consorcio_entradas_invalidas():
    assert cons_calc(0, 100, 20, 2, 0, 10) is None
    assert cons_calc(100_000, 1, 20, 2, 0, 10) is None
    assert cons_calc(100_000, 100, 20, 2, 0, 500)["mes"] == 99  # mês limitado ao prazo - 1
    assert cons_calc(100_000, 100, 20, 2, 0, 0)["mes"] == 1


# --- Comparativo ---------------------------------------------------------------
BANKS = pd.DataFrame([{"Banco": "A", "Taxa a.a. (%)": 10.0}, {"Banco": "B", "Taxa a.a. (%)": 12.0}])
CONS = pd.DataFrame([{"Administradora": "X", "Taxa adm. (%)": 18.0, "Prazo máx. (meses)": 120, "Fundo reserva (%)": 2.0}])
KW = dict(banks=BANKS, cons=CONS, anos=30, n_cons=200, mes_cont=60, cota=80, itbi=3.0, desc=5.0, seg_f=0.0,
          tarifa=0.0, adm_m=0.0, tr=0.0, seg_c=0.0, incluir=True)


def test_cenarios_linhas_e_a_vista():
    rows = pay_scenarios(500_000, 100_000, **KW)
    assert [r["Opção"] for r in rows] == ["À vista", "Financiamento A · SAC", "Financiamento A · Price",
                                          "Financiamento B · SAC", "Financiamento B · Price", "Consórcio X"]
    vista = rows[0]
    assert vista["Entrada"] == pytest.approx(475_000)  # 5% de desconto
    assert vista["Total"] == pytest.approx(475_000 + 15_000)  # + ITBI 3% sobre o preço cheio
    assert vista["Alerta"].startswith("Faltam")


def test_cenarios_entrada_ajustada_ao_minimo_da_cota():
    rows = pay_scenarios(500_000, 50_000, **KW)
    fin = rows[1]
    assert fin["Entrada"] == pytest.approx(100_000)  # cota de 80% → entrada mínima de 20%
    assert "Entrada ajustada" in fin["Alerta"]
    assert fin["Renda mín."] == pytest.approx(fin["1ª parcela"] / 0.30)


def test_cenarios_consorcio_respeita_prazo_maximo():
    cons = pay_scenarios(500_000, 100_000, **KW)[-1]
    assert "120 meses" in cons["Detalhe"]
    assert cons["1ª parcela"] == pytest.approx(400_000 * 1.20 / 120)


def test_cenarios_sem_financiamento_quando_entrada_cobre_preco():
    rows = pay_scenarios(300_000, 300_000, **KW)
    assert [r["Opção"] for r in rows] == ["À vista"]
    assert rows[0]["Alerta"] == ""


def test_cenarios_economia_da_amortizacao_extra():
    rows = pay_scenarios(500_000, 100_000, **{**KW, "extra_aa": 20_000})
    assert all(r["Economia"] > 0 for r in rows if r["Opção"].startswith("Financiamento"))


# --- reforma no comparativo ---------------------------------------------------------
def test_cenarios_reforma_entra_no_total_e_na_posse():
    base = pay_scenarios(500_000, 100_000, **KW)
    com = pay_scenarios(500_000, 100_000, **{**KW, "reforma": 80_000, "reforma_sem": 10})
    assert len(com) == len(base)
    for b, c in zip(base, com):
        assert c["Total"] == pytest.approx(b["Total"] + 80_000)
        assert c["Posse"].endswith("+ obra ~10 sem.")
    for b, c in zip(base[1:], com[1:]):  # sem outro alerta, avisa que a obra exige caixa além da entrada
        assert c["Alerta"] == (b["Alerta"] or "Reforma (R$ 80.000) exige caixa além da entrada")
    assert "Faltam" in com[0]["Alerta"]  # à vista: a reforma aumenta o que falta


def test_cenarios_reforma_com_pacote_do_modulo():
    from agente import reforma as rf
    medio = next(p for p in rf.packages(70, "Médio") if p["chave"] == "medio")
    rows = pay_scenarios(500_000, 100_000, **{**KW, "reforma": medio["total"], "reforma_sem": medio["semanas"]})
    assert rows[0]["Total"] == pytest.approx(475_000 + 500_000 * KW["itbi"] / 100 * KW["incluir"] + medio["total"])


def test_reforma_na_carta_do_consorcio():
    base = pay_scenarios(500_000, 100_000, **KW)
    ref = pay_scenarios(500_000, 100_000, **{**KW, "reforma": 80_000, "reforma_sem": 10})
    car = pay_scenarios(500_000, 100_000, **{**KW, "reforma": 80_000, "reforma_sem": 10, "reforma_consorcio": True})
    for b, r, c in zip(base, ref, car):
        if b["Opção"].startswith("Consórcio"):
            assert c["1ª parcela"] > b["1ª parcela"]            # a carta é maior
            assert c["Total"] > b["Total"] + 80_000             # reforma paga taxa de adm. e fundo de reserva
            assert c["Total"] < r["Total"] + 80_000 * 0.5       # mas não é somada de novo como dinheiro próprio
            assert "carta + reforma" in c["Detalhe"] and c["Alerta"] == b["Alerta"]
        else:  # à vista e financiamento não mudam
            assert c["Total"] == pytest.approx(r["Total"])


def test_reforma_financiada_nas_linhas_de_financiamento():
    ref = pay_scenarios(500_000, 100_000, **{**KW, "reforma": 80_000, "reforma_sem": 10})
    fin = pay_scenarios(500_000, 100_000, **{**KW, "reforma": 80_000, "reforma_sem": 10, "reforma_fin": True,
                                             "taxa_ref_aa": 18.0, "anos_ref": 10, "cota_ref": 80.0})
    n = 0
    for r, f in zip(ref, fin):
        if r["Opção"].startswith("Financiamento"):
            n += 1
            assert f["1ª parcela"] > r["1ª parcela"]               # soma a parcela do empréstimo da obra
            assert f["Total"] > r["Total"]                         # juros sobre 64 mil por 10 anos
            assert f["Total"] < r["Total"] + 64_000 * 2            # mas só sobre a parte financiada
            assert "reforma financiada R$ 64.000" in f["Detalhe"]
            assert f["Renda mín."] == pytest.approx(f["1ª parcela"] / 0.30)
        else:
            assert f["Total"] == pytest.approx(r["Total"])         # à vista e consórcio não mudam
    assert n > 0
