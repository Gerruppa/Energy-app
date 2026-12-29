"""Styl druku (Ctrl+P) wspólny dla stron do druku: widoku Faktury i Podsumowania roku.

Chowa pasek boczny, nagłówek Streamlita i kontener nawigacji strony, drukuje A4 w czerni
i bieli. Strona dokłada własne reguły (np. podział strony) w ``extra``.
"""

HOME_BUTTON_KEY = "home-nav"
"""Klucz ``st.container`` z przyciskiem powrotu do widoku głównego (``app/home_button.py``)."""


def print_style(navigation_key: str, extra: str = "") -> str:
    """``<style>`` do ``st.html``; ``navigation_key`` to klucz ``st.container`` z przyciskami."""
    return f"""
<style>
@media print {{
  @page {{ size: A4; margin: 10mm 12mm; }}
  html {{ font-size: 10px; }}
  [data-testid="stSidebar"], [data-testid="stHeader"], [data-testid="stToolbar"],
  [data-testid="stDecoration"], [data-testid="stTooltipIcon"], .st-key-{navigation_key},
  .st-key-{HOME_BUTTON_KEY} {{
    display: none !important;
  }}
  [data-testid="stMainBlockContainer"] {{ padding: 0 !important; max-width: none !important; }}
  .stApp, .stApp * {{
    color: #000 !important; background: transparent !important; box-shadow: none !important;
  }}
  .stApp table {{ font-size: 9px; }}
  .stApp th, .stApp td {{ padding: 1px 4px !important; border-color: #888 !important; }}
  .stApp [data-testid="stMetricValue"] {{ font-size: 14px !important; }}
  .stApp [data-testid="stCaptionContainer"] {{ font-size: 8px !important; }}
  .stApp h1 {{ font-size: 18px !important; padding: 0 0 2px !important; }}
  .stApp h3 {{ font-size: 12px !important; padding: 4px 0 0 !important; }}
  .stApp [data-testid="stVerticalBlock"] {{ gap: 3px !important; }}
  .stApp table, .stApp [data-testid="stMetric"] {{ break-inside: avoid; }}
  .stApp h3 {{ break-after: avoid; }}
{extra}}}
</style>
"""
