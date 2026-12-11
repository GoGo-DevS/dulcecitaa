"""SEO tecnico de dulcecita.cl: datos estructurados, sitemap, robots y manifest.

Todo apunta al dominio oficial (settings.SITE_URL) aunque la visita llegue por
onrender.com: si no, Google indexa dos copias del sitio compitiendo entre si.

Los datos estructurados describen SOLO lo que la pagina muestra de verdad
(precios, productos, WhatsApp, Instagram). Un schema que promete algo que la
pagina no tiene es motivo de accion manual de Google.
"""
import json
import re

from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.http import HttpResponse, JsonResponse
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe

from .models import Producto, Promocion


def _abs(ruta):
    return settings.SITE_URL + ruta


def _telefono():
    """+56961192192 a partir del enlace de WhatsApp, o vacio."""
    numero = re.sub(r"\D", "", getattr(settings, "WHATSAPP_URL", "").split("?")[0])
    return f"+{numero}" if len(numero) >= 9 else ""


def json_ld(data):
    """Serializa para <script type="application/ld+json"> sin romper el HTML."""
    texto = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return mark_safe(texto.replace("</", "<\\/"))


def schema_negocio():
    """Bakery + WebSite, en todas las paginas."""
    negocio = {
        "@type": "Bakery",
        "@id": _abs("/#negocio"),
        "name": settings.BRAND_NAME,
        "url": _abs("/"),
        "logo": _abs(static("img/icono-512.png")),
        "image": _abs(static("img/og-dulcecita.jpg")),
        "description": ("Repostería artesanal hecha a mano: alfajores, barquillos y cuchuflís "
                        "bañados en chocolate. Venta por volumen, box personalizados y regalos "
                        "corporativos con despacho a todo Chile."),
        "priceRange": "$",
        "currenciesAccepted": "CLP",
        "paymentAccepted": "Transferencia bancaria",
        # 20-11-2026: retiro y entrega a domicilio en Maipu (Diego); el resto de
        # Chile por Paket. Sin calle: es la casa de la duena.
        "areaServed": [{"@type": "City", "name": "Maipú"}, {"@type": "Country", "name": "Chile"}],
        "address": {"@type": "PostalAddress", "addressLocality": "Maipú",
                    "addressRegion": "Región Metropolitana", "addressCountry": "CL"},
        "sameAs": [u for u in [getattr(settings, "INSTAGRAM_URL", "")] if u],
    }
    if _telefono():
        negocio["telephone"] = _telefono()
    sitio = {
        "@type": "WebSite",
        "@id": _abs("/#sitio"),
        "url": _abs("/"),
        "name": settings.BRAND_NAME,
        "inLanguage": "es-CL",
        "publisher": {"@id": _abs("/#negocio")},
    }
    return json_ld({"@context": "https://schema.org", "@graph": [negocio, sitio]})


def _oferta(producto):
    return {
        "@type": "Offer",
        "url": _abs(producto.get_absolute_url()),
        "priceCurrency": "CLP",
        # El precio del schema tiene que ser el que se COBRA. Si Google muestra
        # un precio en el resultado y la pagina cobra otro, es motivo de accion
        # manual: el precio mal publicado es el error mas caro de una tienda.
        "price": str(producto.precio_desde()),
        "availability": "https://schema.org/InStock" if producto.disponible else "https://schema.org/OutOfStock",
        # priceValidUntil: hasta cuando vale este precio. Con promocion es el
        # ultimo dia de la campana; es lo que le dice a Google que el precio
        # bajo es temporal y no el nuevo precio de lista.
        # validFrom (20-11-2026, aviso de Search Console del 17-11): el primer
        # dia de la MISMA promocion (Promocion.desde). Sale solo junto con
        # priceValidUntil: sin promocion no hay fechas que declarar y no se
        # inventa ninguna.
        **({"validFrom": promo.desde.isoformat(), "priceValidUntil": promo.hasta.isoformat()}
           if (promo := Promocion.vigente()) else {}),
        "itemCondition": "https://schema.org/NewCondition",
        "seller": {"@id": _abs("/#negocio")},
        # El minimo de ESTE producto: la torta se vende desde 1 y el schema
        # decia 10 (el minimo general), contradiciendo la ficha (03-11-2026).
        "eligibleQuantity": {"@type": "QuantitativeValue", "minValue": producto.minimo_efectivo(),
                             "unitText": "bolsita" if producto.unidades_por_pack > 1 else "unidad"},
        "shippingDetails": {
            "@type": "OfferShippingDetails",
            "shippingDestination": {"@type": "DefinedRegion", "addressCountry": "CL"},
            "deliveryTime": {
                "@type": "ShippingDeliveryTime",
                "handlingTime": {"@type": "QuantitativeValue", "minValue": 2, "maxValue": 2, "unitCode": "DAY"},
            },
        },
    }


