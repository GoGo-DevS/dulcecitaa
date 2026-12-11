"""/por-mayor/ (tanda SEO semanal del 01-12-2026).

"Por mayor" estaba repartido en cuatro fichas y el catalogo, y ninguna pagina
lo ganaba: 13 impresiones y 0 clics en 28 dias para "cuchuflis por mayor",
"alfajores artesanales por mayor", "barquillos rellenos al por mayor" y
"cuchufli por mayor" (Search Console). La pagina nueva responde la pregunta
de quien compra cantidad, con lo que el sitio YA publica:

- el minimo sale de fichas_seo.POR_MAYOR_DESDE (y de por_mayor_desde para los
  cuchuflis, que se venden desde 30), nunca escrito a mano;
- cada precio de la pagina es uno de la base (el mismo del carrito);
- nada de descuento por cantidad, IVA ni factura: la duena no lo confirmo.

Las fichas, /corporativo/ y el pie enlazan a la pagina sin cambiar su texto.
Sobre c70da13 (antes del cambio) estas pruebas fallan: /por-mayor/ da 404.
"""
import re
from unittest import mock

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from gestion import seo_panel

from . import fichas_seo
from .tests_tanda_0311 import _Catalogo, _crear, _cuerpo, _ld, _meta, _title

URL = "https://dulcecita.cl/por-mayor/"
TITULO = "Cuchuflís y alfajores por mayor en Santiago | Dulcecita"
H1 = "Cuchuflís, alfajores y barquillos artesanales por mayor"
# En el orden de la pagina: desde el 11-12-2026 los cuchuflis van primero (tests_seo_1112).
FICHAS_POR_MAYOR = ("cuchuflis-banados", "cuchuflis-rellenos", "barquillos-rellenos-banados-en-chocolate",
                    "alfajores")


@override_settings(MINIMO_UNIDADES=10, DESPACHO_HORAS=48, BRAND_NAME="Dulcecita", SITE_URL="https://dulcecita.cl",
                   WHATSAPP_URL="https://wa.me/56900000000")
