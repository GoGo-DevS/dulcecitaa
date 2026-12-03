"""Tanda SEO semanal del 03-12-2026: Navidad vende por el pan de pascua y por las fichas.

Search Console (04-11 a 01-12, ver GoGoCRM/docs/seo-semanal/2026-12-03/dulcecita.md):

1. La ficha del pan de pascua es la pagina con mejor clic del sitio (7 clics en 47
   impresiones, posicion media 3,1, todas en la ultima semana) y tenia UNA sola
   pregunta, ningun enlace a /navidad/ y un enlace "Despacho a todo Chile" que el
   pan no tiene confirmado. Ahora responde las preguntas de quien lo compra con lo
   que la duena ya confirmo (medio kilo, Maipu y otras comunas por WhatsApp, pedidos
   hasta el 20-12, carrito o WhatsApp y transferencia), enlaza a /navidad/ y, en
   temporada, sale primero en "Tambien te puede gustar" de las otras fichas.
2. "cuchuflis navideños", "cuchufli navidad" y "barquillos navidad" (16 impresiones en
   las fichas, posicion media 4 a 6,3, 0 clics) caen en las FICHAS, que no decian nada
   de Navidad.
   En temporada, las 4 fichas del box llevan un parrafo que manda al box navideño
   de /navidad/. Ninguna ficha lleva "Navidad" en el title ni en el H1: esa busqueda
   es de /navidad/.

Sobre 41609e8 (origin/main antes del cambio) estas pruebas fallan.
"""
import datetime as dt
import re
import shutil
import tempfile
from unittest.mock import patch

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from .models import Producto
from .tests_tanda_0311 import _Catalogo, _crear, _cuerpo, _ld, _meta, _title

ABIERTO = dt.date(2026, 12, 3)      # temporada, pedidos de Navidad abiertos
CERRADO = dt.date(2026, 12, 22)     # temporada, pedidos de Navidad cerrados (hasta el 20-12)
FUERA = dt.date(2026, 10, 15)       # fuera de temporada: sin oferta de Navidad

FICHAS_BOX = {
    "barquillos-rellenos-banados-en-chocolate": "¿Barquillos para Navidad?",
    "alfajores": "¿Alfajores para Navidad?",
    "cuchuflis-banados": "¿Cuchuflís para Navidad?",
    "cuchuflis-rellenos": "¿Cuchuflís para Navidad?",
}
PAN = "/productos/pan-de-pascua/"


def _sobre(html):
    """La tarjeta "Sobre este producto" (parrafos y enlaces), sin relacionados ni preguntas."""
    return html.split("Sobre este producto", 1)[1].split("También te puede gustar", 1)[0]


def _relacionados(html):
    bloque = html.split("También te puede gustar", 1)[1].split("Ver todo el catálogo", 1)[0]
    return re.findall(r'<a class="dr-tile" href="([^"]+)"', bloque)


def _preguntas_visibles(html):
    bloque = html.split("Lo que más nos preguntan", 1)[1]
    return re.findall(r"<h3>(.*?)</h3>", bloque, re.S)


def _faq_nombres(html):
    return [q["name"] for n in _ld(html) if n.get("@type") == "FAQPage" for q in n["mainEntity"]]


def _faq(html):
    return {q["name"]: q["acceptedAnswer"]["text"]
            for n in _ld(html) if n.get("@type") == "FAQPage" for q in n["mainEntity"]}


@override_settings(MINIMO_UNIDADES=10, DESPACHO_HORAS=48, BRAND_NAME="Dulcecita",
                   SITE_URL="https://dulcecita.cl", WHATSAPP_URL="https://wa.me/56900000000")
class _ConPan(_Catalogo):
    def setUp(self):
        self._media = tempfile.mkdtemp(prefix="dulcecita-0312-")
        self._ajuste = override_settings(MEDIA_ROOT=self._media)
        self._ajuste.enable()
        super().setUp()
        # Como estan en produccion: cuchuflis por unidad desde 30, el pan al final del catalogo.
        for p, precio in ((self.banados, 350), (self.rellenos, 300)):
            p.unidades_por_pack, p.minimo, p.precio = 1, 30, precio
            p.save()
        self.pan = _crear("Pan de pascua", 8590, orden=8, minimo=1, en_box=False)

    def tearDown(self):
        self._ajuste.disable()
        shutil.rmtree(self._media, ignore_errors=True)

    def _html(self, ruta):
        respuesta = self.client.get(ruta)
        self.assertEqual(respuesta.status_code, 200, ruta)
        return respuesta.content.decode()


