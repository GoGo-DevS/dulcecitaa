"""Encargos: lo que se vende FUERA de dulcecita.cl y quien lo debe (28-11-2026).

Pedido de Diego: "ella ha vendido 39 y le han pagado solo 15 y esta complicada
con eso". Estas pruebas cuidan la plata:

- un doble toque no anota el encargo dos veces;
- nadie queda con mas pagado que su total (formulario Y base);
- "Pagó" solo responde a POST y repetirlo no cambia nada;
- editar un encargo pagado no da por pagada la unidad que se agrega;
- el precio acordado no cambia cuando cambia el de la web;
- un producto con encargos se archiva, no se borra.
"""
import re
import uuid
from datetime import date, timedelta
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from BebesitaAPP.models import Producto

from .encargos import cobro_por_whatsapp, resumen
from .models import Encargo
from .productos import historial

PAN = 8590


@override_settings(BRAND_NAME="Dulcecita", SITE_URL="https://dulcecita.cl", MINIMO_UNIDADES=10)
class _Panel(TestCase):
    def setUp(self):
        self.duena = get_user_model().objects.create_user("tamara", "t@example.com", "clave-larga-123")
        foto = SimpleUploadedFile("a.jpg", b"img", content_type="image/jpeg")
        self.alfajores = Producto.objects.create(nombre="Alfajores", descripcion="x", precio=1590,
                                                 visible=True, imagen=foto)
        self.pan = Producto.objects.create(nombre="Pan de pascua", descripcion="x", precio=PAN,
                                           visible=True, imagen=foto)
        self.client.force_login(self.duena)

    def _encargo(self, cliente="Ana Soto", cantidad=1, pagado=0, **extra):
        datos = dict(cliente=cliente, producto=self.pan, cantidad=cantidad, precio_unitario=PAN, pagado=pagado)
        datos.update(extra)
        return Encargo.objects.create(**datos)

    def _datos(self, **cambios):
        """Lo que manda el formulario de un encargo nuevo: 3 panes, sin pago."""
        datos = {"ficha": str(uuid.uuid4()), "cliente": "Ana Soto", "telefono": "", "producto": self.pan.pk,
                 "cantidad": 3, "precio_unitario": PAN, "pagado": "", "fecha": "2026-11-28", "nota": ""}
        datos.update(cambios)
        return datos

    def _avisos(self, respuesta):
        return [str(m) for m in respuesta.context["messages"]]


class AccesoTests(_Panel):
    def test_todo_pide_login_y_sin_login_no_cambia_nada(self):
        encargo = self._encargo(cantidad=3)
        self.client.logout()
        for nombre, args in (("encargos", []), ("encargo_nuevo", []), ("encargo_editar", [encargo.pk])):
            respuesta = self.client.get(reverse(f"gestion:{nombre}", args=args))
            self.assertEqual(respuesta.status_code, 302, nombre)
            self.assertIn("/panel/login/", respuesta["Location"], nombre)
        for nombre in ("encargo_pagado", "encargo_entregado", "encargo_eliminar"):
            respuesta = self.client.post(reverse(f"gestion:{nombre}", args=[encargo.pk]))
            self.assertIn("/panel/login/", respuesta["Location"], nombre)
        self.client.post(reverse("gestion:encargo_nuevo"), self._datos())
        encargo.refresh_from_db()
        self.assertEqual((Encargo.objects.count(), encargo.pagado, encargo.entregado), (1, 0, False))


