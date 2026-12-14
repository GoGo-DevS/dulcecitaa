"""Montos del carrito con punto de miles desde que la pagina carga (14-12-2026).

Por que: en celular el carrito mostraba "$15900" en la linea y en el total, y
"$15.900" recien despues de tocar + o - (esos montos los reescribe cart.js con
formato chileno). El checkout ya decia "$15.900". Un total que parece mal
escrito, justo en el paso donde la gente decide pagar, resta confianza: en 30
dias 16 personas vieron el carrito y ninguna compro.
"""
import re

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Opcion, Producto

# Un monto de 4 o mas cifras escrito sin punto: "$15900", "$12000".
MONTO_CRUDO = re.compile(r"\$\d{4,}")


@override_settings(MINIMO_UNIDADES=10, MINIMO_BOX=3, BOX_PRICE=1490, SHIPPING_COST=2500,
                   BOX_MINIMO_TOTAL=0)
class CarritoConPuntoDeMilesTests(TestCase):
    def setUp(self):
        self.choc = Opcion.objects.create(nombre="Chocolate", color="#5b3a29", orden=1)
        self.alfajor = Producto.objects.create(
            nombre="Alfajores", descripcion="x", precio=1590, en_box=True,
            imagen=SimpleUploadedFile("a.jpg", b"img", content_type="image/jpeg"))
        self.alfajor.opciones.add(self.choc)
        self.linea = f"{self.alfajor.id}-{self.choc.id}"

    def _carrito(self):
        session = self.client.session
        session["cart"] = {self.linea: 10}
        session.save()

    def test_linea_y_total_salen_con_punto_de_miles(self):
        self._carrito()
        r = self.client.get(reverse("carrito"))
        self.assertContains(r, '<span class="line-subtotal" data-id="%s">$15.900</span>' % self.linea, html=False)
        self.assertContains(r, '<p id="cart-total" class="cart-summary-total">$15.900</p>', html=False)

    def test_el_box_tambien(self):
        # 4 x 1.590 + empaque 1.490 = 7.850
        self.client.post(reverse("arma_tu_box"), data={f"q-{self.linea}": 4})
        r = self.client.get(reverse("carrito"))
        self.assertContains(r, "$6.360")    # linea del box
        self.assertContains(r, "$1.490")    # empaque
        self.assertContains(r, "$7.850")    # total del box y del carrito

    def test_ningun_monto_sin_punto_en_la_pagina(self):
        self._carrito()
        self.client.post(reverse("arma_tu_box"), data={f"q-{self.linea}": 4})
        html = self.client.get(reverse("carrito")).content.decode()
        self.assertEqual(MONTO_CRUDO.findall(html), [])
