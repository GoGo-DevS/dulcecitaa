from unittest.mock import patch

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import CategoriaProducto, Opcion, Pedido, PedidoItem, Producto


@override_settings(MINIMO_UNIDADES=10)
class CarritoFlowTests(TestCase):
    def setUp(self):
        self.producto = Producto.objects.create(
            nombre="Caja premium",
            descripcion="Caja de prueba",
            precio=10000,
            imagen=SimpleUploadedFile("test.jpg", b"fake-image-content", content_type="image/jpeg"),
        )

    def _set_cart(self, data):
        session = self.client.session
        session["cart"] = data
        session.save()

    def test_agregar_al_carrito_incrementa_cantidad(self):
        self.client.get(reverse("agregar_al_carrito", args=[self.producto.id]))
        session = self.client.session
        # Entra con el minimo puesto, no de a uno.
        self.assertEqual(session.get("cart", {}).get(str(self.producto.id)), 10)

    def test_decrementar_carrito_ajax_modifica_cantidad(self):
        self._set_cart({str(self.producto.id): 11})

        response = self.client.post(reverse("decrementar_carrito_ajax", args=[self.producto.id]))
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["qty"], 10)
        self.assertEqual(payload["cart_count"], 10)

    def test_eliminar_carrito_ajax_quita_producto_y_total(self):
        self._set_cart({str(self.producto.id): 2})

        response = self.client.post(reverse("eliminar_carrito_ajax", args=[self.producto.id]))
        payload = response.json()
        session = self.client.session

        self.assertEqual(response.status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["qty"], 0)
        self.assertEqual(payload["total"], 0.0)
        self.assertNotIn(str(self.producto.id), session.get("cart", {}))

    def test_agregar_carrito_ajax_producto_inexistente_responde_404(self):
        response = self.client.post(reverse("agregar_carrito_ajax", args=[99999]))
        self.assertEqual(response.status_code, 404)

    def test_agregar_al_carrito_producto_no_disponible_no_agrega(self):
        self.producto.disponible = False
        self.producto.save()

        response = self.client.get(reverse("agregar_al_carrito", args=[self.producto.id]), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request["PATH_INFO"], reverse("productos"))
        self.assertNotIn(str(self.producto.id), self.client.session.get("cart", {}))

    def test_productos_entrega_cookie_csrf_para_ajax_carrito(self):
        client = Client(enforce_csrf_checks=True)
        response = client.get(reverse("productos"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("csrftoken", client.cookies)

        csrf_token = client.cookies["csrftoken"].value
        response = client.post(
            reverse("agregar_carrito_ajax", args=[self.producto.id]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])


class CatalogoFiltroTests(TestCase):
    def setUp(self):
        self.cat_brownie = CategoriaProducto.objects.create(nombre="Brownies", slug="brownies", orden=1)
        self.cat_torta = CategoriaProducto.objects.create(nombre="Tortas", slug="tortas", orden=2)
        self.p1 = Producto.objects.create(
            nombre="Brownie Clásico",
            descripcion="Chocolate",
            precio=5000,
            categoria=self.cat_brownie,
            destacado=True,
            imagen=SimpleUploadedFile("p1.jpg", b"fake", content_type="image/jpeg"),
        )
        self.p2 = Producto.objects.create(
            nombre="Torta Frambuesa",
            descripcion="Frambuesa",
            precio=12000,
            categoria=self.cat_torta,
            destacado=False,
            imagen=SimpleUploadedFile("p2.jpg", b"fake", content_type="image/jpeg"),
        )

    def _cuerpo(self, response):
        # Desde el 19-10-2026 el pie enlaza a TODAS las fichas en todas las
        # paginas: lo que se filtra es el catalogo, no el pie.
        self.assertEqual(response.status_code, 200)
        return response.content.decode().split("<footer", 1)[0]

    def test_filtro_por_busqueda_y_categoria(self):
        response = self.client.get(reverse("productos"), {"q": "Brownie", "categoria": "brownies"})
        cuerpo = self._cuerpo(response)
        self.assertIn(self.p1.nombre, cuerpo)
        self.assertNotIn(self.p2.nombre, cuerpo)

    def test_filtro_solo_destacados(self):
        response = self.client.get(reverse("productos"), {"destacados": "1"})
        cuerpo = self._cuerpo(response)
        self.assertIn(self.p1.nombre, cuerpo)
        self.assertNotIn(self.p2.nombre, cuerpo)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CONTACT_EMAIL="ventas@dulcecitaa.cl",
    DEFAULT_FROM_EMAIL="no-reply@dulcecitaa.cl",
    SHIPPING_COST=2500,
    BOX_PRICE=0,
)
class FormulariosYCheckoutTests(TestCase):
    def setUp(self):
        self.producto = Producto.objects.create(
            nombre="Brownie",
            descripcion="Brownie de prueba",
            precio=5000,
            # Se vende desde 1: estas pruebas pagan carritos de 1 o 2 unidades, y
            # desde el 15-11-2026 el checkout no cobra una linea bajo su minimo.
            minimo=1,
            imagen=SimpleUploadedFile("test2.jpg", b"fake-image-content", content_type="image/jpeg"),
        )

    def test_contacto_post_envia_y_redirige(self):
        response = self.client.post(
            reverse("contacto"),
            data={
                "nombre": "Diego",
                "email": "diego@example.com",
                "mensaje": "Quiero mas informacion",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("contacto"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Contacto Web", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["ventas@dulcecitaa.cl"])
        self.assertTrue(any(content_type == "text/html" for _, content_type in mail.outbox[0].alternatives))

    def test_contacto_post_invalido_muestra_error(self):
        response = self.client.post(
            reverse("contacto"),
            data={"nombre": "", "email": "correo-invalido", "mensaje": ""},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Corrige los campos marcados")

    def test_corporativo_post_envia_y_redirige(self):
        response = self.client.post(
            reverse("corporativo"),
            data={
                "nombre": "Andrea",
                "empresa": "Acme",
                "email": "andrea@acme.cl",
                "telefono": "+56 9 9999 9999",
                "mensaje": "Necesito 100 cajas",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("corporativo"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Solicitud Corporativa", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["ventas@dulcecitaa.cl"])
        self.assertTrue(any(content_type == "text/html" for _, content_type in mail.outbox[0].alternatives))

    def test_checkout_post_valido_crea_pedido_y_limpia_carrito(self):
        session = self.client.session
        session["cart"] = {str(self.producto.id): 2}
        session.save()

        response = self.client.post(
            reverse("checkout"),
            data={
                "nombre": "Cliente Test",
                "email": "cliente@example.com",
                "telefono": "+56 9 1111 1111",
                "tipo_entrega": "despacho",
                "comuna_sector": "Providencia",
                "direccion": "Calle Falsa 123",
                "cantidad_cajas": 1,
                "comentario_ocasion": "Cumpleaños",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Pedido.objects.count(), 1)

        pedido = Pedido.objects.first()
        self.assertEqual(response.url, reverse("checkout_exito", args=[pedido.clave]))
        self.assertEqual(pedido.tipo_entrega, "despacho")
        self.assertEqual(str(pedido.costo_despacho), "2500.00")
        self.assertEqual(str(pedido.total), "12500.00")

        session = self.client.session
        self.assertEqual(session.get("cart"), {})
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[0].to, ["cliente@example.com"])
        self.assertEqual(mail.outbox[1].to, ["ventas@dulcecitaa.cl"])
        self.assertTrue(any(content_type == "text/html" for _, content_type in mail.outbox[0].alternatives))
        self.assertTrue(any(content_type == "text/html" for _, content_type in mail.outbox[1].alternatives))

    def test_checkout_post_invalido_no_crea_pedido(self):
        session = self.client.session
        session["cart"] = {str(self.producto.id): 1}
        session.save()

        response = self.client.post(
            reverse("checkout"),
            data={
                "nombre": "",
                "email": "mal-correo",
                "telefono": "abc",
                "tipo_entrega": "despacho",
                "comuna_sector": "",
                "direccion": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Revisa los campos del formulario")
        self.assertEqual(Pedido.objects.count(), 0)

    @patch("BebesitaAPP.views.send_contact_email", return_value=False)
    def test_contacto_error_envio_muestra_feedback(self, _mock_send):
        response = self.client.post(
            reverse("contacto"),
            data={
                "nombre": "Diego",
                "email": "diego@example.com",
                "mensaje": "Consulta de prueba",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No pudimos enviar tu mensaje ahora")

    @patch("BebesitaAPP.views.send_corporate_email", return_value=False)
    def test_corporativo_error_envio_muestra_feedback(self, _mock_send):
        response = self.client.post(
            reverse("corporativo"),
            data={
                "nombre": "Andrea",
                "empresa": "Acme",
                "email": "andrea@acme.cl",
                "telefono": "+56 9 9999 9999",
                "mensaje": "Necesito propuesta",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No pudimos enviar tu solicitud ahora")

    @patch("BebesitaAPP.views.send_checkout_emails", return_value={"customer_ok": False, "internal_ok": False})
    def test_checkout_si_falla_correo_igual_crea_pedido_y_avisa(self, _mock_send):
        session = self.client.session
        session["cart"] = {str(self.producto.id): 1}
        session.save()

        response = self.client.post(
            reverse("checkout"),
            data={
                "nombre": "Cliente Test",
                "email": "cliente@example.com",
                "telefono": "+56 9 1111 1111",
                "tipo_entrega": "retiro",
                "comuna_sector": "Santiago Centro",
                "direccion": "Calle Falsa 123",
                "cantidad_cajas": 1,
                "comentario_ocasion": "Cumpleaños",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Pedido.objects.count(), 1)
        self.assertContains(response, "hubo un problema al enviar correos")

    @patch("BebesitaAPP.views.send_checkout_emails", return_value={"customer_ok": True, "internal_ok": True})
    @override_settings(WHATSAPP_URL="https://wa.me/56912345678")
    def test_checkout_exito_muestra_link_whatsapp_con_pedido(self, _mock_send):
        session = self.client.session
        session["cart"] = {str(self.producto.id): 1}
        session.save()

        response = self.client.post(
            reverse("checkout"),
            data={
                "nombre": "Cliente Test",
                "email": "cliente@example.com",
                "telefono": "+56 9 1111 1111",
                "tipo_entrega": "retiro",
                "comuna_sector": "Nunoa",
                "direccion": "Referencia local 12",
                "cantidad_cajas": 1,
                "comentario_ocasion": "Cumpleaños",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "wa.me")
        self.assertContains(response, "%231")


@override_settings(
    MINIMO_UNIDADES=10,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CONTACT_EMAIL="ventas@dulcecitaa.cl",
    BOX_PRICE=0,
    SHIPPING_COST=0,
)
class CoberturasTests(TestCase):
    """La cobertura se elige en la tarjeta y viaja hasta el pedido."""

    def setUp(self):
        self.chocolate = Opcion.objects.create(nombre="Chocolate", color="#5b3a29", orden=1)
        self.blanco = Opcion.objects.create(nombre="Chocolate blanco", color="#f3ead9", orden=2)
        self.alfajor = Producto.objects.create(
            nombre="Alfajores", descripcion="x", precio=2000,
            imagen=SimpleUploadedFile("a.jpg", b"img", content_type="image/jpeg"),
        )
        self.alfajor.opciones.add(self.chocolate, self.blanco)
        self.otro = Producto.objects.create(
            nombre="Otro", descripcion="x", precio=1000,
            imagen=SimpleUploadedFile("b.jpg", b"img", content_type="image/jpeg"),
        )

    def _agregar(self, linea):
        return self.client.post(reverse("agregar_carrito_ajax", args=[linea]))

    def test_cada_cobertura_es_una_linea_propia(self):
        self._agregar(f"{self.alfajor.id}-{self.chocolate.id}")
        self._agregar(f"{self.alfajor.id}-{self.blanco.id}")
        cart = self.client.session["cart"]
        self.assertEqual(cart, {
            f"{self.alfajor.id}-{self.chocolate.id}": 10,
            f"{self.alfajor.id}-{self.blanco.id}": 10,
        })

    def test_sin_elegir_toma_la_primera_cobertura(self):
        # El enlace "Agregar y ver carrito" y los carritos viejos no mandan cobertura.
        payload = self._agregar(str(self.alfajor.id)).json()
        self.assertEqual(payload["linea"], f"{self.alfajor.id}-{self.chocolate.id}")

    def test_cobertura_que_el_producto_no_ofrece_se_rechaza(self):
        response = self._agregar(f"{self.otro.id}-{self.blanco.id}")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.session.get("cart", {}), {})

    def test_dos_coberturas_en_la_misma_linea_se_rechaza(self):
        response = self._agregar(f"{self.alfajor.id}-{self.chocolate.id}-{self.blanco.id}")
        self.assertEqual(response.status_code, 404)

    def test_clave_basura_no_revienta(self):
        self.assertEqual(self._agregar("abc").status_code, 404)
        self.assertEqual(self.client.post(reverse("eliminar_carrito_ajax", args=["x-1"])).status_code, 200)

    def test_el_recargo_se_suma_al_precio(self):
        self.blanco.recargo = 300
        self.blanco.save()
        payload = self._agregar(f"{self.alfajor.id}-{self.blanco.id}").json()
        self.assertEqual(payload["total"], 23000.0)

    def test_el_pedido_guarda_la_cobertura_y_el_correo_la_dice(self):
        self._agregar(f"{self.alfajor.id}-{self.blanco.id}")
        response = self.client.post(reverse("checkout"), data={
            "nombre": "Cliente", "email": "c@example.com", "telefono": "+56 9 1111 1111",
            "tipo_entrega": "retiro", "comuna_sector": "Santiago", "direccion": "Ref",
            "cantidad_cajas": 1, "comentario_ocasion": "Regalo",
        })
        self.assertEqual(response.status_code, 302)
        item = PedidoItem.objects.get()
        self.assertEqual(item.detalle, "Cobertura: Chocolate blanco")
        self.assertIn("Chocolate blanco", mail.outbox[-1].alternatives[0][0])

    def test_catalogo_muestra_muestras_y_no_duplica_variantes(self):
        variante = Producto.objects.create(
            nombre="Alfajores", descripcion="x", precio=2000, variante_de=self.alfajor, visible=False,
            imagen=SimpleUploadedFile("c.jpg", b"img", content_type="image/jpeg"),
        )
        response = self.client.get(reverse("productos"))
        self.assertContains(response, 'data-opciones', count=1)
        self.assertContains(response, f'data-id="{self.alfajor.id}-{self.chocolate.id}"')
        self.assertNotContains(response, f'data-pid="{variante.id}"')


class CatalogoInicialTests(TestCase):
    """El deploy deja en produccion el catalogo nuevo sin pisar ediciones."""

    def setUp(self):
        import tempfile
        self._media = tempfile.mkdtemp()
        self._override = override_settings(MEDIA_ROOT=self._media)
        self._override.enable()
        self.viejo = Producto.objects.create(
            nombre="Brownie chocolate", descripcion="x", precio=3000, visible=True, destacado=True,
            imagen=SimpleUploadedFile("brownie.jpg", b"img", content_type="image/jpeg"),
        )

    def tearDown(self):
        import shutil
        self._override.disable()
        shutil.rmtree(self._media, ignore_errors=True)

    def _correr(self):
        from django.core.management import call_command
        call_command("catalogo_inicial", stdout=__import__("io").StringIO())

    def test_carga_los_tres_con_coberturas_y_oculta_el_viejo(self):
        self._correr()
        visibles = Producto.objects.filter(visible=True)
        self.assertEqual(visibles.count(), 5)
        torta = visibles.get(nombre="Torta de cuchuflís")
        self.assertEqual((torta.minimo, torta.en_box, torta.pide_nota, torta.precios_combinacion.count()), (1, False, True, 6))
        for p in visibles.exclude(pk=torta.pk):
            esperado = [] if p.nombre == "Cuchuflís rellenos" else ["Chocolate", "Chocolate blanco"]
            self.assertEqual([o.nombre for o in p.opciones.all()], esperado)
            self.assertTrue(p.imagen.storage.exists(p.imagen.name))
        # 15-11-2026: los cuchuflis nacen por unidad, desde 30 (antes bolsita de 4).
        rellenos = Producto.objects.get(nombre="Cuchuflís rellenos")
        banados = Producto.objects.get(nombre="Cuchuflís bañados")
        self.assertEqual((rellenos.precio, rellenos.unidades_por_pack, rellenos.minimo), (300, 1, 30))
        self.assertEqual((banados.precio, banados.unidades_por_pack, banados.minimo), (350, 1, 30))
        self.assertNotIn("bolsita", rellenos.descripcion + banados.descripcion)
        self.viejo.refresh_from_db()
        self.assertFalse(self.viejo.visible)

    def test_segunda_corrida_no_pisa_lo_editado_en_el_admin(self):
        self._correr()
        alfajor = Producto.objects.get(nombre="Alfajores")
        alfajor.precio = 2200
        alfajor.save()
        self.viejo.visible = True
        self.viejo.save()
        self._correr()
        self.assertEqual(Producto.objects.get(nombre="Alfajores").precio, 2200)
        self.assertEqual(Producto.objects.filter(nombre="Alfajores").count(), 1)
        self.viejo.refresh_from_db()
        self.assertTrue(self.viejo.visible)

    def test_repone_la_foto_si_el_disco_se_borro(self):
        self._correr()
        alfajor = Producto.objects.get(nombre="Alfajores")
        alfajor.imagen.storage.delete(alfajor.imagen.name)
        self._correr()
        alfajor.refresh_from_db()
        self.assertTrue(alfajor.imagen.storage.exists(alfajor.imagen.name))


@override_settings(MINIMO_UNIDADES=10, BOX_PRICE=1500, SHIPPING_COST=0,
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PedidoSinCajaTests(TestCase):
    """El pedido normal va en bolsa: la caja no se cobra (se cobra en Arma tu box)."""

    def test_checkout_normal_no_cobra_caja_ni_pide_ocasion(self):
        producto = Producto.objects.create(
            nombre="Barquillos", descripcion="x", precio=1500,
            imagen=SimpleUploadedFile("b.jpg", b"img", content_type="image/jpeg"),
        )
        self.client.post(reverse("agregar_carrito_ajax", args=[producto.id]))
        pagina = self.client.get(reverse("checkout"))
        self.assertNotContains(pagina, "cantidad_cajas")
        response = self.client.post(reverse("checkout"), data={
            "nombre": "Cliente", "email": "c@example.com", "telefono": "+56 9 1111 1111",
            "tipo_entrega": "retiro", "comuna_sector": "Santiago", "direccion": "Ref",
        })
        self.assertEqual(response.status_code, 302)
        pedido = Pedido.objects.get()
        self.assertEqual((pedido.cantidad_cajas, pedido.costo_caja, pedido.total), (0, 0, 15000))
        self.assertNotIn("Cajas (", mail.outbox[0].body)


@override_settings(MINIMO_UNIDADES=10, MINIMO_BOX=3, BOX_PRICE=1500, SHIPPING_COST=0,
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ArmaTuBoxTests(TestCase):
    """Box: minimo 3 por linea, caja $1.500 por box, lineas ajustables de a uno."""

    def setUp(self):
        self.chocolate = Opcion.objects.create(nombre="Chocolate", color="#5b3a29", orden=1)
        self.blanco = Opcion.objects.create(nombre="Chocolate blanco", color="#f3ead9", orden=2)
        self.alfajor = Producto.objects.create(
            nombre="Alfajores", descripcion="x", precio=2000,
            imagen=SimpleUploadedFile("a.jpg", b"img", content_type="image/jpeg"))
        self.alfajor.opciones.add(self.chocolate, self.blanco)
        self.relleno = Producto.objects.create(
            nombre="Cuchuflís rellenos", descripcion="x", precio=1190, unidades_por_pack=4,
            imagen=SimpleUploadedFile("c.jpg", b"img", content_type="image/jpeg"))
        self.negro = f"{self.alfajor.id}-{self.chocolate.id}"
        self.claro = f"{self.alfajor.id}-{self.blanco.id}"

    def _armar(self, **cantidades):
        return self.client.post(reverse("arma_tu_box"), data={f"q-{k}": v for k, v in cantidades.items()})

    def _armar_basico(self):
        return self.client.post(reverse("arma_tu_box"), data={
            f"q-{self.negro}": 3, f"q-{self.claro}": 4, f"q-{self.relleno.id}": 3})

    def test_pantalla_muestra_una_fila_por_cobertura_y_sin_cobertura(self):
        pagina = self.client.get(reverse("arma_tu_box"))
        self.assertContains(pagina, f'name="q-{self.negro}"')
        self.assertContains(pagina, f'name="q-{self.claro}"')
        self.assertContains(pagina, f'name="q-{self.relleno.id}"')
        self.assertContains(pagina, "Sin cobertura")

    def test_armar_box_lo_deja_en_el_carrito(self):
        response = self._armar_basico()
        self.assertRedirects(response, reverse("carrito"))
        self.assertEqual(self.client.session["boxes"], [{self.negro: 3, self.claro: 4, str(self.relleno.id): 3}])
        carrito = self.client.get(reverse("carrito"))
        self.assertContains(carrito, "Arma tu box #1")
        # 3*2000 + 4*2000 + 3*1190 + caja 1500
        self.assertContains(carrito, "$19.070")

    def test_bajo_el_minimo_del_box_no_se_agrega(self):
        self.client.post(reverse("arma_tu_box"), data={f"q-{self.negro}": 2})
        self.assertEqual(self.client.session.get("boxes", []), [])

    def test_box_vacio_no_se_agrega(self):
        self.client.post(reverse("arma_tu_box"), data={})
        self.assertEqual(self.client.session.get("boxes", []), [])

    def test_sumar_y_restar_por_unidad_en_el_carrito(self):
        self._armar_basico()
        r = self.client.post(reverse("box_sumar_ajax", args=[0, self.negro])).json()
        self.assertEqual((r["qty"], r["box_total"]), (4, 21070.0))
        r = self.client.post(reverse("box_restar_ajax", args=[0, self.claro])).json()
        self.assertEqual(r["qty"], 3)
        r = self.client.post(reverse("box_restar_ajax", args=[0, self.claro])).json()
        self.assertEqual(r["qty"], 0)  # bajo 3 sale la linea
        self.assertTrue(r["recargar"])
        self.assertNotIn(self.claro, self.client.session["boxes"][0])

    def test_linea_ajena_al_box_responde_404(self):
        self._armar_basico()
        self.assertEqual(self.client.post(reverse("box_sumar_ajax", args=[5, self.negro])).status_code, 404)

    def test_checkout_cobra_una_caja_por_box_y_marca_las_lineas(self):
        self._armar_basico()
        self._armar_basico()
        response = self.client.post(reverse("checkout"), data={
            "nombre": "Cliente", "email": "c@example.com", "telefono": "+56 9 1111 1111",
            "tipo_entrega": "retiro", "comuna_sector": "Santiago", "direccion": "Ref"})
        self.assertEqual(response.status_code, 302)
        pedido = Pedido.objects.get()
        self.assertEqual((pedido.cantidad_cajas, pedido.costo_caja, pedido.total), (2, 3000, 38140))
        detalles = set(PedidoItem.objects.values_list("detalle", flat=True))
        self.assertIn("Box #2 · Cobertura: Chocolate blanco", detalles)
        self.assertIn("Box #1", detalles)
        self.assertEqual(self.client.session["boxes"], [])


class PaginasDeErrorTests(TestCase):
    def test_404_con_la_marca_y_salida_al_catalogo(self):
        response = self.client.get("/esta-pagina-no-existe/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "No encontramos esta página", status_code=404)
        self.assertContains(response, reverse("productos"), status_code=404)


@override_settings(MINIMO_UNIDADES=10, BOX_PRICE=0, SHIPPING_COST=0, DESPACHO_HORAS=48,
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   WHATSAPP_URL="https://wa.me/56900000000")
class PagoPorTransferenciaTests(TestCase):
    """Tras comprar, el cliente sabe como pagar y cuando sale su pedido."""

    def _comprar(self):
        producto = Producto.objects.create(
            nombre="Alfajores", descripcion="x", precio=1590,
            imagen=SimpleUploadedFile("a.jpg", b"img", content_type="image/jpeg"))
        self.client.post(reverse("agregar_carrito_ajax", args=[producto.id]))
        return self.client.post(reverse("checkout"), data={
            "nombre": "Cliente", "email": "c@example.com", "telefono": "+56 9 1111 1111",
            "tipo_entrega": "retiro", "comuna_sector": "Santiago", "direccion": "Ref"}, follow=True)

    def test_sin_datos_bancarios_dice_que_llegan_por_whatsapp(self):
        with self.settings(TRANSFERENCIA={"numero": ""}):
            pagina = self._comprar()
        self.assertContains(pagina, "Te enviamos los datos de transferencia por WhatsApp")
        self.assertContains(pagina, "sale en 48 horas")
        self.assertContains(pagina, "comprobante")
        self.assertIn("48 horas", mail.outbox[0].body)

    def test_con_datos_bancarios_los_muestra_en_la_pagina_y_el_correo(self):
        datos = {"titular": "Dulcecita", "rut": "11.111.111-1", "banco": "BancoEstado",
                 "tipo_cuenta": "Cuenta RUT", "numero": "11111111", "email": "pagos@example.com"}
        with self.settings(TRANSFERENCIA=datos):
            pagina = self._comprar()
        self.assertContains(pagina, "11111111")
        self.assertContains(pagina, "BancoEstado")
        self.assertIn("11111111", mail.outbox[0].body)


class DominioPropioTests(TestCase):
    """Entrando por dulcecita.cl la pagina responde y el checkout no da 403."""

    def test_dulcecita_cl_esta_permitido_y_es_confiable_para_formularios(self):
        from django.conf import settings
        self.assertIn("dulcecita.cl", settings.ALLOWED_HOSTS)
        self.assertIn("www.dulcecita.cl", settings.ALLOWED_HOSTS)
        self.assertIn("https://dulcecita.cl", settings.CSRF_TRUSTED_ORIGINS)
        self.assertEqual(self.client.get("/", HTTP_HOST="dulcecita.cl").status_code, 200)


class LinksBioTests(TestCase):
    """dulcecita.cl/links: redirige solo a destinos conocidos y cuenta clics reales."""

    def setUp(self):
        self.producto = Producto.objects.create(
            nombre="Alfajores", descripcion="x", precio=1590,
            imagen=SimpleUploadedFile("a.jpg", b"img", content_type="image/jpeg"))

    def test_pagina_muestra_los_botones_sin_carrusel_de_productos(self):
        r = self.client.get(reverse("links"))
        self.assertContains(r, "Haz tu pedido")
        self.assertContains(r, "Arma tu box")
        self.assertNotContains(r, "Nuestros productos")

    def test_redirige_con_utm_y_cuenta_el_clic(self):
        from .models import ClicEnlace
        r = self.client.get(reverse("links_ir", args=["pedido"]))
        self.assertEqual(r.status_code, 302)
        self.assertIn("utm_source=instagram", r["Location"])
        self.assertEqual(ClicEnlace.objects.get().slug, "pedido")

    @override_settings(WHATSAPP_URL="https://wa.me/56900000000")
    def test_whatsapp_lleva_mensaje_y_no_utm(self):
        r = self.client.get(reverse("links_ir", args=["whatsapp"]))
        self.assertTrue(r["Location"].startswith("https://wa.me/56900000000?text="))
        self.assertNotIn("utm_", r["Location"])

    def test_slug_desconocido_no_redirige_a_ningun_lado(self):
        from .models import ClicEnlace
        self.assertEqual(self.client.get("/links/ir/evil/").status_code, 404)
        self.assertEqual(self.client.get("/links/ir/p999999/").status_code, 404)
        self.assertEqual(ClicEnlace.objects.count(), 0)

    def test_bots_de_vista_previa_no_suman_clics(self):
        from .models import ClicEnlace
        self.client.get(reverse("links_ir", args=["pedido"]), HTTP_USER_AGENT="facebookexternalhit/1.1")
        self.client.get(reverse("links_ir", args=["pedido"]), HTTP_USER_AGENT="WhatsApp/2.23")
        self.assertEqual(ClicEnlace.objects.count(), 0)

    def test_resumen_del_admin_carga(self):
        from django.contrib.auth import get_user_model
        admin = get_user_model().objects.create_superuser("jefa", "j@example.com", "clave-larga-123")
        self.client.force_login(admin)
        self.client.get(reverse("links_ir", args=["pedido"]))
        r = self.client.get("/admin/BebesitaAPP/clicenlace/")
        self.assertContains(r, "Últimos 30 días")
        self.assertContains(r, "Haz tu pedido")


@override_settings(SITE_URL="https://dulcecita.cl", GA4_ID="", CLARITY_ID="", META_PIXEL_ID="", GTM_ID="")
class SeoTecnicoTests(TestCase):
    """Lo que Google lee: robots, sitemap, canonical, noindex y datos estructurados."""

    def setUp(self):
        self.producto = Producto.objects.create(
            nombre="Alfajores", descripcion="Alfajor de triple capa", precio=1590,
            imagen=SimpleUploadedFile("a.jpg", b"img", content_type="image/jpeg"))

    def _ld(self, html):
        import json, re
        tipos = []
        for bloque in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
            data = json.loads(bloque)
            tipos += [n.get("@type") for n in data.get("@graph", [data])]
        return tipos

    def test_robots_y_sitemap_apuntan_al_dominio_oficial(self):
        robots = self.client.get("/robots.txt").content.decode()
        self.assertIn("Sitemap: https://dulcecita.cl/sitemap.xml", robots)
        self.assertIn("Disallow: /checkout/", robots)
        sitemap = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("https://dulcecita.cl/productos/alfajores/", sitemap)
        self.assertNotIn("/carrito/", sitemap)

    def test_ficha_con_slug_y_la_direccion_vieja_redirige_301(self):
        self.assertEqual(self.producto.slug, "alfajores")
        r = self.client.get(f"/producto/{self.producto.pk}/")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r["Location"], "/productos/alfajores/")
        ficha = self.client.get("/productos/alfajores/").content.decode()
        self.assertIn('<link rel="canonical" href="https://dulcecita.cl/productos/alfajores/">', ficha)
        self.assertIn("Product", self._ld(ficha))
        self.assertIn("BreadcrumbList", self._ld(ficha))

    def test_canonical_ignora_utm_y_la_compra_no_se_indexa(self):
        catalogo = self.client.get("/productos/?utm_source=instagram").content.decode()
        self.assertIn('<link rel="canonical" href="https://dulcecita.cl/productos/">', catalogo)
        self.assertIn("ItemList", self._ld(catalogo))
        self.assertIn('content="noindex, follow"', self.client.get("/carrito/").content.decode())

    def test_home_describe_el_negocio(self):
        home = self.client.get("/").content.decode()
        self.assertIn("Bakery", self._ld(home))
        self.assertIn('lang="es-CL"', home)

    def test_sin_ids_no_carga_ninguna_herramienta_de_medicion(self):
        home = self.client.get("/").content.decode()
        self.assertNotIn("googletagmanager.com", home)
        self.assertNotIn("clarity.ms", home)
        self.assertIn("window.dcMedir", home)

    @override_settings(GA4_ID="G-TEST123", CLARITY_ID="abc123")
    def test_con_ids_carga_medicion_pero_nunca_en_el_panel(self):
        home = self.client.get("/").content.decode()
        self.assertIn("gtag/js?id=G-TEST123", home)
        self.assertIn("clarity.ms/tag/", home)
        login = self.client.get("/panel/login/").content.decode()
        self.assertNotIn("G-TEST123", login)



@override_settings(MINIMO_UNIDADES=10, BOX_PRICE=1490, SHIPPING_COST=0,
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class TortaCuchuflisTests(TestCase):
    """Torta: precio fijo por tamano y cobertura, desde 1, fuera del box y con nota."""

    def setUp(self):
        from .models import PrecioCombinacion
        self.t50 = Opcion.objects.create(tipo="tamano", nombre="50 cuchuflís", orden=1)
        self.t100 = Opcion.objects.create(tipo="tamano", nombre="100 cuchuflís", orden=2)
        self.sin = Opcion.objects.create(nombre="Sin cobertura", color="#e8c98f", orden=0)
        self.choc = Opcion.objects.create(nombre="Chocolate", orden=1)
        self.torta = Producto.objects.create(
            nombre="Torta de cuchuflís", descripcion="x", precio=14990, minimo=1, en_box=False, pide_nota=True,
            imagen=SimpleUploadedFile("t.jpg", b"img", content_type="image/jpeg"))
        self.torta.opciones.add(self.t50, self.t100, self.sin, self.choc)
        for tam, cob, precio in [(self.t50, self.sin, 14990), (self.t50, self.choc, 17990),
                                 (self.t100, self.sin, 29990), (self.t100, self.choc, 34990)]:
            pc = PrecioCombinacion.objects.create(producto=self.torta, precio=precio)
            pc.opciones.set([tam, cob]); pc.actualizar_clave()

    def _linea(self, *ops):
        return "-".join(str(x) for x in [self.torta.id, *sorted(o.id for o in ops)])

    def test_precio_fijo_por_combinacion_y_minimo_uno(self):
        r = self.client.post(reverse("agregar_carrito_ajax", args=[self._linea(self.t100, self.choc)])).json()
        self.assertEqual((r["qty"], r["total"]), (1, 34990.0))
        r = self.client.post(reverse("agregar_carrito_ajax", args=[self._linea(self.t50, self.sin)])).json()
        self.assertEqual(r["qty"], 1)
        self.assertEqual(r["total"], 34990.0 + 14990.0)

    def test_restar_de_una_torta_la_saca(self):
        linea = self._linea(self.t50, self.choc)
        self.client.post(reverse("agregar_carrito_ajax", args=[linea]))
        self.client.post(reverse("agregar_carrito_ajax", args=[linea]))
        r = self.client.post(reverse("decrementar_carrito_ajax", args=[linea])).json()
        self.assertEqual(r["qty"], 1)

    def test_no_aparece_en_arma_tu_box(self):
        # El pie enlaza a todas las fichas (incluida la torta): se mira el armado.
        cuerpo = self.client.get(reverse("arma_tu_box")).content.decode().split("<footer", 1)[0]
        self.assertNotIn("Torta de cuchuflís", cuerpo)

    def test_nota_de_cinta_viaja_al_pedido(self):
        linea = self._linea(self.t50, self.choc)
        self.client.post(reverse("agregar_carrito_ajax", args=[linea]))
        self.assertContains(self.client.get(reverse("carrito")), "Color de cinta y decoración")
        r = self.client.post(reverse("carrito_nota_ajax", args=[linea]), {"nota": "Cinta rosada y confites"})
        self.assertTrue(r.json()["ok"])
        self.client.post(reverse("checkout"), data={
            "nombre": "Cliente", "email": "c@example.com", "telefono": "+56 9 1111 1111",
            "tipo_entrega": "retiro", "comuna_sector": "Santiago", "direccion": "Ref"})
        item = PedidoItem.objects.get()
        self.assertEqual(int(item.precio), 17990)
        self.assertIn("Nota: Cinta rosada y confites", item.detalle)
        self.assertIn("Tamaño: 50 cuchuflís", item.detalle)

    def test_nota_de_linea_ajena_responde_404(self):
        self.assertEqual(self.client.post(reverse("carrito_nota_ajax", args=[self._linea(self.t50, self.sin)]), {"nota": "x"}).status_code, 404)


class AvisoDePedidoTests(TestCase):
    """El aviso del pedido tiene que llegarle a la DUENA, no al correo publico.

    15-09-2026: se probo un pedido real (#17) y no le llego nada a Tamara. La
    causa no era el envio (Brevo funcionaba) sino el destinatario: CONTACT_EMAIL
    en Render estaba con el Gmail personal de Diego, que ademas se mostraba en
    el pie del sitio. Por eso el aviso de pedidos ahora tiene su propia
    variable y acepta varios correos.
    """

    def _pedido_de_prueba(self):
        from BebesitaAPP.email_utils import send_checkout_emails
        producto = Producto.objects.create(nombre="Alfajor", precio=1000, minimo=1)
        pedido = Pedido.objects.create(
            nombre_cliente="Cliente", email_cliente="cliente@ejemplo.cl",
            telefono="+56911111111", direccion="Calle 1", total=1000)
        send_checkout_emails(pedido=pedido, items=[{
            "producto": producto, "cantidad": 1, "subtotal": 1000,
            "precio_unitario": 1000, "detalle": "",
        }])
        return mail.outbox

    @override_settings(PEDIDOS_EMAILS=["pedidos@dulcecita.cl", "diego@gogodevs.cl"],
                       CONTACT_EMAIL="contacto@dulcecita.cl")
    def test_el_aviso_va_a_los_correos_de_pedidos_no_al_publico(self):
        bandeja = self._pedido_de_prueba()
        self.assertEqual(bandeja[1].to, ["pedidos@dulcecita.cl", "diego@gogodevs.cl"])

    @override_settings(PEDIDOS_EMAILS=[], CONTACT_EMAIL="contacto@dulcecita.cl")
    def test_sin_la_variable_el_aviso_cae_al_correo_de_contacto(self):
        bandeja = self._pedido_de_prueba()
        self.assertEqual(bandeja[1].to, ["contacto@dulcecita.cl"])


class ClaveDelPanelTests(TestCase):
    """La clave de /panel no se puede ver, solo reemplazar (y Render Free no tiene consola)."""

    def _correr(self, **entorno):
        import os
        from django.core.management import call_command
        from io import StringIO
        salida = StringIO()
        with patch.dict(os.environ, entorno, clear=False):
            for k in ("PANEL_USER", "PANEL_PASSWORD"):
                if k not in entorno:
                    os.environ.pop(k, None)
            call_command("clave_panel", stdout=salida)
        return salida.getvalue()

    def test_crea_el_usuario_y_lo_deja_entrar_al_panel(self):
        from django.contrib.auth import get_user_model
        self._correr(PANEL_USER="Bbsita", PANEL_PASSWORD="clave-larga-de-prueba")
        cuenta = get_user_model().objects.get(username="Bbsita")
        self.assertTrue(cuenta.check_password("clave-larga-de-prueba"))
        self.assertTrue(cuenta.is_staff and cuenta.is_superuser and cuenta.is_active)

    def test_vuelve_a_correr_y_solo_cambia_la_clave(self):
        from django.contrib.auth import get_user_model
        self._correr(PANEL_USER="Bbsita", PANEL_PASSWORD="primera-clave-larga")
        self._correr(PANEL_USER="Bbsita", PANEL_PASSWORD="segunda-clave-larga")
        cuentas = get_user_model().objects.filter(username="Bbsita")
        self.assertEqual(cuentas.count(), 1, "no puede duplicar el usuario en cada deploy")
        self.assertTrue(cuentas.first().check_password("segunda-clave-larga"))

    def test_sin_variables_no_toca_nada(self):
        from django.contrib.auth import get_user_model
        salida = self._correr()
        self.assertIn("no estan", salida)
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_la_clave_nunca_aparece_en_la_salida(self):
        salida = self._correr(PANEL_USER="Bbsita", PANEL_PASSWORD="clave-secreta-larga")
        self.assertNotIn("clave-secreta-larga", salida)
