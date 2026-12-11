import json
import uuid
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_POST

from . import box as arma_box
from . import fichas_seo, pagos, seo
from .email_utils import send_checkout_emails, send_contact_email, send_corporate_email
from .forms import CheckoutForm, ContactoForm, CorporativoForm
from .models import (
    BeneficioDiferencial,
    CampanaEspecial,
    CategoriaProducto,
    Opcion,
    Pedido,
    PedidoItem,
    PreguntaFrecuente,
    Producto,
    RedireccionProducto,
    Testimonio,
)



def _parse_linea(linea):
    """'15-3-8' -> (15, (3, 8)): producto 15 con las opciones 3 y 8.

    El carrito se indexa por LINEA y no por producto: diez alfajores de
    chocolate y diez de chocolate blanco son dos lineas del mismo producto.
    Un carrito viejo, con claves "15", sigue valiendo (linea sin opciones).
    """
    try:
        partes = [int(x) for x in str(linea).split("-")]
    except (TypeError, ValueError):
        return None
    if not partes or any(x <= 0 for x in partes):
        return None
    return partes[0], tuple(sorted(set(partes[1:])))


def _clave_linea(pid, opcion_ids=()):
    return "-".join(str(x) for x in [pid, *sorted(opcion_ids)])


def _resolver_linea(linea):
    """Valida lo que pide el cliente contra lo que el producto ofrece.

    Devuelve (producto, clave normalizada) o (None, None). Una opcion que el
    producto no ofrece invalida la linea; un grupo sin elegir (el enlace
    "Agregar y ver carrito" no manda nada) toma la primera opcion del grupo,
    que es la misma que la tarjeta muestra marcada.
    """
    parsed = _parse_linea(linea)
    if not parsed:
        return None, None
    pid, pedidas = parsed
    producto = Producto.objects.filter(pk=pid).prefetch_related("opciones").first()
    if not producto:
        return None, None
    ofrecidas = {op.id: op for op in producto.opciones.all() if op.activa}
    if any(oid not in ofrecidas for oid in pedidas):
        return None, None
    elegidas = [ofrecidas[oid] for oid in pedidas]
    tipos = [op.tipo for op in elegidas]
    if len(tipos) != len(set(tipos)):
        return None, None  # dos coberturas en la misma linea
    for tipo, _etiqueta, opciones in producto.grupos_opciones():
        if tipo not in tipos:
            elegidas.append(opciones[0])
    return producto, _clave_linea(pid, [op.id for op in elegidas])


def _clave_o_vacia(linea):
    parsed = _parse_linea(linea)
    return _clave_linea(*parsed) if parsed else ""


def _get_cart(request):
    """Obtiene el carrito de sesion con cantidades enteras positivas."""
    raw_cart = request.session.get("cart", {})
    cart = {}
    for linea, qty in raw_cart.items():
        parsed = _parse_linea(linea)
        try:
            qty_int = int(qty)
        except (TypeError, ValueError):
            continue
        if parsed and qty_int > 0:
            cart[_clave_linea(*parsed)] = qty_int
    return cart


def _minimo():
    """Unidades minimas por producto. La venta es por volumen."""
    return max(1, int(getattr(settings, "MINIMO_UNIDADES", 1)))


def _minimo_linea(pid):
    """Minimo de la linea: el del producto si lo tiene (tortas desde 1)."""
    parsed = _parse_linea(pid)
    if parsed:
        minimo = Producto.objects.filter(pk=parsed[0]).values_list("minimo", flat=True).first()
        if minimo:
            return minimo
    return _minimo()


def _sumar_al_carrito(cart, pid):
    """Un producto entra al carrito CON el minimo puesto, no de a uno.

    Si entrara con 1, el cliente veria "1" en el carrito y recien se enteraria
    del minimo al pagar. Entrar ya en el minimo hace visible la regla en el
    momento en que agrega.
    """
    minimo = _minimo_linea(pid)
    cart[pid] = max(minimo, cart.get(pid, 0) + 1)
    return cart[pid]


def _restar_del_carrito(cart, pid):
    """Bajar del minimo saca el producto: no existe un carrito con 9."""
    if pid not in cart:
        return 0
    if cart[pid] - 1 >= _minimo_linea(pid):
        cart[pid] -= 1
        return cart[pid]
    del cart[pid]
    return 0


def _save_cart(request, cart):
    request.session["cart"] = cart
    request.session.modified = True


def _build_cart_items(cart):
    lineas = {clave: _parse_linea(clave) for clave in cart}
    products_map = {p.pk: p for p in Producto.objects.filter(pk__in=[pid for pid, _ in lineas.values()])
                    .prefetch_related("opciones", "precios_combinacion")}
    opciones_map = Opcion.objects.in_bulk([oid for _, ops in lineas.values() for oid in ops])
    items = []
    total = 0

    for clave, cantidad in cart.items():
        pid, opcion_ids = lineas[clave]
        producto = products_map.get(pid)
        opciones = [opciones_map[oid] for oid in opcion_ids if oid in opciones_map]
        if not producto or len(opciones) != len(opcion_ids):
            continue
        precio_unitario = producto.precio_para(opcion_ids)
        subtotal = precio_unitario * cantidad
        total += subtotal
        items.append(
            {
                "linea": clave,
                "producto": producto,
                "opciones": opciones,
                "detalle": " · ".join(f"{op.get_tipo_display()}: {op.nombre}" for op in opciones),
                "pide_nota": producto.pide_nota,
                "precio_unitario": precio_unitario,
                "cantidad": cantidad,
                "subtotal": subtotal,
            }
        )

    return items, total


def _subtotal_de(productos, clave):
    return next((item["subtotal"] for item in productos if item["linea"] == clave), 0)


def _format_money(value):
    amount = Decimal(value or 0)
    return f"${amount:,.0f}".replace(",", ".")


def _shipping_cost_for_delivery(delivery_type):
    if delivery_type == CheckoutForm.TIPO_ENTREGA_DESPACHO:
        return int(getattr(settings, "SHIPPING_COST", 0))
    return 0


def _box_cost_for(cantidad_cajas):
    return int(getattr(settings, "BOX_PRICE", 0)) * cantidad_cajas