class AnotarTests(_Panel):
    def test_el_primero_parte_con_el_pan_de_pascua_a_su_precio(self):
        form = self.client.get(reverse("gestion:encargo_nuevo")).context["form"]
        self.assertEqual(form["producto"].value(), self.pan.pk)
        self.assertEqual(form["precio_unitario"].value(), PAN)
        self.assertFalse(form["pago_completo"].value())

    def test_el_siguiente_parte_igual_al_ultimo_que_anoto(self):
        self._encargo(producto=self.alfajores, precio_unitario=1500, cantidad=10)
        form = self.client.get(reverse("gestion:encargo_nuevo")).context["form"]
        self.assertEqual((form["producto"].value(), form["precio_unitario"].value()), (self.alfajores.pk, 1500))

    def test_anota_un_encargo_que_todavia_no_se_paga(self):
        respuesta = self.client.post(reverse("gestion:encargo_nuevo"), self._datos(), follow=True)
        self.assertRedirects(respuesta, reverse("gestion:encargos"))
        encargo = Encargo.objects.get()
        self.assertEqual((encargo.cliente, encargo.producto, encargo.cantidad), ("Ana Soto", self.pan, 3))
        self.assertEqual((encargo.total, encargo.pagado, encargo.saldo, encargo.fecha_pago), (25770, 0, 25770, None))
        self.assertEqual(encargo.fecha, date(2026, 11, 28))
        self.assertEqual(self._avisos(respuesta),
                         ["Encargo de «Ana Soto» anotado: 3 × Pan de pascua, $25.770. Debe $25.770."])

    def test_ya_pago_todo_lo_calcula_el_servidor_no_el_navegador(self):
        # El navegador manda "1" como pagado (script roto o campo viejo): manda el casillero.
        self.client.post(reverse("gestion:encargo_nuevo"), self._datos(pago_completo="on", pagado="1"))
        encargo = Encargo.objects.get()
        self.assertEqual((encargo.pagado, encargo.saldo, encargo.esta_pagado), (25770, 0, True))
        self.assertEqual(encargo.fecha_pago, timezone.localdate())

    def test_un_abono_queda_como_abono(self):
        self.client.post(reverse("gestion:encargo_nuevo"), self._datos(pagado="10000"))
        encargo = Encargo.objects.get()
        self.assertEqual((encargo.pagado, encargo.saldo), (10000, 15770))
        # $10.000 pagan UN pan de $8.590 completo, no 1,16.
        self.assertEqual((encargo.unidades_pagadas, encargo.unidades_por_cobrar), (1, 2))
        self.assertEqual(encargo.fecha_pago, timezone.localdate())

    def test_no_acepta_mas_pagado_que_el_total(self):
        respuesta = self.client.post(reverse("gestion:encargo_nuevo"), self._datos(pagado="25771"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "No puede haber pagado más que el total ($25.770).")
        self.assertEqual(Encargo.objects.count(), 0)

    def test_la_base_tampoco_acepta_mas_pagado_que_el_total_ni_cero_unidades(self):
        for malos in (dict(cantidad=3, pagado=25771), dict(cantidad=0, pagado=0)):
            with self.assertRaises(IntegrityError, msg=malos), transaction.atomic():
                self._encargo(**malos)
        self.assertEqual(Encargo.objects.count(), 0)

    def test_un_doble_toque_en_guardar_no_anota_dos_veces(self):
        datos = self._datos()
        self.client.post(reverse("gestion:encargo_nuevo"), datos)
        respuesta = self.client.post(reverse("gestion:encargo_nuevo"), datos, follow=True)
        self.assertEqual(Encargo.objects.count(), 1)
        self.assertIn("El encargo de «Ana Soto» ya estaba anotado. No se repitió.", self._avisos(respuesta))
        # Y lo que le deben no se infló.
        self.assertContains(respuesta, '<div class="kpi-value">$25.770</div>')

    def test_dos_encargos_iguales_de_formularios_distintos_si_son_dos(self):
        # La misma persona puede encargar lo mismo dos veces: lo que no se repite es el FORMULARIO.
        self.client.post(reverse("gestion:encargo_nuevo"), self._datos())
        self.client.post(reverse("gestion:encargo_nuevo"), self._datos())
        self.assertEqual(Encargo.objects.count(), 2)

    def test_sin_su_identificador_no_anota(self):
        respuesta = self.client.post(reverse("gestion:encargo_nuevo"), self._datos(ficha=""))
        self.assertEqual((respuesta.status_code, Encargo.objects.count()), (200, 0))

    def test_guardar_y_anotar_otro_vuelve_al_formulario_con_otro_identificador(self):
        datos = self._datos(otro="1")
        respuesta = self.client.post(reverse("gestion:encargo_nuevo"), datos, follow=True)
        self.assertRedirects(respuesta, reverse("gestion:encargo_nuevo"))
        nueva = str(respuesta.context["form"]["ficha"].value())
        self.assertNotEqual(nueva, datos["ficha"])
        self.assertEqual(Encargo.objects.count(), 1)

    def test_no_acepta_cero_unidades_ni_precio_cero_ni_sin_nombre(self):
        for malos in (dict(cantidad=0), dict(precio_unitario=0), dict(cliente="")):
            respuesta = self.client.post(reverse("gestion:encargo_nuevo"), self._datos(**malos))
            self.assertEqual(respuesta.status_code, 200, malos)
            self.assertContains(respuesta, "No se guardó. Revisa lo marcado en rojo.")
        self.assertEqual(Encargo.objects.count(), 0)

    def test_el_precio_acordado_no_cambia_si_cambia_el_de_la_web(self):
        self.client.post(reverse("gestion:encargo_nuevo"), self._datos())
        self.pan.precio = 9990
        self.pan.save()
        encargo = Encargo.objects.get()
        self.assertEqual((encargo.precio_unitario, encargo.total, encargo.saldo), (PAN, 25770, 25770))

    def test_solo_ofrece_los_productos_que_se_ven_en_la_web(self):
        foto = SimpleUploadedFile("b.jpg", b"img", content_type="image/jpeg")
        oculto = Producto.objects.create(nombre="Brownie antiguo", descripcion="x", precio=2500,
                                         visible=False, imagen=foto)
        form = self.client.get(reverse("gestion:encargo_nuevo")).context["form"]
        self.assertEqual(set(form.fields["producto"].queryset), {self.pan, self.alfajores})
        # Al editar un encargo de un producto que hoy esta oculto, ese producto sigue en la lista.
        encargo = self._encargo(producto=oculto, precio_unitario=2500)
        form = self.client.get(reverse("gestion:encargo_editar", args=[encargo.pk])).context["form"]
        self.assertIn(oculto, form.fields["producto"].queryset)


class EditarTests(_Panel):
    def _editar(self, encargo, **cambios):
        datos = self._datos(ficha="", cliente=encargo.cliente, cantidad=encargo.cantidad,
                            pagado=str(encargo.pagado), fecha=encargo.fecha.isoformat())
        datos.update(cambios)
        return self.client.post(reverse("gestion:encargo_editar", args=[encargo.pk]), datos, follow=True)

    def test_agregar_una_unidad_a_un_encargo_pagado_la_deja_debiendose(self):
        encargo = self._encargo(cantidad=3, pagado=25770)
        form = self.client.get(reverse("gestion:encargo_editar", args=[encargo.pk])).context["form"]
        # "Ya pagó todo" parte DESMARCADO al editar: si no, la cuarta unidad se daría por pagada sola.
        self.assertFalse(form["pago_completo"].value())
        self.assertEqual(form["pagado"].value(), 25770)
        respuesta = self._editar(encargo, cantidad=4)
        encargo.refresh_from_db()
        self.assertEqual((encargo.cantidad, encargo.pagado, encargo.saldo), (4, 25770, PAN))
        self.assertEqual(self._avisos(respuesta),
                         ["Encargo de «Ana Soto» guardado: 4 × Pan de pascua, $34.360. Debe $8.590."])

    def test_editar_no_crea_otro_encargo_ni_cambia_su_identificador(self):
        encargo = self._encargo(cantidad=3)
        ficha = encargo.ficha
        self._editar(encargo, nota="Paga a fin de mes")
        self._editar(encargo, nota="Paga a fin de mes")
        encargo.refresh_from_db()
        self.assertEqual((Encargo.objects.count(), encargo.ficha, encargo.nota), (1, ficha, "Paga a fin de mes"))

    def test_anotar_un_abono_pone_la_fecha_y_volver_a_cero_la_quita(self):
        encargo = self._encargo(cantidad=3)
        self._editar(encargo, pagado="8590")
        encargo.refresh_from_db()
        self.assertEqual((encargo.pagado, encargo.fecha_pago), (PAN, timezone.localdate()))
        self._editar(encargo, pagado="0")
        encargo.refresh_from_db()
        self.assertEqual((encargo.pagado, encargo.fecha_pago), (0, None))

    def test_guardar_sin_tocar_el_pago_conserva_la_fecha_en_que_pago(self):
        ayer = timezone.localdate() - timedelta(days=1)
        encargo = self._encargo(cantidad=3, pagado=25770, fecha_pago=ayer)
        self._editar(encargo, nota="Retira el viernes")
        encargo.refresh_from_db()
        self.assertEqual((encargo.pagado, encargo.fecha_pago), (25770, ayer))

    def test_al_editar_tampoco_acepta_mas_pagado_que_el_total(self):
        encargo = self._encargo(cantidad=3, pagado=PAN)
        respuesta = self._editar(encargo, cantidad=1, pagado="9000")
        self.assertContains(respuesta, "No puede haber pagado más que el total ($8.590).")
        encargo.refresh_from_db()
        self.assertEqual((encargo.cantidad, encargo.pagado), (3, PAN))


class PagoTests(_Panel):
    def test_pago_no_responde_a_un_enlace_solo_a_un_formulario(self):
        encargo = self._encargo(cantidad=3)
        self.assertEqual(self.client.get(reverse("gestion:encargo_pagado", args=[encargo.pk])).status_code, 405)
        encargo.refresh_from_db()
        self.assertEqual(encargo.pagado, 0)

    def test_marcar_pagado_deja_el_saldo_en_cero_con_la_fecha_de_hoy(self):
        encargo = self._encargo(cantidad=3)
        respuesta = self.client.post(reverse("gestion:encargo_pagado", args=[encargo.pk]), follow=True)
        encargo.refresh_from_db()
        self.assertEqual((encargo.pagado, encargo.saldo, encargo.fecha_pago), (25770, 0, timezone.localdate()))
        self.assertEqual(self._avisos(respuesta), ["«Ana Soto» pagó los $25.770 que faltaban. Quedó al día."])

    def test_a_quien_ya_abono_se_le_cobra_solo_lo_que_faltaba(self):
        encargo = self._encargo(cantidad=3, pagado=PAN)
        respuesta = self.client.post(reverse("gestion:encargo_pagado", args=[encargo.pk]), follow=True)
        encargo.refresh_from_db()
        self.assertEqual(encargo.pagado, 25770)
        self.assertEqual(self._avisos(respuesta), ["«Ana Soto» pagó los $17.180 que faltaban. Quedó al día."])

    def test_repetir_el_pago_no_cambia_nada(self):
        ayer = timezone.localdate() - timedelta(days=1)
        encargo = self._encargo(cantidad=3, pagado=25770, fecha_pago=ayer)
        respuesta = self.client.post(reverse("gestion:encargo_pagado", args=[encargo.pk]), follow=True)
        encargo.refresh_from_db()
        self.assertEqual((encargo.pagado, encargo.fecha_pago), (25770, ayer))
        self.assertEqual(self._avisos(respuesta), ["«Ana Soto» ya estaba al día."])

    def test_pagar_a_uno_no_toca_a_los_demas(self):
        ana, luis = self._encargo("Ana Soto", 3), self._encargo("Luis Rojas", 2)
        self.client.post(reverse("gestion:encargo_pagado", args=[ana.pk]))
        luis.refresh_from_db()
        self.assertEqual((luis.pagado, luis.saldo), (0, 17180))

    def test_vuelve_a_la_pestana_desde_la_que_se_apreto(self):
        encargo = self._encargo(cantidad=3)
        url = reverse("gestion:encargo_pagado", args=[encargo.pk])
        self.assertEqual(self.client.post(url, {"ver": "todos"})["Location"], reverse("gestion:encargos") + "?ver=todos")
        for ver in ("", "cobrar", "https://otro.sitio/"):
            self.assertEqual(self.client.post(url, {"ver": ver})["Location"], reverse("gestion:encargos"), ver)

    def test_un_encargo_que_no_existe_da_404(self):
        for nombre in ("encargo_pagado", "encargo_entregado", "encargo_eliminar"):
            self.assertEqual(self.client.post(reverse(f"gestion:{nombre}", args=[99999])).status_code, 404, nombre)
        self.assertEqual(self.client.get(reverse("gestion:encargo_editar", args=[99999])).status_code, 404)


class EntregaYBorradoTests(_Panel):
    def test_entregue_marca_y_desmarca_solo_por_post(self):
        encargo = self._encargo(cantidad=3)
        url = reverse("gestion:encargo_entregado", args=[encargo.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        encargo.refresh_from_db()
        self.assertTrue(encargo.entregado)
        self.assertEqual(encargo.pagado, 0)          # entregar no es pagar
        self.client.post(url)
        encargo.refresh_from_db()
        self.assertFalse(encargo.entregado)

    def test_eliminar_borra_solo_ese_y_solo_por_post(self):
        ana, luis = self._encargo("Ana Soto", 3), self._encargo("Luis Rojas", 2)
        url = reverse("gestion:encargo_eliminar", args=[ana.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(Encargo.objects.count(), 2)
        respuesta = self.client.post(url, follow=True)
        self.assertEqual(list(Encargo.objects.all()), [luis])
        self.assertEqual(self._avisos(respuesta), ["Encargo de «Ana Soto» eliminado."])

    def test_el_boton_de_eliminar_esta_en_la_ficha_y_pide_confirmar(self):
        encargo = self._encargo(cantidad=3)
        html = self.client.get(reverse("gestion:encargo_editar", args=[encargo.pk])).content.decode()
        self.assertIn(reverse("gestion:encargo_eliminar", args=[encargo.pk]), html)
        self.assertIn("return confirm(", html)
        self.assertNotIn("/eliminar/", self.client.get(reverse("gestion:encargo_nuevo")).content.decode())
        self.assertNotIn("/eliminar/", self.client.get(reverse("gestion:encargos")).content.decode())


class ListaTests(_Panel):
    def _caso_de_tamara(self):
        """39 panes vendidos, 15 pagados: lo que Diego conto el 28-11."""
        for i, cantidad in enumerate((5, 4, 3, 2, 1)):
            self._encargo(f"Pagó {i}", cantidad, pagado=cantidad * PAN)
        for i, cantidad in enumerate((6, 5, 4, 3, 2, 2, 1, 1)):
            self._encargo(f"Debe {i}", cantidad)

    def test_39_vendidos_y_15_pagados_dice_cuanto_le_deben(self):
        self._caso_de_tamara()
        html = self.client.get(reverse("gestion:encargos")).content.decode()
        self.assertIn('<div class="kpi-label">Te deben</div>', html)
        self.assertIn('<div class="kpi-value">$206.160</div>', html)       # 24 x 8.590
        self.assertIn("<span>Vendido</span>$335.010", html)                # 39 x 8.590
        self.assertIn("<span>Pagado</span>$128.850", html)                 # 15 x 8.590
        self.assertIn('<b class="num">39</b> vendidas', html)
        self.assertIn('<b class="num">15</b> pagadas', html)
        self.assertIn('<b class="num">24</b> por cobrar', html)
        self.assertIn("Por cobrar (8)", html)
        self.assertIn("Pagados (5)", html)
        self.assertIn("Todos (13)", html)

    def test_lo_vendido_menos_lo_pagado_es_lo_que_deben(self):
        self._caso_de_tamara()
        self._encargo("Abonó", 3, pagado=10000)
        datos = resumen(Encargo.objects.select_related("producto"))
        self.assertEqual(datos["vendido"] - datos["pagado"], datos["por_cobrar"])
        self.assertEqual(datos["por_cobrar"], sum(e.saldo for e in Encargo.objects.all()))
        self.assertEqual((datos["vendido"], datos["pagado"], datos["deudores"]), (360780, 138850, 9))
        pan = datos["productos"][0]
        self.assertEqual((pan["vendidas"], pan["pagadas"], pan["por_cobrar"]), (42, 16, 26))

    def test_por_cobrar_muestra_solo_a_quien_debe_y_primero_al_mas_antiguo(self):
        self._encargo("Nueva deuda", 1, fecha=date(2026, 11, 27))
        self._encargo("Deuda vieja", 1, fecha=date(2026, 11, 3))
        self._encargo("Ya pagó", 1, pagado=PAN, fecha=date(2026, 11, 1))
        html = self.client.get(reverse("gestion:encargos")).content.decode()
        self.assertLess(html.index("Deuda vieja"), html.index("Nueva deuda"))
        self.assertNotIn("Ya pagó", html)

    def test_pagados_y_todos(self):
        self._encargo("Debe Uno", 1)
        self._encargo("Pagó Uno", 1, pagado=PAN)
        pagados = self.client.get(reverse("gestion:encargos") + "?ver=pagados").content.decode()
        self.assertIn("Pagó Uno", pagados)
        self.assertNotIn("Debe Uno", pagados)
        todos = self.client.get(reverse("gestion:encargos") + "?ver=todos").content.decode()
        self.assertIn("Pagó Uno", todos)
        self.assertIn("Debe Uno", todos)
        # Una pestaña que no existe cae en "Por cobrar", no en un error.
        raro = self.client.get(reverse("gestion:encargos") + "?ver=xyz")
        self.assertEqual(raro.status_code, 200)
        self.assertNotIn("Pagó Uno", raro.content.decode())

    def _fila(self, html, encargo):
        return html.split(f'data-encargo="{encargo.pk}"', 1)[1].split("data-encargo=", 1)[0]

    def test_quien_debe_tiene_pago_y_cobrar_y_quien_pago_no(self):
        debe = self._encargo("Debe Uno", 2, telefono="+56 9 1234 5678")
        abono = self._encargo("Abonó Dos", 3, pagado=PAN)
        pago = self._encargo("Pagó Tres", 1, pagado=PAN, entregado=True)
        html = self.client.get(reverse("gestion:encargos") + "?ver=todos").content.decode()

        fila = self._fila(html, debe)
        self.assertIn(reverse("gestion:encargo_pagado", args=[debe.pk]), fila)
        self.assertIn("https://wa.me/56912345678?text=Hola%20Debe%2C", fila)
        self.assertIn("$17.180", fila)
        self.assertIn("Sin pagar", fila)
        self.assertIn(reverse("gestion:encargo_entregado", args=[debe.pk]), fila)
        self.assertIn("Sin entregar", fila)

        fila = self._fila(html, abono)
        self.assertIn("Abonó $8.590", fila)
        self.assertIn('<div class="item-title num">$17.180</div>', fila)    # lo que FALTA, no el total

        fila = self._fila(html, pago)
        self.assertIn('<span class="badge bg-success">Pagado</span>', fila)
        self.assertNotIn("/pagado/", fila)
        self.assertNotIn("wa.me", fila)
        self.assertNotIn("/entregado/", fila)                              # ya esta entregado
        self.assertIn(reverse("gestion:encargo_editar", args=[pago.pk]), fila)

    def test_por_entregar_cuenta_las_unidades_que_faltan(self):
        self._encargo("Uno", 5, entregado=True)
        self._encargo("Dos", 4)
        self._encargo("Tres", 2, pagado=2 * PAN)
        html = self.client.get(reverse("gestion:encargos")).content.decode()
        self.assertIn('<b class="num">6</b> por entregar', html)

    def test_cada_producto_lleva_su_propia_cuenta_de_unidades(self):
        self._encargo("Uno", 2)
        self._encargo("Dos", 30, producto=self.alfajores, precio_unitario=1590, pagado=30 * 1590)
        datos = resumen(Encargo.objects.select_related("producto"))
        cuentas = {p["nombre"]: (p["vendidas"], p["pagadas"], p["por_cobrar"]) for p in datos["productos"]}
        self.assertEqual(cuentas, {"Pan de pascua": (2, 0, 2), "Alfajores": (30, 30, 0)})
        self.assertEqual(datos["por_cobrar"], 2 * PAN)

    def test_sin_encargos_invita_a_anotar_el_primero(self):
        html = self.client.get(reverse("gestion:encargos")).content.decode()
        self.assertIn("Aún no anotas encargos.", html)
        self.assertIn(reverse("gestion:encargo_nuevo"), html)
        self.assertNotIn("kpi-value", html)

    def test_con_todo_pagado_lo_dice(self):
        self._encargo("Pagó Uno", 1, pagado=PAN)
        html = self.client.get(reverse("gestion:encargos")).content.decode()
        self.assertIn('<div class="kpi-label">Nadie te debe</div>', html)
        self.assertIn('<div class="kpi-value">$0</div>', html)
        self.assertIn("Nadie te debe: todo lo que anotaste está pagado.", html)

    def test_la_lista_no_hace_una_consulta_por_fila(self):
        for i in range(3):
            self._encargo(f"Cliente {i}", 1)
        with CaptureQueriesContext(connection) as pocas:
            self.client.get(reverse("gestion:encargos") + "?ver=todos")
        for i in range(40):
            self._encargo(f"Otro {i}", 1, producto=self.alfajores if i % 2 else self.pan)
        with CaptureQueriesContext(connection) as muchas:
            respuesta = self.client.get(reverse("gestion:encargos") + "?ver=todos")
        self.assertEqual(respuesta.content.decode().count("data-encargo="), 43)
        self.assertEqual(len(muchas), len(pocas))


class CobroPorWhatsAppTests(_Panel):
    def _mensaje(self, **datos):
        enlace = cobro_por_whatsapp(self._encargo(**datos))
        return enlace.split("?text=", 1)

    def test_el_mensaje_dice_cuanto_falta_y_abre_el_chat_de_esa_persona(self):
        destino, texto = self._mensaje(cliente="Ana María Soto", cantidad=3, telefono="9 1234 5678")
        self.assertEqual(destino, "https://wa.me/56912345678")
        self.assertEqual(texto, quote("Hola Ana, de tu pedido de pan de pascua quedan $25.770 por pagar. "
                                      "Me avisas cuando puedas? Gracias!"))

    def test_si_ya_abono_el_mensaje_lo_reconoce(self):
        _, texto = self._mensaje(cantidad=3, pagado=PAN, telefono="+56912345678")
        self.assertEqual(texto, quote("Hola Ana, de tu pedido de pan de pascua ya me pagaste $8.590 "
                                      "y quedan $17.180. Me avisas cuando puedas? Gracias!"))

    def test_sin_telefono_abre_whatsapp_para_elegir_el_contacto(self):
        for telefono in ("", "1234", "no tiene"):
            destino, texto = self._mensaje(cantidad=1, telefono=telefono)
            self.assertEqual(destino, "https://wa.me/", telefono)
            self.assertIn("8.590", texto)

    def test_a_quien_ya_pago_no_se_le_cobra(self):
        self.assertEqual(cobro_por_whatsapp(self._encargo(cantidad=2, pagado=2 * PAN, telefono="912345678")), "")

    def test_el_mensaje_va_sin_signo_de_apertura_ni_comillas_angulares(self):
        # Regla de Diego (27-11-2026) para todo texto que se le manda a una persona.
        for datos in (dict(cantidad=3), dict(cantidad=3, pagado=PAN)):
            texto = self._mensaje(**datos)[1]
            for signo in ("¿", "¡", "«", "»", "—"):
                self.assertNotIn(quote(signo), texto, signo)


class MenuEInicioTests(_Panel):
    def _menus(self, html):
        arriba = html.split('class="top-links"', 1)[1].split("</div>", 1)[0]
        abajo = html.split('class="bottom-nav"', 1)[1].split("</nav>", 1)[0]
        return arriba, abajo

    def test_encargos_esta_en_las_dos_barras_en_el_mismo_lugar(self):
        arriba, abajo = self._menus(self.client.get(reverse("gestion:productos")).content.decode())
        self.assertEqual(re.findall(r'href="([^"]+)"', arriba), re.findall(r'href="([^"]+)"', abajo))
        for barra in (arriba, abajo):
            self.assertIn(reverse("gestion:encargos"), barra)
            self.assertLess(barra.index("Ventas"), barra.index("Encargos"))
            self.assertLess(barra.index("Encargos"), barra.index("Productos"))

    def test_la_lista_y_el_formulario_marcan_encargos(self):
        encargo = self._encargo()
        for url in (reverse("gestion:encargos"), reverse("gestion:encargo_nuevo"),
                    reverse("gestion:encargo_editar", args=[encargo.pk])):
            _, abajo = self._menus(self.client.get(url).content.decode())
            activo = [trozo for trozo in abajo.split("<a ")[1:] if 'class="active"' in trozo]
            self.assertEqual(len(activo), 1, url)
            self.assertIn("Encargos", activo[0], url)

    def test_el_inicio_avisa_cuanto_le_deben(self):
        self._encargo("Ana Soto", 3)
        self._encargo("Luis Rojas", 2, pagado=PAN)
        self._encargo("Pagó Todo", 1, pagado=PAN)
        html = self.client.get(reverse("gestion:dashboard")).content.decode()
        self.assertIn("Te deben $34.360 en encargos", html)       # 25.770 + 8.590
        self.assertIn("2 encargos sin pagar", html)
        self.assertIn(reverse("gestion:encargos"), html.split("data-aviso-encargos", 1)[0].rsplit("<a ", 1)[1])

    def test_el_inicio_no_avisa_si_nadie_debe(self):
        html = self.client.get(reverse("gestion:dashboard")).content.decode()
        self.assertNotIn("data-aviso-encargos", html)
        self._encargo("Pagó Todo", 1, pagado=PAN)
        html = self.client.get(reverse("gestion:dashboard")).content.decode()
        self.assertNotIn("data-aviso-encargos", html)
        self.assertIn(reverse("gestion:encargo_nuevo"), html)     # pero siempre se puede anotar uno


class ProductoConEncargosTests(_Panel):
    def test_un_producto_con_encargos_se_archiva_no_se_borra(self):
        encargo = self._encargo(cantidad=3)
        self.assertEqual(historial(self.pan), ["tiene 1 encargo anotado"])
        self._encargo("Luis Rojas", 2)
        self.assertEqual(historial(self.pan), ["tiene 2 encargos anotados"])
        self.client.post(reverse("gestion:producto_eliminar", args=[self.pan.pk]), {"confirmar": "si"})
        self.pan.refresh_from_db()
        encargo.refresh_from_db()
        self.assertFalse(self.pan.visible)                 # archivado
        self.assertEqual((encargo.producto, encargo.saldo), (self.pan, 25770))

    def test_la_base_no_deja_borrar_un_producto_con_encargos(self):
        self._encargo(cantidad=3)
        with self.assertRaises(ProtectedError):
            self.pan.delete()
        self.assertEqual(Encargo.objects.count(), 1)

    def test_un_producto_sin_encargos_se_sigue_pudiendo_borrar(self):
        self.assertEqual(historial(self.alfajores), [])
        self.client.post(reverse("gestion:producto_eliminar", args=[self.alfajores.pk]),
                         {"confirmar": "si", "destino": "catalogo"})
        self.assertFalse(Producto.objects.filter(pk=self.alfajores.pk).exists())