class PorMayorTests(_Catalogo):
    def setUp(self):
        super().setUp()
        # Como estan en produccion desde el 15-11: los cuchuflis por unidad, desde 30.
        for p, precio in ((self.banados, 350), (self.rellenos, 300)):
            p.unidades_por_pack, p.minimo, p.precio = 1, 30, precio
            p.save()

    def _html(self, ruta="/por-mayor/"):
        respuesta = self.client.get(ruta)
        self.assertEqual(respuesta.status_code, 200, ruta)
        return respuesta.content.decode()

    # -- lo que Google lee ------------------------------------------------
    def test_responde_200_con_title_h1_y_meta_de_la_busqueda_dentro_del_largo(self):
        html = self._html()
        self.assertEqual(_title(html), TITULO)
        self.assertLessEqual(len(_title(html)), fichas_seo.TITULO_MAX)
        self.assertEqual(re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S), [H1])
        meta = _meta(html)
        self.assertLessEqual(len(meta), fichas_seo.DESCRIPCION_MAX)
        for dato in ("por mayor", "desde 20 unidades", "precio del catálogo", "Santiago", "todo Chile"):
            self.assertIn(dato, meta)
        self.assertNotIn("{% comment", html)

    def test_canonica_propia_indexable_y_sin_avisos_del_panel_seo(self):
        html = self._html()
        self.assertIn(f'<link rel="canonical" href="{URL}">', html)
        self.assertIn('<meta name="robots" content="index, follow', html)
        # El mismo control que ve la duena en /panel/web/seo/: lista vacia = esta lista.
        self.assertEqual(seo_panel.revisar_pagina(seo_panel.leer(html), URL), [])

    def test_esta_en_el_sitemap(self):
        sitemap = self.client.get("/sitemap.xml").content.decode()
        self.assertIn(f"<loc>{URL}</loc>", sitemap)

    # -- lo que dice ---------------------------------------------------------
    def test_el_minimo_sale_de_por_mayor_desde_y_no_esta_escrito_a_mano(self):
        with mock.patch.object(fichas_seo, "POR_MAYOR_DESDE", 25):
            html = self._html()
        cuerpo = _cuerpo(html)
        self.assertIn("Desde 25 unidades por producto", cuerpo)
        self.assertIn("desde 25 unidades", _meta(html))
        self.assertNotIn("20 unidades", cuerpo)

    def test_los_cuchuflis_dicen_desde_30_como_su_minimo_de_venta(self):
        cuerpo = _cuerpo(self._html())
        self.assertIn("Desde 20 unidades por producto (cuchuflís bañados y cuchuflís rellenos, desde 30)", cuerpo)
        self.assertIn("Por mayor, desde 30 unidades.", cuerpo)
        self.assertIn("Por mayor, desde 20 unidades.", cuerpo)

    def test_lista_los_dulces_del_box_con_el_precio_de_la_base(self):
        cuerpo = _cuerpo(self._html())
        tarjetas = cuerpo.split('id="precios"', 1)[1].split("</section>", 1)[0]
        for slug in FICHAS_POR_MAYOR:
            self.assertIn(f'href="/productos/{slug}/"', tarjetas, slug)
        # La torta se vende por torta: no va.
        self.assertNotIn("torta-de-cuchuflis", tarjetas)
        self.assertIn("$1.290 por unidad. Por mayor, desde 20 unidades.", tarjetas)
        self.assertIn("$350 por unidad. Por mayor, desde 30 unidades.", tarjetas)
        # Si la duena cambia el precio en el panel, la pagina cambia sola.
        self.alfajores.precio = 1690
        self.alfajores.save()
        self.assertIn("$1.690 por unidad", _cuerpo(self._html()))

    def test_no_lista_productos_ocultos_agotados_ni_fuera_del_box(self):
        oculto = _crear("Galletas secretas", 900, orden=6)
        oculto.visible = False
        oculto.save()
        agotado = _crear("Merenguitos", 800, orden=7, disponible=False)
        pan = _crear("Pan de pascua", 8590, orden=8, minimo=1, en_box=False)
        cuerpo = _cuerpo(self._html())
        for p in (oculto, agotado, pan):
            self.assertNotIn(f'href="/productos/{p.slug}/"', cuerpo, p.nombre)

    def test_cada_precio_de_la_pagina_es_uno_de_la_base(self):
        """Ningun monto inventado: cada "$N" del contenido es el precio de un dulce listado."""
        cuerpo = _cuerpo(self._html())
        de_la_base = {fichas_seo._pesos(p.precio_desde())
                      for p in (self.barquillos, self.alfajores, self.banados, self.rellenos)}
        montos = set(re.findall(r"\$([\d.]+)", cuerpo))
        self.assertTrue(montos)
        self.assertLessEqual(montos, de_la_base)

    def test_lo_que_la_duena_no_confirmo_no_se_publica(self):
        # 01-12-2026, Tamara por WhatsApp: por mayor AL PRECIO DEL CATALOGO, sin descuento.
        # La pagina no dice "descuento" ni "precio especial", ni siquiera para negarlo.
        cuerpo = _cuerpo(self._html()).lower()
        for invento in ("descuento", "precio especial", "iva", "factura", "precio mayorista", "rebaja",
                        "envío gratis", "días hábiles", "revender", "reventa"):
            self.assertIsNone(re.search(rf"\b{invento}\b", cuerpo), invento)

    def test_dice_como_se_paga_y_como_llega_con_lo_ya_publicado(self):
        cuerpo = _cuerpo(self._html())
        for dato in ("Por transferencia", "Emitimos boleta", "Maipú", "Paket", "por WhatsApp",
                     "48 horas después del pago", "su propio plazo de producción",
                     "El mismo precio por unidad del catálogo"):
            self.assertIn(dato, cuerpo, dato)

    def test_enlaza_al_catalogo_al_box_y_a_venta_corporativa(self):
        cuerpo = _cuerpo(self._html())
        for ruta in ("/productos/", "/arma-tu-box/", "/corporativo/"):
            self.assertIn(f'href="{ruta}"', cuerpo, ruta)

    def test_boton_de_whatsapp_con_mensaje_y_medido_como_click_whatsapp(self):
        with self.settings(GA4_ID="G-PRUEBA"):
            html = self._html()
        self.assertIn("https://wa.me/56900000000?text=Hola+Dulcecita%2C+quiero+hacer+un+pedido+por+mayor.", html)
        # medicion.js manda click_whatsapp por cada enlace a wa.me (un escuchador en el documento).
        self.assertIn("/static/js/medicion.js", html)

    # -- datos estructurados -------------------------------------------------
    def test_schema_itemlist_de_las_fichas_migas_y_faq_igual_a_lo_visible(self):
        html = self._html()
        nodos = _ld(html)
        tipos = [n.get("@type") for n in nodos]
        self.assertIn("ItemList", tipos)
        self.assertIn("BreadcrumbList", tipos)
        # El precio vive en cada ficha: esta pagina no declara productos ni ofertas propias.
        self.assertNotIn("Product", tipos)
        self.assertNotIn('"Offer"', html.split("</head>", 1)[0])
        lista = next(n for n in nodos if n["@type"] == "ItemList")
        self.assertEqual([i["url"] for i in lista["itemListElement"]],
                         [f"https://dulcecita.cl/productos/{s}/" for s in FICHAS_POR_MAYOR])
        migas = next(n for n in nodos if n["@type"] == "BreadcrumbList")
        self.assertEqual([m["item"] for m in migas["itemListElement"]], ["https://dulcecita.cl/", URL])
        faq = next(n for n in nodos if n["@type"] == "FAQPage")
        visibles = re.findall(r"<h3>(.*?)</h3>", _cuerpo(html))
        self.assertEqual([q["name"] for q in faq["mainEntity"]], visibles)
        self.assertNotIn("¿Hay descuento por cantidad?", visibles)

    def test_no_agrega_una_consulta_por_producto(self):
        with CaptureQueriesContext(connection) as antes:
            self._html()
        for i in range(3):
            _crear(f"Dulce {i}", 1000 + i, orden=10 + i)
        with CaptureQueriesContext(connection) as despues:
            self._html()
        self.assertEqual(len(despues.captured_queries), len(antes.captured_queries))

    # -- los enlaces hacia la pagina -----------------------------------------
    def test_las_cuatro_fichas_enlazan_su_frase_por_mayor_sin_cambiar_el_texto(self):
        for slug in FICHAS_POR_MAYOR:
            html = self._html(f"/productos/{slug}/")
            parrafos = html.split("Sobre este producto", 1)[1].split("También te puede gustar", 1)[0]
            self.assertRegex(parrafos, r'<a href="/por-mayor/">[Pp]or mayor</a>', slug)
            self.assertEqual(parrafos.count('href="/por-mayor/"'), 1, slug)
            texto = re.sub(r"<[^>]+>", "", parrafos)
            self.assertIn("por mayor", texto.lower(), slug)
        alfajores = re.sub(r"<[^>]+>", "", self._html("/productos/alfajores/"))
        self.assertIn("por mayor, desde 20 unidades.", alfajores)

    def test_la_torta_no_enlaza_por_mayor_desde_su_texto(self):
        html = self._html("/productos/torta-de-cuchuflis/")
        self.assertNotIn('href="/por-mayor/"', _cuerpo(html))

    def test_corporativo_y_el_pie_enlazan_a_por_mayor(self):
        self.assertIn('href="/por-mayor/"', _cuerpo(self._html("/corporativo/")))
        for ruta in ("/", "/productos/", "/navidad/", "/productos/alfajores/"):
            pie = self._html(ruta).split("<footer", 1)[1]
            self.assertIn('<a href="/por-mayor/" class="footer-link">Por mayor</a>', pie, ruta)

    def test_el_filtro_escapa_el_resto_del_parrafo(self):
        from .templatetags.fichas import enlazar_por_mayor
        self.assertEqual(enlazar_por_mayor("<b>x</b> se venden por mayor y por mayor"),
                         '&lt;b&gt;x&lt;/b&gt; se venden <a href="/por-mayor/">por mayor</a> y por mayor')
        self.assertEqual(enlazar_por_mayor("Sin la frase."), "Sin la frase.")