# --- 1. la ficha del pan de pascua --------------------------------------------

class PanDePascuaResponde(_ConPan):

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_responde_las_preguntas_de_compra_con_lo_confirmado(self, _):
        html = self._html(PAN)
        faq = _faq(html)
        self.assertEqual(faq["¿Cuánto vale el pan de pascua?"], "$8.590 por unidad.")
        self.assertEqual(faq["¿De qué tamaño es el pan de pascua?"], "Viene en un solo formato, de medio kilo.")
        self.assertEqual(faq["¿Llevan el pan de pascua a domicilio?"],
                         "Sí, en Maipú: lo retiras o te lo llevamos a tu casa. A otras comunas coordinamos "
                         "la entrega por WhatsApp y te cotizamos el envío según dónde estés.")
        self.assertEqual(faq["¿Hasta cuándo puedo encargarlo para Navidad?"],
                         "Recibimos pedidos de Navidad hasta el 20 de diciembre.")
        self.assertEqual(faq["¿Cómo lo compro?"],
                         "Lo agregas al carrito aquí mismo y pagas por transferencia, o lo encargas por WhatsApp.")

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_el_faqpage_declara_exactamente_las_preguntas_visibles(self, _):
        html = self._html(PAN)
        visibles = _preguntas_visibles(html)
        self.assertEqual(len(visibles), 5)
        self.assertEqual(visibles, _faq_nombres(html))

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_no_publica_lo_que_la_duena_no_confirmo_para_el_pan(self, _):
        # El texto a la vista (sin etiquetas: data-descuento="0" es un atributo, no una promesa).
        texto = re.sub(r"<[^>]+>", " ", _cuerpo(self._html(PAN)))
        for ajeno in ("aproximadamente un mes", "Paket", "regiones", "personaliz", "por mayor", "descuento",
                      "Despacho a todo Chile", "precio especial"):
            self.assertNotIn(ajeno, texto, ajeno)

    @patch("django.utils.timezone.localdate", return_value=CERRADO)
    def test_con_los_pedidos_cerrados_no_promete_la_fecha(self, _):
        faq = _faq(self._html(PAN))
        self.assertEqual(faq["¿Hasta cuándo puedo encargarlo para Navidad?"],
                         "Los pedidos de Navidad cerraron el 20 de diciembre.")
        self.assertNotIn("Recibimos pedidos", " ".join(faq.values()))

    @patch("django.utils.timezone.localdate", return_value=FUERA)
    def test_fuera_de_temporada_no_dice_formato_ni_fechas(self, _):
        faq = _faq(self._html(PAN))
        self.assertNotIn("¿De qué tamaño es el pan de pascua?", faq)
        self.assertNotIn("¿Hasta cuándo puedo encargarlo para Navidad?", faq)
        self.assertIn("¿Llevan el pan de pascua a domicilio?", faq)

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_la_ficha_enlaza_a_navidad_y_ya_no_promete_despacho_a_todo_chile(self, _):
        sobre = _sobre(self._html(PAN))
        self.assertIn('<a href="/navidad/">Regalos de Navidad</a>', sobre)
        self.assertIn('<a href="/delivery/">Delivery y retiro</a>', sobre)
        self.assertNotIn("Despacho a todo Chile", sobre)
        self.assertNotIn("Arma tu box", sobre)  # el pan no va en el box

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_title_h1_y_meta_del_pan_no_cambian(self, _):
        # La ficha con mejor clic del sitio: la tanda le suma respuestas, no le toca lo que ya funciona.
        html = self._html(PAN)
        self.assertEqual(_title(html), "Pan de pascua artesanal en Maipú desde $8.590 | Dulcecita")
        self.assertEqual(re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S), ["Pan de pascua artesanal en Maipú"])
        self.assertEqual(_meta(html), "Pan de pascua artesanal de medio kilo a $8.590. Retiro y entrega a "
                                      "domicilio en Maipú; a otras comunas lo coordinamos por WhatsApp.")