def _build_order_whatsapp_url(pedido):
    base_url = getattr(settings, "WHATSAPP_URL", "").strip()
    if not base_url:
        return ""

    delivery_label = "Retiro en punto" if pedido.tipo_entrega == Pedido.TIPO_ENTREGA_RETIRO else "Despacho a domicilio"
    total = f"${int(pedido.total):,}".replace(",", ".")
    message = (
        f"Hola {settings.BRAND_NAME}, hice el pedido #{pedido.id} por {total}. "
        f"Te envío el comprobante de transferencia para coordinar {delivery_label.lower()}."
    )
    parsed = urlparse(base_url)
    query = dict(parse_qsl(parsed.query))
    query["text"] = message
    return urlunparse(parsed._replace(query=urlencode(query)))


@ensure_csrf_cookie
def home(request):
    # prefetch: cada tarjeta lee sus opciones y sus precios por combinacion para
    # el "desde $X". Sin esto eran 60 consultas extra en la portada (16-10-2026).
    _con_precios = ("opciones", "precios_combinacion")
    destacados = (Producto.objects.filter(visible=True, destacado=True, variante_de__isnull=True)
                  .select_related("categoria").prefetch_related(*_con_precios)[:4])
    if not destacados:
        destacados = (Producto.objects.filter(visible=True).select_related("categoria")
                      .prefetch_related(*_con_precios)[:4])

    # Slides del hero (carrusel): destacados con imagen
    hero_items = [p for p in destacados if p.imagen][:4]
    # Grilla "Nuestros productos"
    grilla = (Producto.objects.filter(visible=True, variante_de__isnull=True)
              .select_related("categoria").prefetch_related(*_con_precios)[:12])

    beneficios = BeneficioDiferencial.objects.filter(activo=True)[:4]
    testimonios = Testimonio.objects.filter(activo=True, destacado=True)[:3]
    # producto__isnull: las preguntas de un producto viven en SU ficha. Sin
    # este filtro se colaban en la portada y la respondian fuera de contexto.
    faqs = PreguntaFrecuente.objects.filter(activa=True, producto__isnull=True)[:6]
    campanas = CampanaEspecial.objects.filter(activa=True)[:2]

    return render(
        request,
        "home.html",
        {
            "destacados": destacados,
            "hero_items": hero_items,
            "grilla": grilla,
            "beneficios": beneficios,
            "testimonios": testimonios,
            "faqs": faqs,
            "campanas": campanas,
        },
    )


@ensure_csrf_cookie
def productos(request):
    # Las variantes (la cobertura del alfajor, por ejemplo) no se listan
    # sueltas: se eligen dentro de la ficha de su producto principal. Si no,
    # el mismo alfajor aparece dos veces en el catalogo.
    productos_qs = (Producto.objects.filter(visible=True, variante_de__isnull=True)
                    .select_related("categoria")
                    .prefetch_related("opciones", "precios_combinacion"))
    categorias = CategoriaProducto.objects.filter(activa=True, productos__visible=True).distinct()

    query = (request.GET.get("q") or "").strip()
    categoria_slug = (request.GET.get("categoria") or "").strip()
    solo_destacados = (request.GET.get("destacados") or "").strip() == "1"

    if query:
        productos_qs = productos_qs.filter(nombre__icontains=query)
    if categoria_slug:
        productos_qs = productos_qs.filter(categoria__slug=categoria_slug)
    if solo_destacados:
        productos_qs = productos_qs.filter(destacado=True)

    productos_qs = productos_qs.order_by("orden", "nombre")
    schema = seo.schema_catalogo(list(productos_qs))

    return render(
        request,
        "productos.html",
        {
            "productos": productos_qs,
            "categorias": categorias,
            "filtro_q": query,
            "filtro_categoria": categoria_slug,
            "filtro_destacados": solo_destacados,
            "schema": schema,
            "minimo_box": arma_box.minimo_box(),
            "precio_caja": arma_box.precio_caja(),
        },
    )


def corporativo(request):
    if request.method == "POST":
        form = CorporativoForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            sent = send_corporate_email(data)
            if sent:
                messages.success(request, "Tu solicitud fue enviada. Te contactaremos pronto.")
                return redirect("corporativo")
            messages.error(
                request,
                "No pudimos enviar tu solicitud ahora. Intenta nuevamente o escríbenos al correo comercial.",
            )
        else:
            messages.error(request, "Revisa los datos del formulario.")
    else:
        form = CorporativoForm()

    return render(request, "corporativo.html", {
        "form": form,
        "schema_migas": seo.schema_migas(("Venta corporativa", reverse("corporativo"))),
        "whatsapp_corporativo": _whatsapp_con_texto(
            f"Hola {settings.BRAND_NAME}, quiero cotizar dulces corporativos para mi empresa."),
    })


def por_mayor(request):
    """Compra por mayor (01-12-2026, tanda SEO semanal).

    Las busquedas "alfajores / cuchuflis / barquillos por mayor" se repartian
    entre cuatro fichas y el catalogo, y ninguna las ganaba (13 impresiones y 0
    clics en 28 dias, Search Console). Esta pagina responde la pregunta propia
    de quien compra cantidad para su negocio o su evento: que se vende por
    mayor, desde cuantas unidades, a que precio, como se paga y como llega.

    Solo los dulces del box (en_box): la torta se vende por torta y el pan de
    pascua no tiene precio por cantidad confirmado. El minimo de cada uno sale
    de fichas_seo.por_mayor_desde (20, o mas si su minimo de venta es mayor) y
    el precio de la base, el mismo del carrito: nada escrito a mano.
    """
    productos = list(Producto.objects.filter(visible=True, disponible=True, variante_de__isnull=True,
                                             en_box=True)
                     .prefetch_related("precios_combinacion").order_by("orden", "nombre"))
    # 11-12-2026: "cuchuflis por mayor" tiene 1.000 busquedas al mes (OpenSEO), mas
    # que alfajores y barquillos por mayor juntos, y Google la mostraba en /productos/.
    # Los cuchuflis van primero; el resto, en el orden que la duena dejo en el panel
    # (sort es estable).
    productos.sort(key=lambda p: not (p.slug or "").startswith("cuchuflis"))
    for p in productos:
        p.unidad_venta = fichas_seo.unidad_de_venta(p)
        p.por_mayor = fichas_seo.por_mayor_desde(p)
    preguntas = fichas_seo.preguntas_por_mayor(productos)
    return render(request, "por_mayor.html", {
        "productos_por_mayor": productos,
        "por_mayor_propios": fichas_seo.por_mayor_propios(productos),
        "preguntas": preguntas,
        "schema": seo.schema_por_mayor(productos, preguntas),
        "whatsapp_por_mayor": _whatsapp_con_texto(
            f"Hola {settings.BRAND_NAME}, quiero hacer un pedido por mayor."),
    })


