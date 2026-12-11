"""Checkout mas corto, pago con tarjeta y pedido por WhatsApp (11-12-2026).

Por que: en 30 dias 97 personas vieron un producto, 5 llegaron al checkout y
0 compraron. El checkout pedia direccion aun para retirar, y el unico medio de
pago era la transferencia.

Lo que se prueba aca:
- Retirar no pide comuna ni direccion; despachar si.
- La pagina de confirmacion se abre con una clave, no con el id correlativo.
- La tarjeta (Mercado Pago) solo aparece con la bandera Y el token.
- Un pedido se marca pagado SOLO si la API de Mercado Pago dice approved, del
  mismo pedido y por el monto completo. La URL de vuelta no basta.
- Los correos del pedido con tarjeta salen una sola vez, al confirmarse el pago.
- Un intento con tarjeta sin pagar no cuenta como venta en el panel.
"""
import json
from decimal import Decimal
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from . import pagos
from .forms import CheckoutForm
from .models import Pedido, PedidoItem, Producto

TARJETA = dict(PAGOS_ONLINE_ACTIVOS=True, MERCADOPAGO_ACCESS_TOKEN="APP_USR-solo-para-pruebas")
INIT_POINT = "https://www.mercadopago.cl/checkout/v1/redirect?pref_id=prueba"


def _datos(**extra):
    datos = {
        "nombre": "Cliente Test",
        "email": "cliente@example.com",
        "telefono": "+56 9 1111 1111",
        "tipo_entrega": "retiro",
        "comuna_sector": "",
        "direccion": "",
        "comentario_ocasion": "",
    }
    datos.update(extra)
    return datos


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CONTACT_EMAIL="ventas@dulcecitaa.cl",
    DEFAULT_FROM_EMAIL="no-reply@dulcecitaa.cl",
    SHIPPING_COST=2500,
    BOX_PRICE=0,
    MINIMO_UNIDADES=1,
    WHATSAPP_URL="https://wa.me/56912345678",
    BRAND_NAME="Dulcecita",
    PAGOS_ONLINE_ACTIVOS=False,
    MERCADOPAGO_ACCESS_TOKEN="",
)
class _Base(TestCase):
    def setUp(self):
        self.producto = Producto.objects.create(
            nombre="Alfajor de maicena",
            descripcion="x",
            precio=1000,
            imagen=SimpleUploadedFile("a.jpg", b"img", content_type="image/jpeg"),
        )

    def _carrito(self, cantidad=12):
        session = self.client.session
        session["cart"] = {str(self.producto.id): cantidad}
        session.save()

    def _pedido_con_tarjeta(self, total=12000):
        pedido = Pedido.objects.create(
            nombre_cliente="Ana", email_cliente="ana@example.com", telefono="+56 9 2222 2222",
            tipo_entrega="retiro", total=total, metodo_pago=Pedido.PAGO_MERCADOPAGO,
        )
        PedidoItem.objects.create(pedido=pedido, producto=self.producto, cantidad=12, precio=1000)
        return pedido

    def _pago(self, pedido, estado="approved", monto=None, referencia=None, pago_id=555):
        return {
            "id": pago_id,
            "status": estado,
            "external_reference": str(pedido.clave) if referencia is None else referencia,
            "transaction_amount": float(pedido.total if monto is None else monto),
        }


class FormularioCortoTests(_Base):
    def test_retiro_no_pide_comuna_ni_direccion(self):
        self.assertTrue(CheckoutForm(data=_datos()).is_valid())

    def test_despacho_exige_comuna_y_direccion(self):
        form = CheckoutForm(data=_datos(tipo_entrega="despacho"))
        self.assertFalse(form.is_valid())
        self.assertIn("comuna_sector", form.errors)
        self.assertIn("direccion", form.errors)

    def test_retiro_sin_direccion_crea_el_pedido(self):
        self._carrito()
        response = self.client.post(reverse("checkout"), _datos())
        pedido = Pedido.objects.get()
        self.assertRedirects(response, reverse("checkout_exito", args=[pedido.clave]),
                             fetch_redirect_response=False)
        self.assertEqual(pedido.metodo_pago, Pedido.PAGO_TRANSFERENCIA)
        self.assertEqual(len(mail.outbox), 2)

    def test_sin_tarjeta_un_post_con_tarjeta_cae_a_transferencia(self):
        # Formulario abierto cuando la tarjeta estaba activa y enviado despues de apagarla.
        form = CheckoutForm(data=_datos(metodo_pago="mercadopago"), tarjeta=False)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["metodo_pago"], "transferencia")


