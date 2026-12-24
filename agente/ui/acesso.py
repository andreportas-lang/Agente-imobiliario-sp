"""Senha de acesso ao app (secret APP_PASSWORD)."""
import hmac
import time

import streamlit as st

from agente.infra import secret
from agente.ui.marca import MARCA, logo_html


def liberado():
    """True se não há senha configurada ou se ela já foi digitada nesta sessão."""
    return not secret("APP_PASSWORD") or bool(st.session_state.get("acesso_ok"))


def exigir_senha():
    """Para a página até a senha certa ser digitada. Sem APP_PASSWORD, o app fica aberto (devolve False)."""
    senha = secret("APP_PASSWORD")
    if not senha:
        return False
    if st.session_state.get("acesso_ok"):
        return True
    with st.container(key="acesso"):
        st.markdown(logo_html(MARCA, "logo-acesso"), unsafe_allow_html=True)
        with st.form("acesso_form"):
            digitada = st.text_input("Senha", type="password", autocomplete="current-password")
            if st.form_submit_button("Entrar", type="primary", width="stretch"):
                if hmac.compare_digest(digitada.strip().encode(), str(senha).encode()):
                    st.session_state.acesso_ok = True
                    st.rerun()
                time.sleep(2)  # atrasa quem tenta adivinhar
                st.error("Senha incorreta.")
    st.stop()