def contacto(request):
    if request.method == "POST":
        form = ContactoForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            sent = send_contact_email(data)
            if sent:
                messages.success(request, "Tu mensaje fue enviado. Te responderemos pronto.")
                return redirect("contacto")
            messages.error(
                request,
                "No pudimos enviar tu mensaje ahora. Intenta nuevamente o escríbenos al correo comercial.",
            )
        else:
            messages.error(request, "Corrige los campos marcados y vuelve a intentar.")
    else:
        form = ContactoForm()

    return render(request, "contacto.html", {"form": form, "schema_migas": seo.schema_migas(("Contacto", reverse("contacto")))})


def agregar_al_carrito(request, linea):
    producto, clave = _resolver_linea(linea)
    if not producto:
        raise Http404("Producto no encontrado")
    if not producto.visible or not producto.disponible:
        messages.error(request, "Este producto no está disponible por ahora.")
        return redirect("productos")
    cart = _get_cart(request)
    _sumar_al_carrito(cart, clave)
    _save_cart(request, cart)
    return redirect("carrito")


def _notas(request):
    return dict(request.session.get("notas_linea", {}) or {})


@ensure_csrf_cookie
def mostrar_carrito(request):
    cart = _get_cart(request)
    productos, total = _build_cart_items(cart)
    notas = _notas(request)
    for item in productos:
        item["nota"] = notas.get(item["linea"], "")
    boxes = arma_box.build_boxes(arma_box.get_boxes(request))
    total += sum(caja["total"] for caja in boxes)
    return render(request, "carrito.html", {
        "productos": productos, "boxes": boxes, "total": total,
        "minimo_box": arma_box.minimo_box(),
        "minimo_box_total": arma_box.minimo_total(),
    })


def checkout(request):
    cart = _get_cart(request)
    boxes = arma_box.build_boxes(arma_box.get_boxes(request))
    if not cart and not boxes:
        return redirect("carrito")
    # Minimo del box (11-11-2026): en el carrito se puede bajar de a uno, asi
    # que un box puede llegar aca bajo el minimo. No se cobra: vuelve al carrito.
    bajo_minimo = [caja for caja in boxes if caja["falta"]]
    if bajo_minimo:
        for caja in bajo_minimo:
            messages.error(request, f"Tu box #{caja['numero']} debe sumar al menos "
                                    f"${fichas_seo._pesos(arma_box.minimo_total())}: "
                                    f"te faltan ${fichas_seo._pesos(caja['falta'])}.")
        return redirect("carrito")

    productos, subtotal = _build_cart_items(cart)
    # Minimo por linea (15-11-2026). El carrito solo deja entrar y bajar
    # respetando el minimo, pero el minimo de un producto puede SUBIR con el
    # carrito ya armado: los cuchuflis pasaron de bolsita (desde 10) a unidad
    # (desde 30), y "10" en un carrito viejo dejo de ser 10 bolsitas para ser 10
    # cuchuflis. Esa linea no se cobra asi: sube al minimo y vuelve al carrito,
    # para que el cliente vea la cantidad y el total antes de pagar.
    cortas = [item for item in productos if item["cantidad"] < item["producto"].minimo_efectivo()]
    if cortas:
        for item in cortas:
            minimo = item["producto"].minimo_efectivo()
            cart[item["linea"]] = minimo
            messages.warning(request, f"{item['producto'].nombre} se vende desde {minimo} unidades: "
                                      f"dejamos {minimo} en tu carrito. Revísalo antes de pagar.")
        _save_cart(request, cart)
        return redirect("carrito")
    # Las lineas de cada box entran al pedido marcadas con su numero de caja:
    # la duena tiene que saber que va junto en la misma caja.
    for caja in boxes:
        for item in caja["items"]:
            prefijo = f"Box #{caja['numero']}"
            productos.append({**item, "detalle": f"{prefijo} · {item['detalle']}" if item["detalle"] else prefijo})
        subtotal += caja["subtotal"]
    box_cost = arma_box.precio_caja() * len(boxes)
    if not productos:
        _save_cart(request, {})
        messages.error(request, "Algunos productos ya no están disponibles. Tu carrito fue actualizado.")
        return redirect("carrito")

    current_delivery_type = CheckoutForm.TIPO_ENTREGA_RETIRO
    if request.method == "POST":
        current_delivery_type = request.POST.get("tipo_entrega") or CheckoutForm.TIPO_ENTREGA_RETIRO
    shipping_cost = _shipping_cost_for_delivery(current_delivery_type)
    # El pedido normal no paga caja: va en bolsa (lo pidio la duena el 14-09).
    # Solo cada "Arma tu box" suma su caja.
    total = subtotal + shipping_cost + box_cost

    tarjeta = pagos.tarjeta_activa()
    if request.method == "POST":
        form = CheckoutForm(request.POST, tarjeta=tarjeta)
        if form.is_valid():
            data = form.cleaned_data
            shipping_cost = _shipping_cost_for_delivery(data["tipo_entrega"])
            total = subtotal + shipping_cost + box_cost
            con_tarjeta = tarjeta and data["metodo_pago"] == CheckoutForm.PAGO_MERCADOPAGO
            pedido = Pedido.objects.create(
                metodo_pago=Pedido.PAGO_MERCADOPAGO if con_tarjeta else Pedido.PAGO_TRANSFERENCIA,
                nombre_cliente=data["nombre"],
                email_cliente=data["email"],
                telefono=data["telefono"],
                tipo_entrega=data["tipo_entrega"],
                comuna_sector=data["comuna_sector"],
                direccion=data["direccion"],
                costo_despacho=shipping_cost,
                cantidad_cajas=len(boxes),
                costo_caja=box_cost,
                comentario_ocasion=data["comentario_ocasion"],
                total=total,
            )

            notas = _notas(request)
            for item in productos:
                nota = notas.get(item.get("linea"), "").strip() if item.get("pide_nota") else ""
                if nota:
                    item["detalle"] = f"{item['detalle']} · Nota: {nota}" if item["detalle"] else f"Nota: {nota}"
                PedidoItem.objects.create(
                    pedido=pedido,
                    producto=item["producto"],
                    cantidad=item["cantidad"],
                    precio=item["precio_unitario"],
                    detalle=item["detalle"][:200],
                )
            request.session["notas_linea"] = {}
            _recordar_pedido(request, pedido)
            _save_cart(request, {})
            arma_box.save_boxes(request, [])

            if con_tarjeta:
                # Con tarjeta todavia NO es una venta: los correos salen cuando
                # Mercado Pago confirma el pago (vuelta o aviso), no antes. Asi la
                # duena no prepara pedidos que nadie pago.
                try:
                    return redirect(pagos.iniciar_pago(pedido, request))
                except pagos.PagoNoDisponible as exc:
                    messages.error(request, f"{exc} Tu pedido quedó guardado: puedes reintentar "
                                            "con tarjeta o pagarlo por transferencia.")
                    return redirect("checkout_exito", clave=pedido.clave)

            delivery = send_checkout_emails(pedido=pedido, items=productos)
            if not (delivery["customer_ok"] and delivery["internal_ok"]):
                messages.warning(request, "Tu pedido fue guardado, pero hubo un problema al enviar correos.")
            return redirect("checkout_exito", clave=pedido.clave)
        messages.error(request, "Revisa los campos del formulario para continuar.")
    else:
        form = CheckoutForm(initial={"tipo_entrega": CheckoutForm.TIPO_ENTREGA_RETIRO,
                                     "metodo_pago": (CheckoutForm.PAGO_MERCADOPAGO if tarjeta
                                                     else CheckoutForm.PAGO_TRANSFERENCIA)},
                            tarjeta=tarjeta)

    return render(
        request,
        "checkout.html",
        {
            "productos": productos,
            "subtotal": subtotal,
            "shipping_cost": shipping_cost,
            "boxes": boxes,
            "box_cost": box_cost,
            "total": total,
            "pickup_point_label": getattr(settings, "PICKUP_POINT_LABEL", ""),
            "form": form,
            "tarjeta": tarjeta,
            "costo_despacho_domicilio": int(getattr(settings, "SHIPPING_COST", 0)),
            "subtotal_con_box": subtotal + box_cost,
            "whatsapp_carrito_url": reverse("carrito_whatsapp"),
        },
    )


