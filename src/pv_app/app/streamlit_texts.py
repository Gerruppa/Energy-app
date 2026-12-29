"""Polskie napisy w miejscu angielskich tekstów wbudowanych w kontrolki Streamlita, których
nie da się ustawić parametrem: pole wgrywania plików i podpowiedź pod polem tekstowym.

Selektory pasują do wersji Streamlita z ``uv.lock``; po jej zmianie sprawdź stronę „Wgraj
pliki”. Gdy selektor przestanie pasować, wraca angielski napis, a kontrolka dalej działa.
"""

import streamlit as st

_REPLACED = {
    '[data-testid="stFileUploaderDropzone"] [data-testid="stBaseButton-secondary"] p': (
        "Wybierz pliki"
    ),
    '[data-testid="stFileUploaderDropzoneInstructions"] span': (
        "albo przeciągnij je tutaj (do 200 MB na plik)"
    ),
    '[data-testid="InputInstructions"] span': "Naciśnij Enter, aby zatwierdzić",
}

_STYLE = "".join(
    f'{selector} {{ font-size: 0 !important; }}\n{selector}::after {{ content: "{text}"; '
    "font-size: 14px; }\n"
    for selector, text in _REPLACED.items()
)

# Bez tego przeglądarka uważa stronę za angielską i proponuje jej tłumaczenie.
_PAGE_LANGUAGE = '<script>document.documentElement.lang = "pl";</script>'


def render_polish_streamlit_texts() -> None:
    st.html(f"<style>\n{_STYLE}</style>{_PAGE_LANGUAGE}", unsafe_allow_javascript=True)
