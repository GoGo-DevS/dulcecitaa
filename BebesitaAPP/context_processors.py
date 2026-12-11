def cart_count(request):
    from .box import get_boxes, unidades
    from .views import _get_cart

    return {"cart_count": sum(_get_cart(request).values()) + unidades(get_boxes(request))}


def site_config(request):
    from django.conf import settings
    from .fichas_seo import POR_MAYOR_DESDE, minimos_propios
    from .models import Producto
    from .temporada import es_navidad, oferta_navidad

    default_og_image = getattr(settings, "DEFAULT_OG_IMAGE", "")
    # Las fichas en el pie de TODAS las paginas. Con 12 paginas en el sitio,
    # cada ficha recibia 7 enlaces internos contra 33-43 de las troncales, y
    # dos de ellas llevaban 12 dias "descubiertas, sin indexar" (19-10-2026).
    # Una sola consulta por visita; se lee desde el template, no aca.
    productos_pie = (Producto.objects.filter(visible=True, variante_de__isnull=True)
                     # minimo y unidades_por_pack: los lee el texto de cada ficha
                     # (fichas_seo.como_se_vende). Si no vinieran aqui, cada
                     # enlace del pie haria su propia consulta.
                     .only("nombre", "slug", "en_box", "minimo", "unidades_por_pack")
                     .order_by("orden", "pk"))
    if default_og_image and not default_og_image.startswith("http"):
        default_og_image_url = request.build_absolute_uri(default_og_image)
    else:
        default_og_image_url = default_og_image

    return {
        "site_brand": getattr(settings, "BRAND_NAME", "Dulcecitaa"),
        "contact_email": getattr(settings, "CONTACT_EMAIL", ""),
        "whatsapp_url": getattr(settings, "WHATSAPP_URL", ""),
        "instagram_url": getattr(settings, "INSTAGRAM_URL", ""),
        "business_hours": getattr(settings, "BUSINESS_HOURS", ""),
        "minimo_unidades": getattr(settings, "MINIMO_UNIDADES", 1),
        "despacho_horas": getattr(settings, "DESPACHO_HORAS", 48),
        # 11-12-2026: el carrito avisa si se puede pagar con tarjeta (Mercado Pago).
        "pago_con_tarjeta": bool(getattr(settings, "PAGOS_ONLINE_ACTIVOS", False)
                                 and getattr(settings, "MERCADOPAGO_ACCESS_TOKEN", "")),
        "por_mayor_desde": POR_MAYOR_DESDE,
        "productos_pie": productos_pie,
        # 15-11-2026: "cuchuflís bañados y cuchuflís rellenos, desde 30". Es una
        # funcion a proposito: la plantilla la llama solo donde dice el minimo,
        # y usa la MISMA consulta del pie (el queryset recuerda su resultado),
        # asi que no agrega ninguna.
        "minimos_propios": lambda: minimos_propios(productos_pie),
        "transferencia": _transferencia(settings),
        "default_og_image_url": default_og_image_url,
        "temporada_navidad": es_navidad(),
        # 11-11-2026: la franja de arriba anuncia la fecha limite y el pan de
        # pascua en todo el sitio; None fuera de temporada o sin oferta cargada.
        "oferta_navidad": oferta_navidad(),
    }


def _transferencia(settings):
    """Datos para transferir, o None si todavia no estan cargados."""
    datos = getattr(settings, "TRANSFERENCIA", {}) or {}
    return datos if datos.get("numero") else None


def seo(request):
    """Dominio oficial, IDs de medicion y el schema del negocio para todas las paginas."""
    from django.conf import settings
    from .models import Promocion
    from .seo import schema_negocio, schema_preguntas

    site_url = getattr(settings, "SITE_URL", "https://dulcecita.cl")
    ids = {k: getattr(settings, k, "") for k in (
        "GA4_ID", "GTM_ID", "CLARITY_ID", "META_PIXEL_ID",
        "GOOGLE_SITE_VERIFICATION", "BING_SITE_VERIFICATION")}
    # Ni el admin ni el panel interno se miden: son la duena trabajando, no clientes.
    ruta = getattr(request, "path", "")
    medir = not (ruta.startswith("/admin") or ruta.startswith("/panel"))
    return {
        "site_url": site_url,
        "canonical_url": site_url + ruta,
        "medir": medir and any(ids[k] for k in ("GA4_ID", "GTM_ID", "CLARITY_ID", "META_PIXEL_ID")),
        "promocion": Promocion.vigente(),
        "schema_negocio": schema_negocio(),
        "schema_preguntas": schema_preguntas(),
        **{k.lower(): v for k, v in ids.items()},
    }