def _recordar_pedido(request, pedido):
    """Guarda en la sesion los pedidos que hizo ESTE navegador (para la ruta vieja por id)."""
    propios = [int(x) for x in request.session.get("pedidos_propios", []) if str(x).isdigit()]
    propios = (propios + [pedido.id])[-10:]
    request.session["pedidos_propios"] = propios


def checkout_exito(request, clave):
    pedido = get_object_or_404(Pedido, clave=clave)
    delivery_label = "Retiro en punto" if pedido.tipo_entrega == Pedido.TIPO_ENTREGA_RETIRO else "Despacho a domicilio"
    context = {
        "pedido_id": pedido.id,
        "pedido": pedido,
        "delivery_label": delivery_label,
        "shipping_cost_formatted": _format_money(pedido.costo_despacho),
        "box_cost_formatted": _format_money(pedido.costo_caja),
        "total_formatted": _format_money(pedido.total),
        "whatsapp_order_url": _build_order_whatsapp_url(pedido),
        # Tarjeta sin pago confirmado: la pagina ofrece reintentar o pasar a transferencia.
        "tarjeta_sin_pagar": pedido.es_tarjeta and not pedido.pagado,
        "tarjeta_activa": pagos.tarjeta_activa(),
    }
    return render(request, "checkout_exito.html", context)


def checkout_exito_por_id(request, pedido_id):
    """La direccion vieja (/checkout/exito/<id>/) solo sirve en el navegador que hizo el pedido.

    Antes cualquiera podia recorrer los ids y ver la comuna, la ocasion y el
    total de pedidos ajenos. Ahora la pagina vive en /checkout/exito/<clave>/.
    """
    if pedido_id not in request.session.get("pedidos_propios", []):
        raise Http404("Pedido no encontrado")
    pedido = get_object_or_404(Pedido, pk=pedido_id)
    return redirect("checkout_exito", clave=pedido.clave)


def _items_del_pedido(pedido):
    """Las lineas guardadas, con la forma que esperan los correos del checkout."""
    return [{
        "producto": item.producto,
        "cantidad": item.cantidad,
        "precio_unitario": item.precio,
        "subtotal": item.precio * item.cantidad,
        "detalle": item.detalle,
    } for item in pedido.items.select_related("producto").order_by("id")]


def _marcar_pagado(pedido, pago):
    """Marca el pedido pagado UNA sola vez y recien ahi avisa por correo.

    La vuelta del cliente y el aviso de Mercado Pago pueden llegar casi juntos:
    el update condicionado hace que solo uno de los dos mande los correos.
    """
    marcados = (Pedido.objects.filter(pk=pedido.pk).exclude(estado_pago=Pedido.ESTADO_PAGADO)
                .update(estado_pago=Pedido.ESTADO_PAGADO, pago_referencia=pago["id"][:64],
                        pagado_en=timezone.now()))
    pedido.refresh_from_db()
    if marcados:
        send_checkout_emails(pedido=pedido, items=_items_del_pedido(pedido))
    return marcados


def _pedido_por_referencia(referencia):
    try:
        return Pedido.objects.filter(clave=uuid.UUID(str(referencia))).first()
    except (ValueError, TypeError):
        return None


def pago_mercadopago_retorno(request):
    """Vuelta del cliente desde Mercado Pago.

    El estado que trae la URL (?status=approved) lo puede escribir cualquiera a
    mano: solo sirve para elegir el mensaje. El pedido se marca pagado despues de
    preguntarle a Mercado Pago por ese pago (pagos.consultar_pago).
    """
    pedido = _pedido_por_referencia(request.GET.get("external_reference"))
    if pedido is None:
        messages.error(request, "No encontramos ese pedido. Si pagaste, escríbenos por WhatsApp.")
        return redirect("carrito")

    payment_id = request.GET.get("payment_id") or request.GET.get("collection_id") or ""
    estado_url = (request.GET.get("status") or request.GET.get("collection_status") or "").lower()
    if pedido.pagado:
        messages.success(request, "¡Pago confirmado! Ya estamos preparando tu pedido.")
        return redirect("checkout_exito", clave=pedido.clave)

    try:
        pago = pagos.consultar_pago(payment_id) if payment_id and payment_id != "null" else None
    except pagos.PagoNoDisponible:
        # Ante la duda NO se da por pagado: es peor entregar sin cobrar. El aviso
        # de Mercado Pago lo va a marcar apenas su API responda.
        messages.warning(request, "No pudimos confirmar el pago todavía. Si el cargo aparece en tu "
                                  "tarjeta, escríbenos por WhatsApp y lo revisamos.")
        return redirect("checkout_exito", clave=pedido.clave)

    if pagos.pago_cubre_pedido(pago, pedido):
        _marcar_pagado(pedido, pago)
        messages.success(request, "¡Pago confirmado! Ya estamos preparando tu pedido.")
    elif (pago and pago["estado"] in ("pending", "in_process")) or estado_url in ("pending", "in_process"):
        messages.info(request, "Tu pago quedó pendiente en Mercado Pago. Te avisamos por correo al confirmarse.")
    else:
        Pedido.objects.filter(pk=pedido.pk, estado_pago=Pedido.ESTADO_PENDIENTE).update(
            estado_pago=Pedido.ESTADO_RECHAZADO)
        messages.error(request, "El pago no se completó. Puedes intentarlo de nuevo o pagar por transferencia.")
    return redirect("checkout_exito", clave=pedido.clave)


