"""Senha de acesso ao app (secret APP_PASSWORD)."""
import hmac
import time

import streamlit as st

from agente.infra import secret


def exigir_senha():
    """Para a página até a senha certa ser digitada. Sem APP_PASSWORD, o app fica aberto (devolve False)."""
    senha = secret("APP_PASSWORD")
    if not senha:
        return False
    if st.session_state.get("acesso_ok"):
        return True
    st.title("🏠 Agente Imobiliário")
    with st.form("acesso"):
        digitada = st.text_input("Senha", type="password", autocomplete="current-password")
        if st.form_submit_button("Entrar"):
            if hmac.compare_digest(digitada.strip().encode(), str(senha).encode()):
                st.session_state.acesso_ok = True
                st.rerun()
            time.sleep(2)  # atrasa quem tenta adivinhar
            st.error("Senha incorreta.")
    st.stop()
