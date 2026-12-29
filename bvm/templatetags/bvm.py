from decimal import Decimal

from django import template

from bvm import calcoli

register = template.Library()


@register.filter
def eur(value):
    """1234.5 -> '1.234,50 €'"""
    s = f"{Decimal(value or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} €"


@register.filter
def dec(value):
    """Valore per gli input number (punto decimale)."""
    return "" if value is None else f"{Decimal(value):.2f}"


@register.filter
def quota(squadra, edizione):
    return squadra.quota(edizione)


@register.filter
def campo(form, nome):
    return form[nome]


@register.filter
def conto(persona, edizione):
    return calcoli.conto(persona, edizione)