@csrf_exempt  # Mercado Pago avisa con un POST desde su servidor, sin nuestro token.
def pago_mercadopago_aviso(request):
    """Aviso (webhook) de Mercado Pago: cubre al cliente que paga y cierra la pestaña.

    No se le cree al aviso: trae solo el id del pago, y con ese id se le
    pregunta a la API de Mercado Pago (con nuestro token) si esta aprobado, de
    que pedido es y cuanto se cobro.
    """
    tipo = request.GET.get("type") or request.GET.get("topic") or ""
    payment_id = request.GET.get("data.id") or request.GET.get("id") or ""
    if request.body:
        try:
            cuerpo = json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            cuerpo = {}
        if isinstance(cuerpo, dict):
            tipo = cuerpo.get("type") or cuerpo.get("topic") or tipo
            datos = cuerpo.get("data") if isinstance(cuerpo.get("data"), dict) else {}
            payment_id = str(datos.get("id") or payment_id)
    if tipo != "payment" or not str(payment_id).isdigit():
        return HttpResponse(status=200)  # otros avisos (merchant_order, etc.) no se usan
    if not pagos.tarjeta_activa():
        return HttpResponse(status=200)
    try:
        pago = pagos.consultar_pago(payment_id)
    except pagos.PagoNoDisponible:
        return HttpResponse(status=503)  # Mercado Pago reintenta el aviso mas tarde
    pedido = _pedido_por_referencia(pago["referencia"]) if pago else None
    if pedido and pagos.pago_cubre_pedido(pago, pedido):
        _marcar_pagado(pedido, pago)
    return HttpResponse(status=200)


def _pedido_con_tarjeta_sin_pagar(clave):
    pedido = get_object_or_404(Pedido, clave=clave)
    if not pedido.es_tarjeta or pedido.pagado:
        return None, pedido
    return pedido, pedido


@require_POST
def pago_reintentar(request, clave):
    pedido, cualquiera = _pedido_con_tarjeta_sin_pagar(clave)
    if pedido is None:
        return redirect("checkout_exito", clave=cualquiera.clave)
    try:
        return redirect(pagos.iniciar_pago(pedido, request))
    except pagos.PagoNoDisponible as exc:
        messages.error(request, f"{exc} Puedes pagar por transferencia.")
        return redirect("checkout_exito", clave=pedido.clave)


@require_POST
def pago_por_transferencia(request, clave):
    """El cliente que no pudo pagar con tarjeta pasa su pedido a transferencia."""
    pedido, cualquiera = _pedido_con_tarjeta_sin_pagar(clave)
    if pedido is None:
        return redirect("checkout_exito", clave=cualquiera.clave)
    Pedido.objects.filter(pk=pedido.pk).update(metodo_pago=Pedido.PAGO_TRANSFERENCIA,
                                               estado_pago=Pedido.ESTADO_PENDIENTE)
    pedido.refresh_from_db()
    delivery = send_checkout_emails(pedido=pedido, items=_items_del_pedido(pedido))
    if not (delivery["customer_ok"] and delivery["internal_ok"]):
        messages.warning(request, "Tu pedido fue guardado, pero hubo un problema al enviar correos.")
    else:
        messages.success(request, "Listo: tu pedido quedó para pagar por transferencia.")
    return redirect("checkout_exito", clave=pedido.clave)


def _whatsapp_carrito_url(request):
    """Link de WhatsApp con el carrito ACTUAL escrito (11-12-2026).

    Para quien llega al carrito y no quiere pagar en linea: le escribe a la
    duena con los productos, cantidades y total ya puestos, por el canal donde
    ella ya vende. Se arma al hacer clic, asi nunca queda viejo.
    """
    base_url = getattr(settings, "WHATSAPP_URL", "").strip()
    if not base_url:
        return ""
    productos, subtotal = _build_cart_items(_get_cart(request))
    boxes = arma_box.build_boxes(arma_box.get_boxes(request))
    lineas = [f"Hola {settings.BRAND_NAME}, quiero hacer este pedido:"]
    for item in productos:
        detalle = f" ({item['detalle']})" if item["detalle"] else ""
        lineas.append(f"- {item['producto'].nombre}{detalle} x {item['cantidad']}: {_format_money(item['subtotal'])}")
    for caja in boxes:
        contenido = ", ".join(f"{it['producto'].nombre} x {it['cantidad']}" for it in caja["items"])
        lineas.append(f"- Box #{caja['numero']} ({contenido}): {_format_money(caja['total'])}")
    total = subtotal + sum(caja["total"] for caja in boxes)
    if productos or boxes:
        lineas.append(f"Total sin despacho: {_format_money(total)}")
        lineas.append("Me confirman disponibilidad y cómo lo recibo. Gracias!")
    else:
        lineas = [f"Hola {settings.BRAND_NAME}, quiero hacer un pedido."]
    parsed = urlparse(base_url)
    query = dict(parse_qsl(parsed.query))
    query["text"] = "\n".join(lineas)
    return urlunparse(parsed._replace(query=urlencode(query)))


def carrito_whatsapp(request):
    url = _whatsapp_carrito_url(request)
    return redirect(url) if url else redirect("carrito")


def quitar_carrito(request, linea):
    cart = _get_cart(request)
    pid = _clave_o_vacia(linea)
    if pid in cart:
        _restar_del_carrito(cart, pid)
        _save_cart(request, cart)
    return redirect("carrito")


