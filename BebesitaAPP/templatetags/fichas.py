"""Textos de busqueda de las fichas, disponibles en las plantillas."""
import re

from django import template
from django.urls import reverse
from django.utils.html import conditional_escape
from django.utils.safestring import mark_safe

from .. import fichas_seo

register = template.Library()

_POR_MAYOR = re.compile(r"\b(por mayor)\b", re.IGNORECASE)


@register.filter
def ancla(producto):
    """{{ p|ancla }} -> "Cuchuflís bañados en chocolate" (o el nombre si no tiene ficha)."""
    return fichas_seo.ancla(producto)


@register.filter
def enlazar_por_mayor(texto):
    """La primera "por mayor" del parrafo pasa a enlazar a /por-mayor/ (01-12-2026).

    Las fichas de alfajores, barquillos y cuchuflis ya decian "por mayor" en su
    texto, y Google las mostraba por separado para esa busqueda sin que
    ninguna la ganara. El texto queda IGUAL (lo que hoy posiciona no se toca):
    solo esa frase se vuelve enlace a la pagina que responde la compra por
    mayor. El resto del parrafo se escapa como cualquier variable.
    """
    seguro = conditional_escape(texto)
    url = reverse("por_mayor")
    return mark_safe(_POR_MAYOR.sub(lambda m: f'<a href="{url}">{m.group(1)}</a>', seguro, count=1))