def _descripcion(producto):
    """La descripcion del producto para el schema, nunca vacia.

    Search Console marco 5 productos "sin description" en Fichas de
    comerciantes: eran los del ItemList del catalogo, que no la declaraba.
    Si la duena deja la descripcion vacia en el panel, cae al texto de
    busqueda de la ficha (fichas_seo), que tambien describe el producto real.
    """
    from . import fichas_seo

    texto = " ".join(strip_tags(producto.descripcion or "").split())
    return texto[:500] if texto else fichas_seo.descripcion(producto)


def _marca():
    return {"@type": "Brand", "name": settings.BRAND_NAME}


def schema_producto(producto, request=None):
    imagen = producto.imagen.url if producto.imagen else static("img/sello-dulcecita.jpg")
    if not imagen.startswith("http"):
        imagen = _abs(imagen)
    data = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Product",
                "name": producto.nombre,
                "description": _descripcion(producto),
                "image": [imagen],
                "brand": _marca(),
                "category": producto.categoria.nombre if producto.categoria_id else "Repostería",
                "offers": _oferta(producto),
            },
            migas([("Catálogo", reverse("productos")), (producto.nombre, producto.get_absolute_url())]),
        ],
    }
    # Las preguntas de ESTE producto, si la duena cargo alguna. Van en el mismo
    # @graph y no en un <script> aparte: es la misma pagina describiendose.
    # Si no hay ninguna no se declara nada, porque un FAQPage que promete
    # preguntas que la pagina no muestra es motivo de accion manual de Google.
    from . import fichas_seo
    preguntas = fichas_seo.preguntas(producto)
    if preguntas:
        data["@graph"].append({
            "@type": "FAQPage",
            "@id": _abs(producto.get_absolute_url()) + "#preguntas",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": p.pregunta,
                    "acceptedAnswer": {"@type": "Answer", "text": strip_tags(p.respuesta).strip()},
                }
                for p in preguntas
            ],
        })
    return json_ld(data)


def schema_catalogo(productos):
    items = []
    for i, p in enumerate(productos, start=1):
        imagen = p.imagen.url if p.imagen else static("img/sello-dulcecita.jpg")
        items.append({
            "@type": "ListItem", "position": i,
            "item": {"@type": "Product", "name": p.nombre,
                     "url": _abs(p.get_absolute_url()),
                     "image": imagen if imagen.startswith("http") else _abs(imagen),
                     "description": _descripcion(p),
                     "brand": _marca(),
                     "offers": _oferta(p)},
        })
    return json_ld({"@context": "https://schema.org", "@graph": [
        {"@type": "ItemList", "name": f"Catálogo {settings.BRAND_NAME}", "itemListElement": items},
        migas([("Catálogo", reverse("productos"))]),
    ]})


def schema_por_mayor(productos, preguntas):
    """ItemList de las fichas, migas y las preguntas visibles de /por-mayor/ (01-12-2026).

    Sin Offer ni Product propios: el precio de cada dulce vive en SU ficha, que
    ya lo declara con Product + Offer. Repetirlo aqui seria declarar el mismo
    producto en dos paginas. El ItemList solo dice que fichas resume esta
    pagina, y el FAQPage lleva exactamente las preguntas que se ven.
    """
    from . import fichas_seo

    ruta = reverse("por_mayor")
    grafo = [
        {"@type": "ItemList", "name": f"Dulces por mayor de {settings.BRAND_NAME}",
         "itemListElement": [
             {"@type": "ListItem", "position": i, "name": fichas_seo.ancla(p),
              "url": _abs(p.get_absolute_url())}
             for i, p in enumerate(productos, start=1)]},
        migas([("Por mayor", ruta)]),
    ]
    if preguntas:
        grafo.append({
            "@type": "FAQPage",
            "@id": _abs(ruta) + "#preguntas",
            "mainEntity": [
                {"@type": "Question", "name": p.pregunta,
                 "acceptedAnswer": {"@type": "Answer", "text": strip_tags(p.respuesta).strip()}}
                for p in preguntas
            ],
        })
    return json_ld({"@context": "https://schema.org", "@graph": grafo})