@require_POST
def agregar_carrito_ajax(request, linea):
    producto, pid = _resolver_linea(linea)
    if not producto:
        return JsonResponse({"ok": False, "error": "Producto no encontrado"}, status=404)
    if not producto.visible or not producto.disponible:
        return JsonResponse({"ok": False, "error": "Producto no disponible"}, status=400)
    cart = _get_cart(request)
    _sumar_al_carrito(cart, pid)
    _save_cart(request, cart)

    productos, total = _build_cart_items(cart)
    item_subtotal = _subtotal_de(productos, pid)
    qty = cart.get(pid, 0)

    return JsonResponse(
        {
            "ok": True,
            "linea": pid,
            "cart_count": sum(cart.values()) + arma_box.unidades(arma_box.get_boxes(request)),
            "qty": qty,
            "item_subtotal": float(item_subtotal),
            "total": float(total),
        }
    )


@require_POST
def decrementar_carrito_ajax(request, linea):
    cart = _get_cart(request)
    pid = _clave_o_vacia(linea)
    if pid in cart:
        _restar_del_carrito(cart, pid)
        _save_cart(request, cart)

    productos, total = _build_cart_items(cart)
    qty = cart.get(pid, 0)
    item_subtotal = _subtotal_de(productos, pid)

    return JsonResponse(
        {
            "ok": True,
            "cart_count": sum(cart.values()) + arma_box.unidades(arma_box.get_boxes(request)),
            "qty": qty,
            "item_subtotal": float(item_subtotal),
            "total": float(total),
        }
    )


def carrito_json(request):
    cart = _get_cart(request)
    count = sum(cart.values()) + arma_box.unidades(arma_box.get_boxes(request))
    return JsonResponse({"ok": True, "cart": cart, "cart_count": count})


@require_POST
def eliminar_carrito_ajax(request, linea):
    cart = _get_cart(request)
    cart.pop(_clave_o_vacia(linea), None)
    _save_cart(request, cart)

    _, total = _build_cart_items(cart)
    return JsonResponse(
        {
            "ok": True,
            "cart_count": sum(cart.values()) + arma_box.unidades(arma_box.get_boxes(request)),
            "qty": 0,
            "item_subtotal": 0,
            "total": float(total),
        }
    )


def _redirigir_borrado(request, **filtro):
    """301 de la direccion de un producto borrado desde el panel, o None.

    Mismo criterio que la direccion vieja con numero: Google traspasa lo que
    ya tenia y la visita no cae en un 404. El destino lo eligio quien borro.
    """
    redireccion = RedireccionProducto.objects.select_related("destino").filter(**filtro).first()
    if redireccion is None:
        return None
    destino = redireccion.url_destino()
    if request.META.get("QUERY_STRING"):
        destino += "?" + request.META["QUERY_STRING"]
    return redirect(destino, permanent=True)


@ensure_csrf_cookie
def producto_detalle(request, pk):
    producto = Producto.objects.prefetch_related("opciones").filter(pk=pk).first()
    if producto is None:
        respuesta = None if request.GET.get("modal") == "1" else _redirigir_borrado(request, pk_antiguo=pk)
        if respuesta:
            return respuesta
        raise Http404("Producto no encontrado")
    # Fotos extra en el orden en que se subieron (no hay campo de orden).
    ctx = {"p": producto, "imagenes": producto.imagenes.order_by("pk"), "schema": seo.schema_producto(producto),
           "preguntas": producto.preguntas.filter(activa=True)[:8]}

    if request.GET.get("modal") == "1":
        return render(request, "partials/producto_detalle.html", ctx)
    # La ficha vive en /productos/<slug>/. La direccion vieja con numero
    # redirige para siempre (301): Google traspasa lo que ya tenia ganado.
    if producto.slug:
        destino = producto.get_absolute_url()
        if request.META.get("QUERY_STRING"):
            destino += "?" + request.META["QUERY_STRING"]
        return redirect(destino, permanent=True)
    return render(request, "producto_detalle_page.html", ctx)


@ensure_csrf_cookie
def producto_ficha(request, slug):
    # precios_combinacion: la torta responde "¿cuánto vale?" con un precio por
    # combinacion (fichas_seo._texto_precios); sin esto eran 2 consultas por fila.
    producto = (Producto.objects.prefetch_related("opciones", "precios_combinacion")
                .filter(slug=slug, variante_de__isnull=True).first())
    if producto is None:
        # Un producto borrado desde el panel deja su direccion apuntando a otro
        # lado (RedireccionProducto). Una direccion que nunca existio, 404.
        respuesta = _redirigir_borrado(request, slug=slug)
        if respuesta:
            return respuesta
        raise Http404("Producto no encontrado")
    # Un producto OCULTO sigue respondiendo 200 (vuelve en su temporada sin
    # perder nada), pero la plantilla le pone noindex: ver producto_detalle_page.
    # Los otros productos del catalogo, enlazados desde la ficha: antes una
    # ficha no enlazaba a ninguna otra, y las que solo llegaban por el sitemap
    # quedaron "descubiertas, sin indexar".
    relacionados = list(Producto.objects.filter(visible=True, variante_de__isnull=True)
                        .exclude(pk=producto.pk).prefetch_related("precios_combinacion")
                        .order_by("orden", "nombre"))
    # 03-12-2026: mientras se reciben pedidos de Navidad, el pan de pascua va
    # PRIMERO en las otras fichas (antes, ultimo del catalogo, no salia en
    # ninguna). Es la ficha con mejor clic del sitio y el producto de diciembre.
    # Se ordena en Python sobre la misma consulta: son pocos productos y no suma
    # consultas; fuera de temporada queda el orden del catalogo.
    from . import temporada
    oferta = temporada.oferta_navidad()
    slug_pan = oferta["pan"].get("slug") if oferta and not oferta["cerrado"] else None
    if slug_pan:
        relacionados.sort(key=lambda r: r.slug != slug_pan)
    ctx = {"p": producto, "imagenes": producto.imagenes.order_by("pk"), "schema": seo.schema_producto(producto),
           "preguntas": fichas_seo.preguntas(producto),
           "seo_titulo": fichas_seo.titulo(producto),
           "seo_descripcion": fichas_seo.descripcion(producto),
           "h1_ficha": fichas_seo.h1(producto),
           "parrafos_ficha": fichas_seo.parrafos(producto),
           "navidad_ficha": fichas_seo.parrafo_navidad(producto),
           "enlaces_ficha": fichas_seo.enlaces(producto),
           "relacionados": relacionados[:4]}
    return render(request, "producto_detalle_page.html", ctx)


