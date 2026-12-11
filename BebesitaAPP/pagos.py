"""Pago con tarjeta por Mercado Pago Checkout Pro (11-12-2026).

Por que existe: en 30 dias 5 personas llegaron al checkout y ninguna compro. El
unico medio era transferencia, y mucha gente no le transfiere a una tienda que
no conoce. Checkout Pro deja pagar con credito, debito o prepago SIN tener
cuenta de Mercado Pago, y funciona con la cuenta de una persona natural.

CON EL FRENO PUESTO A PROPOSITO:
- Solo se activa con PAGOS_ONLINE_ACTIVOS=true Y un MERCADOPAGO_ACCESS_TOKEN en
  el entorno. Sin eso el checkout es el de siempre: solo transferencia.
- El token se lee SOLO del entorno. Nunca se escribe en un log ni en un correo.
- Sin SDK: dos llamadas HTTP con la biblioteca estandar (crear la preferencia y
  consultar un pago). Una dependencia menos que mantener en Render.

LA REGLA QUE NO SE NEGOCIA (aprendida en Medina4x4): la URL con la que Mercado
Pago devuelve al cliente la controla el navegador del cliente y se puede
escribir a mano. Un pedido se marca pagado SOLO despues de preguntarle a la API
de Mercado Pago por ese pago y comprobar estado, pedido y monto.
"""
import json
import logging
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.urls import reverse

logger = logging.getLogger(__name__)

API = "https://api.mercadopago.com"
TIMEOUT = 15


class PagoNoDisponible(Exception):
    """Mercado Pago no esta configurado o su API respondio mal."""


def tarjeta_activa():
    """True si el checkout debe ofrecer pagar con tarjeta."""
    return bool(getattr(settings, "PAGOS_ONLINE_ACTIVOS", False)
                and getattr(settings, "MERCADOPAGO_ACCESS_TOKEN", ""))


def _es_token_de_prueba():
    return settings.MERCADOPAGO_ACCESS_TOKEN.startswith("TEST-")


def _llamar(metodo, ruta, cuerpo=None):
    """Llama a la API de Mercado Pago y devuelve el JSON. Cualquier falla => PagoNoDisponible."""
    datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
    peticion = urllib.request.Request(
        API + ruta,
        data=datos,
        method=metodo,
        headers={
            "Authorization": f"Bearer {settings.MERCADOPAGO_ACCESS_TOKEN}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(peticion, timeout=TIMEOUT) as respuesta:
            return json.loads(respuesta.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        # El cuerpo del error de Mercado Pago no trae el token: se puede registrar.
        detalle = exc.read().decode("utf-8", "replace")[:300] if exc.fp else ""
        logger.error("Mercado Pago %s %s respondio %s: %s", metodo, ruta, exc.code, detalle)
        raise PagoNoDisponible("Mercado Pago no respondió bien.") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        logger.error("Mercado Pago %s %s fallo: %s", metodo, ruta, exc)
        raise PagoNoDisponible("No pudimos conectarnos con Mercado Pago.") from exc


def iniciar_pago(pedido, request):
    """Crea la preferencia de Checkout Pro y devuelve la URL a la que va el cliente."""
    if not tarjeta_activa():
        raise PagoNoDisponible("El pago con tarjeta no está disponible ahora.")
    if pedido.total <= 0:
        raise PagoNoDisponible("El monto del pedido no permite pago con tarjeta.")

    retorno = request.build_absolute_uri(reverse("pago_mercadopago_retorno"))
    marca = getattr(settings, "BRAND_NAME", "Dulcecita")
    preferencia = {
        "items": [{
            "id": str(pedido.id),
            "title": f"Pedido #{pedido.id} - {marca}",
            "quantity": 1,
            "currency_id": "CLP",
            "unit_price": int(pedido.total),
        }],
        "payer": {"name": pedido.nombre_cliente, "email": pedido.email_cliente},
        # La clave y no el id: el id es correlativo y se adivina.
        "external_reference": str(pedido.clave),
        "back_urls": {"success": retorno, "pending": retorno, "failure": retorno},
        "auto_return": "approved",
        # Si el cliente paga y cierra la pestaña antes de volver, el aviso de
        # Mercado Pago igual marca el pedido (ver views.pago_mercadopago_aviso).
        "notification_url": request.build_absolute_uri(reverse("pago_mercadopago_aviso")),
        "statement_descriptor": marca.upper()[:22],
    }
    cuerpo = _llamar("POST", "/checkout/preferences", preferencia)
    url = cuerpo.get("sandbox_init_point") if _es_token_de_prueba() else cuerpo.get("init_point")
    url = url or cuerpo.get("init_point")
    if not url:
        raise PagoNoDisponible("Mercado Pago no devolvió una URL de pago.")
    return url


def consultar_pago(payment_id):
    """Le PREGUNTA a Mercado Pago por un pago. Devuelve dict con estado, referencia y monto.

    Devuelve None si Mercado Pago no reconoce el pago.
    """
    payment_id = str(payment_id or "").strip()
    if not payment_id.isdigit():
        return None
    datos = _llamar("GET", f"/v1/payments/{payment_id}")
    if not datos.get("id"):
        return None
    try:
        monto = Decimal(str(datos.get("transaction_amount") or 0))
    except (InvalidOperation, TypeError):
        monto = Decimal(0)
    return {
        "id": str(datos.get("id")),
        "estado": str(datos.get("status") or "").lower(),
        "referencia": str(datos.get("external_reference") or ""),
        "monto": monto,
    }


def pago_cubre_pedido(pago, pedido):
    """True solo si el pago esta aprobado, es de ESTE pedido y cubre su total."""
    return (pago is not None
            and pago["estado"] == "approved"
            and pago["referencia"] == str(pedido.clave)
            and pago["monto"] >= Decimal(pedido.total))