def migas(tramos):
    """BreadcrumbList desde [(nombre, ruta)], siempre partiendo en Inicio."""
    todos = [("Inicio", "/")] + list(tramos)
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": nombre, "item": _abs(ruta)}
        for i, (nombre, ruta) in enumerate(todos, start=1)
    ]}


def schema_migas(*tramos):
    return json_ld({"@context": "https://schema.org", **migas(tramos)})


# --- sitemap.xml ---------------------------------------------------------

class _SitemapBase(Sitemap):
    protocol = "https"

    def get_domain(self, site=None):
        return settings.SITE_URL.split("://", 1)[-1]


class PaginasSitemap(_SitemapBase):
    changefreq = "weekly"
    # /links/ no va: es la pagina de la bio de Instagram y lleva noindex.
    PAGINAS = [("home", 1.0), ("productos", 0.9), ("por_mayor", 0.8), ("arma_tu_box", 0.8),
               ("corporativo", 0.8), ("navidad", 0.8), ("delivery", 0.6), ("contacto", 0.5)]

    def items(self):
        return [nombre for nombre, _ in self.PAGINAS]

    def location(self, item):
        return reverse(item)

    def priority(self, item):
        return dict(self.PAGINAS)[item]


class ProductosSitemap(_SitemapBase):
    changefreq = "weekly"
    priority = 0.8

    def items(self):
        return Producto.objects.filter(visible=True, variante_de__isnull=True).order_by("orden", "pk")

    def location(self, producto):
        return producto.get_absolute_url()


SITEMAPS = {"paginas": PaginasSitemap, "productos": ProductosSitemap}


def robots_txt(request):
    lineas = [
        "User-agent: *",
        "Allow: /",
        # Paginas que no deben aparecer en Google: privadas, del proceso de
        # compra (cambian con cada visita) o redirecciones de conteo.
        "Disallow: /admin/",
        "Disallow: /panel/",
        "Disallow: /carrito/",
        "Disallow: /checkout/",
        "Disallow: /pago/",
        "Disallow: /links/ir/",
        "",
        f"Sitemap: {settings.SITE_URL}/sitemap.xml",
    ]
    return HttpResponse("\n".join(lineas) + "\n", content_type="text/plain; charset=utf-8")


def manifest(request):
    """Web app manifest: icono y color al guardar el sitio en el telefono."""
    return JsonResponse({
        "name": f"{settings.BRAND_NAME} Bakery",
        "short_name": settings.BRAND_NAME,
        "start_url": "/?utm_source=pwa",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#2a4057",
        "lang": "es-CL",
        "icons": [
            {"src": static("img/icono-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("img/icono-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("img/icono-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }, json_dumps_params={"ensure_ascii": False}, content_type="application/manifest+json")

def schema_preguntas():
    """FAQPage con las preguntas cargadas en el panel, o nada.

    Las preguntas ya existian en la base (PreguntaFrecuente) y la portada ya
    las mostraba, pero no se declaraban como datos estructurados: Google no
    podia desplegarlas bajo el resultado y un asistente no tenia de donde
    citar una respuesta. La funcion existia y no se mostraba donde importa.

    Devuelve cadena vacia si no hay ninguna activa. Declarar un FAQPage sin
    preguntas visibles en la pagina es motivo de accion manual de Google.
    """
    from .models import PreguntaFrecuente
    # Solo las generales: las de un producto se declaran en SU ficha, con su
    # propio FAQPage. Declararlas aqui tambien seria la misma pregunta en dos
    # paginas, que para Google es contenido duplicado.
    activas = list(PreguntaFrecuente.objects.filter(activa=True, producto__isnull=True)[:10])
    if not activas:
        return ""
    return json_ld({
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "@id": _abs("/#preguntas"),
        "mainEntity": [
            {
                "@type": "Question",
                "name": p.pregunta,
                "acceptedAnswer": {"@type": "Answer", "text": strip_tags(p.respuesta).strip()},
            }
            for p in activas
        ],
    })