def delivery(request):
    """Despacho y retiro.

    El menu tenia "Delivery y retiro" y "Contacto" apuntando los DOS a la
    misma pagina: dos opciones distintas que llevaban al mismo lugar.
    """
    return render(request, 'delivery.html', {"schema_migas": seo.schema_migas(("Delivery y retiro", reverse("delivery")))})


def _whatsapp_con_texto(texto):
    """El enlace de WhatsApp de la tienda con un mensaje ya escrito, o vacio."""
    base_url = getattr(settings, "WHATSAPP_URL", "").strip()
    if not base_url:
        return ""
    parsed = urlparse(base_url)
    query = dict(parse_qsl(parsed.query))
    query["text"] = texto
    return urlunparse(parsed._replace(query=urlencode(query)))


def navidad(request):
    """Regalos de Navidad para PERSONAS (03-11-2026).

    Google sugiere "box navideños para regalar", "box de dulces para navidad",
    "alfajores para navidad", "cuchuflis navideños" y "regalos de fin de año
    para compañeros / profesores", y ninguna pagina respondia eso. Las empresas
    ya tienen /corporativo/ ("regalos de fin de año" con logo): aqui se las
    deriva con un enlace y no se compite por esa busqueda.

    REGLA: solo la oferta que ya existe, con los precios de la BASE (los mismos
    del carrito, con la promocion vigente). Nada de box navideños con precio,
    empaque navideño, fechas limite ni cupos: eso lo tiene que decidir la duena
    y queda preguntado. Cuando responda, esta misma URL se completa.

    11-11-2026: la duena respondio (box navideño a pedido con cinta y tarjeta,
    pan de pascua, pedidos hasta el 20 de diciembre). Esa oferta sale de
    temporada.oferta_navidad(), que se apaga sola despues del 25 de diciembre;
    sin oferta cargada, la pagina vuelve a ser la generica de arriba.
    """
    from . import temporada
    from .models import Promocion

    productos = list(Producto.objects.filter(visible=True, disponible=True, variante_de__isnull=True)
                     .prefetch_related("opciones", "precios_combinacion").order_by("orden", "nombre"))
    para_detalle = [p for p in productos if p.en_box]
    # 23-11-2026: el pan de pascua tiene su propia tarjeta (la de la oferta). Antes
    # caia tambien aca por no ir en el box y salia dos veces, con la foto de la torta
    # y "Ver la pan de pascua".
    slug_pan = temporada.OFERTAS_NAVIDAD.get(temporada._hoy().year, {}).get("pan_de_pascua", {}).get("slug")
    tortas = [p for p in productos if not p.en_box and p.slug != slug_pan]

    # El box se calcula con las mismas filas y precios que /arma-tu-box/.
    minimo = arma_box.minimo_box()
    caja = arma_box.precio_caja()
    todas = arma_box.filas_para_armar()
    primera_fila = {}
    for fila in todas:
        primera_fila.setdefault(fila["producto"].pk, fila)
    filas = list(primera_fila.values())
    box_desde = (min(f["precio"] for f in todas) * minimo + caja) if todas else None
    if box_desde is not None:
        # Desde el 11-11-2026 el box tiene un total minimo (pedido de la duena).
        box_desde = max(box_desde, arma_box.minimo_total())
    ejemplo = [{**f, "cantidad": minimo} for f in filas[:3]]
    ejemplo_total = sum(f["precio"] * minimo for f in ejemplo) + caja if len(ejemplo) >= 2 else None
    if ejemplo_total is not None and ejemplo_total < arma_box.minimo_total():
        # Un ejemplo bajo el minimo seria un box que no se puede comprar.
        ejemplo_total = None

    for p in para_detalle:
        p.unidad_venta = fichas_seo.unidad_de_venta(p)
    for t in tortas:
        t.texto_precios = fichas_seo._texto_precios(t)

    horas = getattr(settings, "DESPACHO_HORAS", 48)
    pesos = fichas_seo._pesos
    oferta = temporada.oferta_navidad()
    preguntas = []
    if box_desde:
        navideno = (" En Navidad va en empaque navideño con cinta y tarjeta, al mismo precio."
                    if oferta else "")
        # 16-11-2026, correccion de la duena por escrito: el precio de partida vale
        # para UN box; si el cliente quiere varios, se cotiza aparte. La respuesta
        # anterior ("Depende de lo que elijas...") no lo decia.
        preguntas.append(fichas_seo._Pregunta(
            "¿Cuánto cuesta un box de dulces para Navidad?",
            f"Un box parte en ${pesos(box_desde)}, con el empaque incluido. Si quieres más de uno, "
            f"se cotiza aparte: escríbenos por WhatsApp.{navideno}"))
    if oferta:
        pan = oferta["pan"]
        if oferta["cerrado"]:
            como_pedir = f"Los pedidos de Navidad cerraron el {oferta['pedidos_hasta_texto']}."
        else:
            como_pedir = "Se encarga por WhatsApp."
        preguntas.append(fichas_seo._Pregunta(
            "¿Tienen pan de pascua?",
            f"Sí, pan de pascua artesanal en formato de {pan['formato']}, a ${pesos(pan['precio'])}. "
            f"Lo vendemos desde el {pan['desde_texto']}. {como_pedir}"))
        if oferta["cerrado"]:
            hasta = f"Los pedidos de Navidad cerraron el {oferta['pedidos_hasta_texto']}."
        else:
            hasta = (f"Recibimos pedidos de Navidad hasta el {oferta['pedidos_hasta_texto']}. "
                     f"Cada pedido sale {horas} horas después del pago.")
        preguntas.append(fichas_seo._Pregunta("¿Hasta cuándo puedo pedir para Navidad?", hasta))
    preguntas.append(fichas_seo._Pregunta(
        "¿Hacen regalos de Navidad para empresas?",
        f"Sí. Para el equipo o los clientes de una empresa armamos box con tu logo en el empaque, "
        f"desde {fichas_seo.POR_MAYOR_DESDE} unidades al mismo precio por unidad del catálogo. "
        "Se cotizan en venta corporativa."))
    preguntas.append(fichas_seo._Pregunta(
        "¿Cuánto tarda mi pedido?",
        f"Sale {horas} horas después del pago. En Santiago coordinamos la entrega por WhatsApp y a "
        "regiones viaja por Paket con seguimiento. Si lo necesitas para un día en particular, "
        "escríbenos antes de pagar."))

    schema = seo.json_ld({"@context": "https://schema.org", "@graph": [
        seo.migas([("Regalos de Navidad", reverse("navidad"))]),
        {"@type": "FAQPage", "@id": seo._abs(reverse("navidad")) + "#preguntas",
         "mainEntity": [{"@type": "Question", "name": q.pregunta,
                         "acceptedAnswer": {"@type": "Answer", "text": q.respuesta}} for q in preguntas]},
    ]})

    return render(request, "navidad.html", {
        "para_detalle": para_detalle,
        "tortas": tortas,
        "minimo_box": minimo,
        "precio_caja": caja,
        "box_desde": box_desde,
        "minimo_box_total": arma_box.minimo_total(),
        "ejemplo_box": ejemplo,
        "ejemplo_total": ejemplo_total,
        "preguntas": preguntas,
        "schema": schema,
        "promocion_vigente": Promocion.vigente(),
        "whatsapp_navidad": _whatsapp_con_texto(
            f"Hola {settings.BRAND_NAME}, quiero dulces para regalar en Navidad."),
        "oferta_navidad": oferta,
        "whatsapp_pan": _whatsapp_con_texto(
            f"Hola {settings.BRAND_NAME}, quiero encargar pan de pascua.") if oferta else "",
        # 20-11-2026: el pan ya se vende en la tienda. La tarjeta enlaza a su
        # ficha (la pagina que tiene que posicionar para "pan de pascua"), solo
        # si existe y esta visible.
        "pan_ficha": (Producto.objects.filter(slug=oferta["pan"].get("slug") or "", visible=True,
                                              variante_de__isnull=True).first()
                      if oferta else None),
    })


