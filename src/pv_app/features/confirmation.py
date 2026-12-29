"""Pytanie „na pewno?” przed krokiem, którego nie da się cofnąć; wspólne dla stron i zakładek."""

import streamlit as st


def confirmed(key: str, question: str, yes: str) -> bool:
    """Pytanie z przyciskami „tak” i „Anuluj” pod kluczem ``key`` w ``st.session_state``;
    ``True`` po potwierdzeniu (klucz jest już usunięty)."""
    st.warning(question)
    confirm, cancel = st.columns(2)
    if confirm.button(yes, type="primary", key=f"{key}_yes"):
        st.session_state.pop(key, None)
        return True
    if cancel.button("Anuluj", key=f"{key}_cancel"):
        st.session_state.pop(key, None)
        st.rerun()
    return False
