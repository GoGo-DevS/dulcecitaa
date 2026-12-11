"""Tanda SEO del 11-12-2026 (investigacion de palabras en OpenSEO + Search Console).

1. Torta de cuchufli: "torta de cuchuflis" tiene 6.600 busquedas al mes y la
   ficha registra una posicion media de 58 a 60; con la cantidad ("torta cuchufli
   100 unidades") registra 9 a 10. El title lleva "50 o 100 unidades", el H1
   "decorada" y la ficha suma tres preguntas que repiten datos de sus parrafos.
2. Alfajores: "cajas de alfajores" (720 al mes) y la ficha no decia "caja".
3. /por-mayor/: "cuchuflis por mayor" (1.000 al mes) le gana a alfajores (320) y
   barquillos (210) juntos; el title, el H1 y las tarjetas parten por cuchuflis.

Sobre 57f270f (antes del cambio) estas pruebas fallan.
"""
import re

from django.test import override_settings

from . import fichas_seo
from .tests_tanda_0311 import _Catalogo, _cuerpo, _faq, _title

TORTA = "/productos/torta-de-cuchuflis/"
EXTRAS_TORTA = ("¿Cuántos cuchuflís lleva la torta?", "¿Dónde comprar una torta de cuchuflís?",
                "¿La hacen en los colores que yo quiera?")


def _h1(html):
    return re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S)


def _texto(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


@override_settings(MINIMO_UNIDADES=10, DESPACHO_HORAS=48, BRAND_NAME="Dulcecita",
                   SITE_URL="https://dulcecita.cl")
class TortaDeCuchuflisTests(_Catalogo):
    def _html(self, ruta=TORTA):
        respuesta = self.client.get(ruta)
        self.assertEqual(respuesta.status_code, 200, ruta)
        return respuesta.content.decode()

    def test_title_con_las_cantidades_y_h1_decorada(self):
        html = self._html()
        self.assertEqual(_title(html), "Torta de cuchuflís de 50 o 100 unidades | Dulcecita")
        self.assertLessEqual(len(_title(html)), fichas_seo.TITULO_MAX)
        self.assertEqual(_h1(html), ["Torta de cuchuflís decorada"])

    def test_el_precio_sigue_en_la_pregunta_del_precio(self):
        faq = _faq(self._html())
        self.assertIn("$14.990", faq["¿Cuánto vale una torta de cuchuflís?"])

    def test_las_preguntas_nuevas_se_ven_y_van_en_el_schema(self):
        html = self._html()
        faq = _faq(html)
        cuerpo = _cuerpo(html)
        for pregunta in EXTRAS_TORTA:
            self.assertIn(pregunta, faq)
            self.assertIn(f"<h3>{pregunta}</h3>", cuerpo)
        # Las comunes no se pierden por el limite de 8.
        self.assertIn("¿Venden por mayor?", faq)
        self.assertLessEqual(len(faq), 8)

    def test_cada_respuesta_nueva_repite_un_dato_de_los_parrafos(self):
        """Nada nuevo: lo que responden las preguntas ya lo dice la ficha."""
        parrafos = " ".join(fichas_seo.parrafos(self.torta))
        faq = _faq(self._html())
        datos = {
            EXTRAS_TORTA[0]: ("50 o 100", "rellenos de manjar", "chocolate blanco"),
            EXTRAS_TORTA[1]: ("Paket", "WhatsApp", "todo Chile"),
            EXTRAS_TORTA[2]: ("cinta y decoración", "homenajeado", "empresa"),
        }
        for pregunta, frases in datos.items():
            for frase in frases:
                self.assertIn(frase, faq[pregunta], pregunta)
                self.assertIn(frase, parrafos, frase)

    def test_la_torta_sigue_sin_precio_inventado_en_las_respuestas_nuevas(self):
        faq = _faq(self._html())
        for pregunta in EXTRAS_TORTA:
            self.assertNotIn("$", faq[pregunta])


@override_settings(MINIMO_UNIDADES=10, DESPACHO_HORAS=48, BRAND_NAME="Dulcecita",
                   SITE_URL="https://dulcecita.cl")
class AlfajoresCajaTests(_Catalogo):
    def test_la_ficha_dice_caja_de_alfajores_y_enlaza_arma_tu_box(self):
        html = self.client.get("/productos/alfajores/").content.decode()
        sobre = html.split("Sobre este producto", 1)[1].split("También te puede gustar", 1)[0]
        self.assertIn("caja de alfajores", _texto(sobre))
        self.assertIn('href="/arma-tu-box/"', sobre)


@override_settings(MINIMO_UNIDADES=10, DESPACHO_HORAS=48, BRAND_NAME="Dulcecita",
                   SITE_URL="https://dulcecita.cl")
class PorMayorCuchuflisPrimeroTests(_Catalogo):
    def setUp(self):
        super().setUp()
        for p, precio in ((self.banados, 350), (self.rellenos, 300)):
            p.unidades_por_pack, p.minimo, p.precio = 1, 30, precio
            p.save()

    def test_title_y_h1_parten_por_cuchuflis(self):
        html = self.client.get("/por-mayor/").content.decode()
        self.assertTrue(_title(html).startswith("Cuchuflís"), _title(html))
        self.assertTrue(_h1(html)[0].startswith("Cuchuflís"), _h1(html))

    def test_las_tarjetas_parten_por_cuchuflis_y_el_resto_respeta_el_orden_del_panel(self):
        html = _cuerpo(self.client.get("/por-mayor/").content.decode())
        # Despues de las tarjetas viene "Cómo funciona la compra por mayor".
        tarjetas = re.findall(r"<h2>([^<]*) por mayor</h2>", html)[:4]
        self.assertEqual(tarjetas, ["Cuchuflís bañados en chocolate", "Cuchuflís rellenos de manjar",
                                    "Barquillos rellenos", "Alfajores artesanales"])