@ensure_csrf_cookie
def arma_tu_box(request):
    """Pantalla para armar una caja: cantidades por producto y cobertura."""
    minimo = arma_box.minimo_box()
    filas = arma_box.filas_para_armar()

    if request.method == "POST":
        caja, errores = {}, []
        validas = {fila["clave"]: fila for fila in filas}
        for clave, fila in validas.items():
            try:
                qty = int(request.POST.get(f"q-{clave}") or 0)
            except ValueError:
                qty = 0
            if qty <= 0:
                continue
            if qty < minimo:
                errores.append(f"{fila['producto'].nombre}: el mínimo es {minimo}.")
                continue
            caja[clave] = qty
        if errores:
            for error in errores:
                messages.error(request, error)
        elif not caja:
            messages.error(request, "Elige al menos un producto para tu box.")
        elif (falta := arma_box.falta_para_minimo(arma_box.build_boxes([caja])[0]["total"])):
            # El mismo total que cobrara el carrito (promocion + empaque).
            messages.error(request, f"El box parte en ${fichas_seo._pesos(arma_box.minimo_total())}: "
                                    f"te faltan ${fichas_seo._pesos(falta)}. Suma más dulces.")
        else:
            boxes = arma_box.get_boxes(request)
            boxes.append(caja)
            arma_box.save_boxes(request, boxes)
            messages.success(request, f"Tu box #{len(boxes)} quedó en el carrito.")
            return redirect("carrito")

    return render(request, "arma_tu_box.html", {
        "filas": filas,
        "minimo_box": minimo,
        "minimo_box_total": arma_box.minimo_total(),
        "precio_caja": arma_box.precio_caja(),
        "schema_migas": seo.schema_migas(("Arma tu box", reverse("arma_tu_box"))),
    })


def _respuesta_box(request, indice, linea):
    boxes = arma_box.get_boxes(request)
    cart = _get_cart(request)
    construidas = arma_box.build_boxes(boxes)
    caja = next((c for c in construidas if c["indice"] == indice), None)
    normales, total = _build_cart_items(cart)
    total += sum(c["total"] for c in construidas)
    qty = boxes[indice].get(linea, 0) if indice < len(boxes) else 0
    return JsonResponse({
        "ok": True,
        "qty": qty,
        "item_subtotal": float(_subtotal_de(caja["items"], linea)) if caja else 0,
        "box_total": float(caja["total"]) if caja else 0,
        "box_falta": float(caja["falta"]) if caja else 0,
        "recargar": not caja or not qty,
        "total": float(total),
        "cart_count": sum(cart.values()) + arma_box.unidades(boxes),
    })


@require_POST
def box_sumar_ajax(request, indice, linea):
    boxes = arma_box.get_boxes(request)
    clave = _clave_o_vacia(linea)
    if indice >= len(boxes) or clave not in boxes[indice]:
        return JsonResponse({"ok": False, "error": "Línea no encontrada"}, status=404)
    boxes[indice][clave] += 1
    arma_box.save_boxes(request, boxes)
    return _respuesta_box(request, indice, clave)


@require_POST
def box_restar_ajax(request, indice, linea):
    """Bajar del minimo del box saca la linea; sin lineas, se va la caja."""
    boxes = arma_box.get_boxes(request)
    clave = _clave_o_vacia(linea)
    if indice >= len(boxes) or clave not in boxes[indice]:
        return JsonResponse({"ok": False, "error": "Línea no encontrada"}, status=404)
    if boxes[indice][clave] - 1 >= arma_box.minimo_box():
        boxes[indice][clave] -= 1
    else:
        del boxes[indice][clave]
    arma_box.save_boxes(request, boxes)
    return _respuesta_box(request, indice, clave)


@require_POST
def box_quitar(request, indice):
    boxes = arma_box.get_boxes(request)
    if indice < len(boxes):
        boxes.pop(indice)
        arma_box.save_boxes(request, boxes)
    return redirect("carrito")


@require_POST
def carrito_nota_ajax(request, linea):
    """Guarda la nota de una linea (color de cinta, decoracion de la torta)."""
    clave = _clave_o_vacia(linea)
    if clave not in _get_cart(request):
        return JsonResponse({"ok": False, "error": "Línea no encontrada"}, status=404)
    notas = _notas(request)
    texto = (request.POST.get("nota") or "").strip()[:160]
    if texto:
        notas[clave] = texto
    else:
        notas.pop(clave, None)
    request.session["notas_linea"] = notas
    request.session.modified = True
    return JsonResponse({"ok": True, "nota": texto})