class ConfirmacionConClaveTests(_Base):
    def test_la_ruta_vieja_por_id_no_muestra_pedidos_ajenos(self):
        pedido = self._pedido_con_tarjeta()
        response = self.client.get(reverse("checkout_exito_por_id", args=[pedido.id]))
        self.assertEqual(response.status_code, 404)

    def test_la_ruta_vieja_sirve_en_el_navegador_que_hizo_el_pedido(self):
        self._carrito()
        self.client.post(reverse("checkout"), _datos())
        pedido = Pedido.objects.get()
        response = self.client.get(reverse("checkout_exito_por_id", args=[pedido.id]))
        self.assertRedirects(response, reverse("checkout_exito", args=[pedido.clave]),
                             fetch_redirect_response=False)

    def test_la_clave_es_distinta_en_cada_pedido(self):
        uno, dos = self._pedido_con_tarjeta(), self._pedido_con_tarjeta()
        self.assertNotEqual(uno.clave, dos.clave)


class WhatsappDelCarritoTests(_Base):
    def test_el_link_lleva_el_carrito_escrito(self):
        self._carrito(12)
        response = self.client.get(reverse("carrito_whatsapp"))
        self.assertEqual(response.status_code, 302)
        destino = urlparse(response.url)
        self.assertEqual(destino.netloc, "wa.me")
        texto = parse_qs(destino.query)["text"][0]
        self.assertIn("Alfajor de maicena x 12", texto)
        self.assertIn("Total sin despacho: $12.000", texto)

    def test_el_carrito_y_el_checkout_muestran_el_boton(self):
        self._carrito()
        for nombre in ("carrito", "checkout"):
            html = self.client.get(reverse(nombre)).content.decode()
            self.assertIn(reverse("carrito_whatsapp"), html, nombre)


class TarjetaApagadaTests(_Base):
    def test_sin_bandera_no_se_ofrece_tarjeta(self):
        self._carrito()
        html = self.client.get(reverse("checkout")).content.decode()
        self.assertNotIn("Tarjeta de crédito o débito", html)
        self.assertFalse(pagos.tarjeta_activa())

    @override_settings(PAGOS_ONLINE_ACTIVOS=True, MERCADOPAGO_ACCESS_TOKEN="")
    def test_bandera_sin_token_tampoco(self):
        self.assertFalse(pagos.tarjeta_activa())

    def test_el_aviso_no_consulta_nada_si_la_tarjeta_esta_apagada(self):
        with patch("BebesitaAPP.pagos._llamar") as llamar:
            response = self.client.post(reverse("pago_mercadopago_aviso"),
                                        data=json.dumps({"type": "payment", "data": {"id": "555"}}),
                                        content_type="application/json")
        self.assertEqual(response.status_code, 200)
        llamar.assert_not_called()


