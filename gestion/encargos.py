"""Encargos: lo que se vende FUERA de dulcecita.cl (28-11-2026, pedido de Diego).

La duena llevaba 39 panes de pascua vendidos por WhatsApp y en persona, y solo
15 pagados, sin un lugar donde anotar quien le debe. Los pedidos de la web se
pagan al comprar; estos no, y por eso necesitan su propia lista.

Lo que esta pantalla tiene que contestar, en este orden:
1. Cuanta plata le deben.
2. Quien se la debe, y cobrarle con un toque.
3. Cuantas unidades vendio, cuantas le pagaron y cuantas faltan por entregar.

Reglas de plata:
- Un doble toque en "Guardar" no anota el encargo dos veces (Encargo.ficha).
- Nadie queda con mas pagado que su total: lo rechaza el formulario y tambien
  la base (CheckConstraint).
- "Pagó" solo responde a un POST y repetirlo no cambia nada.
"""
from urllib.parse import quote

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from BebesitaAPP.fichas_seo import _pesos
from BebesitaAPP.models import Producto

from .forms import EncargoForm
from .models import Encargo
from .tienda import celular_para_whatsapp

VISTAS = (("cobrar", "Por cobrar"), ("pagados", "Pagados"), ("todos", "Todos"))


def _cuantos(n, singular, plural):
    return f"{n} {singular if n == 1 else plural}"


def cobro_por_whatsapp(encargo):
    """Enlace de WhatsApp con el mensaje de cobro ya escrito. "" si no debe nada.

    Con telefono abre el chat de esa persona; sin telefono abre WhatsApp para
    elegir el contacto, con el mismo mensaje. La duena lo puede editar antes
    de enviarlo.
    """
    if encargo.esta_pagado:
        return ""
    nombre = (encargo.cliente or "").split(" ")[0]
    producto = encargo.producto.nombre.lower()
    if encargo.pagado:
        mensaje = (f"Hola {nombre}, de tu pedido de {producto} ya me pagaste ${_pesos(encargo.pagado)} "
                   f"y quedan ${_pesos(encargo.saldo)}. Me avisas cuando puedas? Gracias!")
    else:
        mensaje = (f"Hola {nombre}, de tu pedido de {producto} quedan ${_pesos(encargo.saldo)} por pagar. "
                   "Me avisas cuando puedas? Gracias!")
    return f"https://wa.me/{celular_para_whatsapp(encargo.telefono)}?text={quote(mensaje)}"


def resumen(encargos):
    """Los totales de una lista de encargos: plata y unidades por producto."""
    por_producto = {}
    vendido = pagado = deudores = 0
    for e in encargos:
        vendido += e.total
        pagado += e.pagado
        deudores += 0 if e.esta_pagado else 1
        fila = por_producto.setdefault(e.producto_id, {
            "nombre": e.producto.nombre, "vendidas": 0, "pagadas": 0, "por_cobrar": 0, "por_entregar": 0})
        fila["vendidas"] += e.cantidad
        fila["pagadas"] += e.unidades_pagadas
        fila["por_cobrar"] += e.unidades_por_cobrar
        fila["por_entregar"] += 0 if e.entregado else e.cantidad
    return {
        "vendido": vendido,
        "pagado": pagado,
        "por_cobrar": vendido - pagado,
        "deudores": deudores,
        "productos": sorted(por_producto.values(), key=lambda f: -f["vendidas"]),
    }


def por_cobrar_en_inicio():
    """Para el inicio del panel: cuanto le deben y cuantos encargos, o None si nadie debe."""
    datos = resumen(Encargo.objects.select_related("producto"))
    return datos if datos["deudores"] else None


def _volver(request):
    """A la lista, en la misma pestaña desde la que se apreto el boton."""
    ver = request.POST.get("ver", "")
    url = reverse("gestion:encargos")
    return redirect(f"{url}?ver={ver}" if ver in dict(VISTAS) and ver != "cobrar" else url)


def encargos_lista(request):
    ver = request.GET.get("ver", "cobrar")
    if ver not in dict(VISTAS):
        ver = "cobrar"
    todos = list(Encargo.objects.select_related("producto"))
    if ver == "cobrar":
        # Primero el que debe hace mas tiempo.
        filas = sorted((e for e in todos if not e.esta_pagado), key=lambda e: (e.fecha, e.pk))
    elif ver == "pagados":
        filas = sorted((e for e in todos if e.esta_pagado),
                       key=lambda e: (e.fecha_pago or e.fecha, e.pk), reverse=True)
    else:
        filas = todos
    for e in filas:
        e.cobro = cobro_por_whatsapp(e)
    datos = resumen(todos)
    cuentas = {"cobrar": datos["deudores"], "pagados": len(todos) - datos["deudores"], "todos": len(todos)}
    return render(request, "gestion/encargos_lista.html", {
        "ver": ver,
        "vistas": [{"clave": clave, "nombre": nombre, "n": cuentas[clave]} for clave, nombre in VISTAS],
        "filas": filas,
        "resumen": datos,
        "hay": bool(todos),
    })