class PanPrimeroEnRelacionados(_ConPan):

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_en_temporada_el_pan_va_primero_en_las_otras_fichas(self, _):
        for slug in list(FICHAS_BOX) + ["torta-de-cuchuflis"]:
            tiles = _relacionados(self._html(f"/productos/{slug}/"))
            self.assertEqual(tiles[0], PAN, slug)
            self.assertEqual(len(tiles), 4, slug)
            self.assertNotIn(f"/productos/{slug}/", tiles, slug)

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_la_ficha_del_pan_no_se_recomienda_a_si_misma(self, _):
        tiles = _relacionados(self._html(PAN))
        self.assertNotIn(PAN, tiles)
        self.assertEqual(len(tiles), 4)

    @patch("django.utils.timezone.localdate", return_value=FUERA)
    def test_fuera_de_temporada_vuelve_el_orden_del_catalogo(self, _):
        tiles = _relacionados(self._html("/productos/alfajores/"))
        self.assertEqual(tiles, ["/productos/barquillos-rellenos-banados-en-chocolate/",
                                 "/productos/cuchuflis-banados/", "/productos/cuchuflis-rellenos/",
                                 "/productos/torta-de-cuchuflis/"])

    @patch("django.utils.timezone.localdate", return_value=CERRADO)
    def test_con_los_pedidos_de_navidad_cerrados_el_pan_deja_de_ir_primero(self, _):
        self.assertNotEqual(_relacionados(self._html("/productos/alfajores/"))[0], PAN)

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_un_pan_oculto_no_se_recomienda(self, _):
        Producto.objects.filter(pk=self.pan.pk).update(visible=False)
        self.assertNotIn(PAN, _relacionados(self._html("/productos/alfajores/")))

    def test_poner_el_pan_primero_no_suma_consultas(self):
        with patch("django.utils.timezone.localdate", return_value=FUERA):
            with CaptureQueriesContext(connection) as fuera:
                self._html("/productos/alfajores/")
        with patch("django.utils.timezone.localdate", return_value=ABIERTO):
            with CaptureQueriesContext(connection) as temporada:
                self._html("/productos/alfajores/")
        self.assertEqual(len(temporada.captured_queries), len(fuera.captured_queries))


# --- 2. las fichas del box mandan al box navideño ------------------------------

class FichasDelBoxEnNavidad(_ConPan):

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_las_4_fichas_del_box_mandan_al_box_navideno(self, _):
        for slug, pregunta in FICHAS_BOX.items():
            sobre = _sobre(self._html(f"/productos/{slug}/"))
            self.assertIn(f'<p class="mt-3 mb-0">{pregunta} Súmalos a un <a href="/navidad/">box navideño</a>, '
                          "en empaque navideño con cinta y tarjeta. Recibimos pedidos de Navidad hasta el "
                          "20 de diciembre.</p>", sobre, slug)
            self.assertEqual(sobre.count('href="/navidad/"'), 1, slug)

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_la_torta_y_el_pan_no_llevan_el_parrafo_del_box(self, _):
        for ruta in ("/productos/torta-de-cuchuflis/", PAN):
            self.assertNotIn("box navideño", self._html(ruta), ruta)

    @patch("django.utils.timezone.localdate", return_value=CERRADO)
    def test_con_los_pedidos_cerrados_no_hay_parrafo(self, _):
        for slug in FICHAS_BOX:
            self.assertNotIn("box navideño", self._html(f"/productos/{slug}/"), slug)

    @patch("django.utils.timezone.localdate", return_value=FUERA)
    def test_fuera_de_temporada_no_hay_parrafo(self, _):
        for slug in FICHAS_BOX:
            self.assertNotIn("box navideño", self._html(f"/productos/{slug}/"), slug)

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_el_parrafo_no_cambia_el_title_h1_ni_la_meta_de_las_fichas(self, _):
        # "Navidad" en el title o el H1 de una ficha la pondria a competir con /navidad/.
        for slug in list(FICHAS_BOX) + ["torta-de-cuchuflis", "pan-de-pascua"]:
            html = self._html(f"/productos/{slug}/")
            cabeza = _title(html) + " ".join(re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S)) + _meta(html)
            self.assertNotRegex(cabeza.lower(), r"navid", slug)

    @patch("django.utils.timezone.localdate", return_value=ABIERTO)
    def test_las_fichas_siguen_enlazando_por_mayor_una_vez(self, _):
        # La tanda del 01-12 (tests_por_mayor_0112) sigue en pie: el parrafo nuevo no agrega otro.
        for slug in FICHAS_BOX:
            self.assertEqual(_sobre(self._html(f"/productos/{slug}/")).count('href="/por-mayor/"'), 1, slug)