@override_settings(**TARJETA)
class PagoConTarjetaTests(_Base):
    def test_con_bandera_y_token_se_ofrece_tarjeta(self):
        self._carrito()
        html = self.client.get(reverse("checkout")).content.decode()
        self.assertIn("Tarjeta de crédito o débito", html)
        self.assertIn("Pagar con tarjeta", html)

    def test_pagar_con_tarjeta_va_a_mercado_pago_sin_mandar_correos(self):
        self._carrito()
        with patch("BebesitaAPP.pagos._llamar", return_value={"init_point": INIT_POINT}) as llamar:
            response = self.client.post(reverse("checkout"), _datos(metodo_pago="mercadopago"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, INIT_POINT)
        pedido = Pedido.objects.get()
        self.assertTrue(pedido.es_tarjeta)
        self.assertFalse(pedido.pagado)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.client.session.get("cart"), {})
        metodo, ruta, preferencia = llamar.call_args.args
        self.assertEqual((metodo, ruta), ("POST", "/checkout/preferences"))
        self.assertEqual(preferencia["external_reference"], str(pedido.clave))
        self.assertEqual(preferencia["items"][0]["unit_price"], int(pedido.total))
        self.assertEqual(preferencia["items"][0]["currency_id"], "CLP")

    def test_si_mercado_pago_falla_el_pedido_queda_y_se_puede_pagar_por_transferencia(self):
        self._carrito()
        with patch("BebesitaAPP.pagos._llamar", side_effect=pagos.PagoNoDisponible("Caido.")):
            response = self.client.post(reverse("checkout"), _datos(metodo_pago="mercadopago"))
        pedido = Pedido.objects.get()
        self.assertRedirects(response, reverse("checkout_exito", args=[pedido.clave]),
                             fetch_redirect_response=False)
        html = self.client.get(response.url).content.decode()
        self.assertIn(reverse("pago_por_transferencia", args=[pedido.clave]), html)
        self.assertNotIn("'purchase'", html)

    def test_la_vuelta_aprobada_marca_pagado_y_manda_los_correos_una_vez(self):
        pedido = self._pedido_con_tarjeta()
        url = reverse("pago_mercadopago_retorno")
        params = {"external_reference": str(pedido.clave), "payment_id": "555", "status": "approved"}
        with patch("BebesitaAPP.pagos._llamar", return_value=self._pago(pedido)):
            self.client.get(url, params)
            self.client.get(url, params)  # recarga
        pedido.refresh_from_db()
        self.assertTrue(pedido.pagado)
        self.assertEqual(pedido.pago_referencia, "555")
        self.assertIsNotNone(pedido.pagado_en)
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn("PAGADO con tarjeta", mail.outbox[1].subject)
        self.assertIn("Pago recibido", mail.outbox[0].body)

    def test_la_url_dice_approved_pero_la_api_no(self):
        pedido = self._pedido_con_tarjeta()
        params = {"external_reference": str(pedido.clave), "payment_id": "555", "status": "approved"}
        with patch("BebesitaAPP.pagos._llamar", return_value=self._pago(pedido, estado="rejected")):
            self.client.get(reverse("pago_mercadopago_retorno"), params)
        pedido.refresh_from_db()
        self.assertFalse(pedido.pagado)
        self.assertEqual(pedido.estado_pago, Pedido.ESTADO_RECHAZADO)
        self.assertEqual(len(mail.outbox), 0)

    def test_un_pago_de_otro_pedido_no_paga_este(self):
        pedido, otro = self._pedido_con_tarjeta(), self._pedido_con_tarjeta()
        params = {"external_reference": str(pedido.clave), "payment_id": "555"}
        with patch("BebesitaAPP.pagos._llamar", return_value=self._pago(pedido, referencia=str(otro.clave))):
            self.client.get(reverse("pago_mercadopago_retorno"), params)
        pedido.refresh_from_db()
        self.assertFalse(pedido.pagado)
        self.assertEqual(len(mail.outbox), 0)

    def test_un_pago_por_menos_no_paga_el_pedido(self):
        pedido = self._pedido_con_tarjeta(total=12000)
        params = {"external_reference": str(pedido.clave), "payment_id": "555"}
        with patch("BebesitaAPP.pagos._llamar", return_value=self._pago(pedido, monto=Decimal("100"))):
            self.client.get(reverse("pago_mercadopago_retorno"), params)
        pedido.refresh_from_db()
        self.assertFalse(pedido.pagado)

    def test_si_la_api_no_responde_no_se_da_por_pagado(self):
        pedido = self._pedido_con_tarjeta()
        params = {"external_reference": str(pedido.clave), "payment_id": "555", "status": "approved"}
        with patch("BebesitaAPP.pagos._llamar", side_effect=pagos.PagoNoDisponible("Caido.")):
            self.client.get(reverse("pago_mercadopago_retorno"), params)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado_pago, Pedido.ESTADO_PENDIENTE)

    def test_el_aviso_marca_pagado_y_es_idempotente(self):
        pedido = self._pedido_con_tarjeta()
        cuerpo = json.dumps({"type": "payment", "data": {"id": "555"}})
        with patch("BebesitaAPP.pagos._llamar", return_value=self._pago(pedido)):
            for _ in range(3):
                response = self.client.post(reverse("pago_mercadopago_aviso"), data=cuerpo,
                                            content_type="application/json")
                self.assertEqual(response.status_code, 200)
            # Y despues vuelve el cliente: tampoco repite correos.
            self.client.get(reverse("pago_mercadopago_retorno"),
                            {"external_reference": str(pedido.clave), "payment_id": "555"})
        pedido.refresh_from_db()
        self.assertTrue(pedido.pagado)
        self.assertEqual(len(mail.outbox), 2)

    def test_el_aviso_con_la_api_caida_pide_que_reintenten(self):
        self._pedido_con_tarjeta()
        with patch("BebesitaAPP.pagos._llamar", side_effect=pagos.PagoNoDisponible("Caido.")):
            response = self.client.post(reverse("pago_mercadopago_aviso"),
                                        data=json.dumps({"type": "payment", "data": {"id": "555"}}),
                                        content_type="application/json")
        self.assertEqual(response.status_code, 503)

    def test_el_aviso_ignora_lo_que_no_es_un_pago(self):
        with patch("BebesitaAPP.pagos._llamar") as llamar:
            response = self.client.post(reverse("pago_mercadopago_aviso"),
                                        data=json.dumps({"type": "merchant_order", "data": {"id": "9"}}),
                                        content_type="application/json")
        self.assertEqual(response.status_code, 200)
        llamar.assert_not_called()

    def test_pasar_a_transferencia_manda_los_correos(self):
        pedido = self._pedido_con_tarjeta()
        self.client.post(reverse("pago_por_transferencia", args=[pedido.clave]))
        pedido.refresh_from_db()
        self.assertEqual(pedido.metodo_pago, Pedido.PAGO_TRANSFERENCIA)
        self.assertEqual(len(mail.outbox), 2)
        self.assertNotIn("Pago recibido", mail.outbox[0].body)

    def test_un_pedido_pagado_no_se_puede_pasar_a_transferencia(self):
        pedido = self._pedido_con_tarjeta()
        Pedido.objects.filter(pk=pedido.pk).update(estado_pago=Pedido.ESTADO_PAGADO)
        self.client.post(reverse("pago_por_transferencia", args=[pedido.clave]))
        pedido.refresh_from_db()
        self.assertEqual(pedido.metodo_pago, Pedido.PAGO_MERCADOPAGO)
        self.assertEqual(len(mail.outbox), 0)

    def test_la_pagina_de_exito_solo_mide_la_venta_si_esta_pagada(self):
        pedido = self._pedido_con_tarjeta()
        url = reverse("checkout_exito", args=[pedido.clave])
        self.assertNotIn("'purchase'", self.client.get(url).content.decode())
        Pedido.objects.filter(pk=pedido.pk).update(estado_pago=Pedido.ESTADO_PAGADO)
        html = self.client.get(url).content.decode()
        self.assertIn("'purchase'", html)
        self.assertIn("Pago confirmado", html)