@override_settings(MINIMO_UNIDADES=10, DESPACHO_HORAS=48, BRAND_NAME="Dulcecita", SITE_URL="https://dulcecita.cl")
class UnaSolaUrlParaPorMayorTests(_Catalogo):
    """Una URL por intencion: "por mayor" en el title y el H1 solo en /por-mayor/.

    Desde el 02-11 el catalogo se titulaba "Alfajores y cuchuflis por mayor en
    Santiago". Con /por-mayor/ eso eran dos paginas con el mismo title para la
    misma busqueda. El catalogo pasa a "Catalogo de alfajores, barquillos y
    cuchuflis" y enlaza a /por-mayor/. Sobre 97b571e esta clase falla.
    """

    def _rutas_del_sitemap(self):
        from django.urls import reverse

        from .seo import PaginasSitemap, ProductosSitemap
        return ([reverse(n) for n in PaginasSitemap().items()]
                + [p.get_absolute_url() for p in ProductosSitemap().items()])

    def test_solo_por_mayor_dice_por_mayor_en_su_title_y_su_h1(self):
        con_title, con_h1 = [], []
        for ruta in self._rutas_del_sitemap():
            html = self.client.get(ruta).content.decode()
            if "por mayor" in _title(html).lower():
                con_title.append(ruta)
            if any("por mayor" in h.lower() for h in re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S)):
                con_h1.append(ruta)
        self.assertEqual(con_title, ["/por-mayor/"])
        self.assertEqual(con_h1, ["/por-mayor/"])

    def test_el_catalogo_enlaza_a_por_mayor_desde_como_comprar(self):
        cuerpo = _cuerpo(self.client.get("/productos/").content.decode())
        bloque = cuerpo.split("<h2>Cómo comprar</h2>", 1)[1].split("</section>", 1)[0]
        self.assertIn('<a href="/por-mayor/">Por mayor</a>', bloque)