def _precios():
    """Precio de lista de cada producto, para proponerlo al elegirlo en el formulario."""
    return {str(pk): precio for pk, precio in Producto.objects.values_list("pk", "precio")}


def _propuesta():
    """Producto y precio con que parte un encargo nuevo.

    Lo mas probable es que el siguiente sea igual al ultimo que anoto. Si es el
    primero, el pan de pascua (por el que se hizo esta pantalla).
    """
    ultimo = Encargo.objects.select_related("producto").order_by("-creado", "-id").first()
    if ultimo:
        return {"producto": ultimo.producto_id, "precio_unitario": ultimo.precio_unitario}
    principales = Producto.objects.filter(variante_de__isnull=True)
    producto = (principales.filter(slug__startswith="pan-de-pascua", visible=True).first()
                or principales.filter(visible=True).first())
    return {"producto": producto.pk, "precio_unitario": producto.precio} if producto else {}


def encargo_form(request, pk=None):
    encargo = get_object_or_404(Encargo, pk=pk) if pk else None
    if request.method == "POST":
        form = EncargoForm(request.POST, instance=encargo)
        if form.is_valid():
            nuevo = encargo is None
            repetido = False
            try:
                with transaction.atomic():
                    guardado = form.save()
            except IntegrityError:
                # Doble toque en "Guardar": esa ficha ya esta anotada y no se
                # anota otra vez. Cualquier otro error de la base sigue de largo.
                guardado = Encargo.objects.filter(ficha=form.cleaned_data["ficha"]).first() if nuevo else None
                if guardado is None:
                    raise
                repetido = True
            if repetido:
                messages.info(request, f"El encargo de «{guardado.cliente}» ya estaba anotado. No se repitió.")
            else:
                estado = "Está pagado." if guardado.esta_pagado else f"Debe ${_pesos(guardado.saldo)}."
                verbo = "anotado" if nuevo else "guardado"
                messages.success(request, f"Encargo de «{guardado.cliente}» {verbo}: "
                                          f"{guardado.cantidad} × {guardado.producto.nombre}, "
                                          f"${_pesos(guardado.total)}. {estado}")
            if nuevo and "otro" in request.POST:
                return redirect("gestion:encargo_nuevo")
            return redirect("gestion:encargos")
    else:
        form = EncargoForm(instance=encargo, initial=None if encargo else _propuesta())
    return render(request, "gestion/encargo_form.html", {
        "form": form,
        "encargo": encargo,
        "titulo": "Editar encargo" if encargo else "Nuevo encargo",
        "precios": _precios(),
    })


@require_POST
def encargo_pagado(request, pk):
    """Marca el encargo como pagado completo. Repetirlo no cambia nada."""
    with transaction.atomic():
        # Se bloquea solo la fila del encargo (sin traer el producto): dos
        # toques seguidos en "Pagó" se atienden uno despues del otro.
        encargo = get_object_or_404(Encargo.objects.select_for_update(), pk=pk)
        faltaba = encargo.saldo
        if faltaba:
            encargo.pagado = encargo.total
            encargo.fecha_pago = timezone.localdate()
            encargo.save(update_fields=["pagado", "fecha_pago", "actualizado"])
    if faltaba:
        messages.success(request, f"«{encargo.cliente}» pagó los ${_pesos(faltaba)} que faltaban. Quedó al día.")
    else:
        messages.info(request, f"«{encargo.cliente}» ya estaba al día.")
    return _volver(request)


@require_POST
def encargo_entregado(request, pk):
    """Marca o desmarca la entrega sin abrir el formulario."""
    encargo = get_object_or_404(Encargo, pk=pk)
    encargo.entregado = not encargo.entregado
    encargo.save(update_fields=["entregado", "actualizado"])
    if encargo.entregado:
        messages.success(request, f"Encargo de «{encargo.cliente}» marcado como entregado.")
    else:
        messages.info(request, f"Encargo de «{encargo.cliente}» quedó como sin entregar.")
    return _volver(request)


@require_POST
def encargo_eliminar(request, pk):
    encargo = get_object_or_404(Encargo, pk=pk)
    cliente = encargo.cliente
    encargo.delete()
    messages.success(request, f"Encargo de «{cliente}» eliminado.")
    return _volver(request)