@override_settings(BRAND_NAME="Dulcecita", SITE_URL="https://dulcecita.cl", MINIMO_UNIDADES=10)
class PanelTests(_Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(get_user_model().objects.create_user("tamara", "t@example.com", "clave-larga-123"))

    def test_un_intento_con_tarjeta_sin_pagar_no_cuenta_como_venta(self):
        self._pedido_con_tarjeta(total=50000)
        Pedido.objects.create(nombre_cliente="Luis", email_cliente="l@example.com", telefono="+56 9 3333 3333",
                              tipo_entrega="retiro", total=15900)
        html = self.client.get(reverse("gestion:dashboard")).content.decode()
        self.assertIn("Hoy entró 1 pedido por $15.900.", html)
        self.assertIn("Tarjeta · sin pagar", html)
        self.assertIn("Transferencia", html)

    def test_la_lista_y_el_detalle_dicen_como_se_pago(self):
        pedido = self._pedido_con_tarjeta()
        Pedido.objects.filter(pk=pedido.pk).update(estado_pago=Pedido.ESTADO_PAGADO)
        self.assertIn("Tarjeta · pagado", self.client.get(reverse("gestion:ventas")).content.decode())
        self.assertIn("Tarjeta · pagado",
                      self.client.get(reverse("gestion:venta_detalle", args=[pedido.pk])).content.decode())


class RobotsTests(_Base):
    def test_las_rutas_de_pago_no_se_indexan(self):
        self.assertIn("Disallow: /pago/", self.client.get("/robots.txt").content.decode())
