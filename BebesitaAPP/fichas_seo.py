"""Textos de busqueda de cada ficha de producto (title, H1, description y un
parrafo propio).

Por que en codigo y no en la base: la descripcion del producto vive en la base
y la escribe la duena desde el panel. Lo que va aca es lo que Google lee para
decidir si muestra la ficha y si alguien la abre, y estaba armado con una
plantilla generica ("Alfajores artesanales, $1352"): sin la palabra que la
gente busca ("alfajores para regalar", "torta de cuchuflis", "barquillo
relleno") y con el precio sin separador de miles.

Ademas cuchuflis banados y cuchuflis rellenos tenian casi la misma
descripcion, y Google las dejo "descubiertas, sin indexar": dos paginas que
dicen lo mismo compiten entre si. Cada una lleva ahora un parrafo propio.

REGLA: cada frase sale de un dato que dulcecita.cl ya publica (la descripcion
de catalogo_inicial, las coberturas, el minimo, Paket, las 48 horas, la cinta
de la torta). Nada de anos, resenas ni plazos inventados. El minimo y las
horas se leen de settings para no quedar desfasados.

Si un producto no esta aca (la duena crea uno nuevo), la ficha usa el armado
generico de siempre: nada se rompe.
"""
from django.conf import settings
from django.utils import timezone

TITULO_MAX = 60
DESCRIPCION_MAX = 155


def _pesos(valor):
    return "{:,}".format(int(valor)).replace(",", ".")


def como_se_vende(producto):
    """"Se venden por unidad, desde 30" o "Se venden en bolsita de 4".

    15-11-2026: los cuchuflis dejaron la bolsita de 4 y pasaron a venderse por
    unidad, desde 30 (pedido de la duena). La frase sale de la BASE
    (unidades_por_pack y el minimo del producto) y no va escrita a mano: una
    ficha que dice "bolsita de 4" junto a un precio por unidad es un precio mal
    publicado.
    """
    if producto.unidades_por_pack > 1:
        return f"Se venden en bolsita de {producto.unidades_por_pack}"
    return f"Se venden por unidad, desde {producto.minimo_efectivo()}"


def _fichas(producto):
    minimo = getattr(settings, "MINIMO_UNIDADES", 10)
    horas = getattr(settings, "DESPACHO_HORAS", 48)
    venta = como_se_vende(producto)
    return {
        "barquillos-rellenos-banados-en-chocolate": {
            # 03-11-2026: Search Console muestra la ficha para "barquillos
            # rellenos" (pos 19) y "barquillo relleno" (pos 49), y Google sugiere
            # "barquillos rellenos por mayor / santiago / chile / precio". La
            # ficha no decia ni Santiago, ni por mayor, ni cuanto cuestan.
            "ancla": "Barquillos rellenos",
            "navidad": "Barquillos",
            "pregunta_precio": "¿Cuánto cuestan los barquillos rellenos?",
            "titulo": "Barquillos rellenos de manjar",
            "h1": "Barquillos rellenos bañados en chocolate",
            "descripcion": (
                "Barquillos crujientes rellenos de manjar y bañados en chocolate o chocolate "
                f"blanco en sus puntas. Desde {minimo} unidades, despacho a todo Chile."),
            "parrafos": [
                "Barquillos crujientes rellenos de manjar cremoso y bañados en chocolate "
                "solo en los extremos. Eliges la cobertura al pedir: chocolate o chocolate "
                "blanco.",
                f"Se venden desde {minimo} unidades por producto. Si quieres mezclarlos con "
                "alfajores o cuchuflís, en Arma tu box combinas los que quieras en una sola caja.",
                f"Barquillos rellenos hechos a mano en Santiago: en la ciudad la entrega se "
                f"coordina por WhatsApp y a regiones van por Paket. Por mayor, desde "
                f"{POR_MAYOR_DESDE} unidades al mismo precio por unidad.",
            ],
        },
        "alfajores": {
            # 02-11-2026: "alfajores artesanales" es la variante con mas
            # sugerencias de Google (por mayor, precio, chile, santiago, premium,
            # para regalar) y Search Console ya la muestra aqui (pos 35, y
            # "alfajor artesanal" pos 41). El H1 la tenia; el title no.
            "ancla": "Alfajores artesanales",
            "navidad": "Alfajores",
            # 03-11-2026: "alfajores artesanales precio" y "alfajores navideños
            # precio" estan en el autocompletado; el precio se lee de la base.
            "pregunta_precio": "¿Cuánto cuesta un alfajor artesanal?",
            "titulo": "Alfajores artesanales para regalar",
            "h1": "Alfajores artesanales para regalar",
            "descripcion": (
                "Alfajores de triple capa con manjar y cobertura de chocolate o chocolate "
                f"blanco, ideales para regalar. Desde {minimo} unidades o en tu propio box."),
            "parrafos": [
                "Un alfajor de triple capa: galletas suaves, relleno cremoso de manjar y la "
                "cobertura que elijas, chocolate o chocolate blanco.",
                # 11-12-2026: "cajas de alfajores" tiene 720 busquedas al mes
                # (OpenSEO) y la ficha no decia "caja". El box ES la caja.
                "Para un regalo puedes armar tu propia caja de alfajores en Arma tu box, o "
                "mezclarlos con barquillos y cuchuflís. Si es para una empresa o un evento, lo "
                "cotizamos en venta corporativa.",
                # 19-10-2026: "alfajores artesanales chile / precio / por mayor" son
                # las busquedas con mas variantes del rubro; la ficha no decia ni
                # "Chile" ni "por mayor".
                f"Alfajores artesanales hechos en Santiago de Chile, con despacho a todo el "
                f"país. El precio es por unidad y se vende desde {minimo}; por mayor, desde "
                f"{POR_MAYOR_DESDE} unidades.",
            ],
        },
        "cuchuflis-banados": {
            # 03-11-2026: "cuchuflis bañados en chocolate" llega en pos 42 y Google
            # sugiere "... por mayor", "... precio" y "caja de cuchuflis bañados".
            "ancla": "Cuchuflís bañados en chocolate",
            "navidad": "Cuchuflís",
            "pregunta_precio": "¿Cuánto cuestan los cuchuflís bañados en chocolate?",
            "titulo": "Cuchuflís bañados en chocolate",
            "h1": "Cuchuflís bañados en chocolate",
            # 15-11-2026: como se venden (por unidad desde 30, antes bolsita de
            # 4) sale de la base, ver como_se_vende().
            "descripcion": (
                "Cuchuflís rellenos de manjar y bañados enteros en chocolate o chocolate "
                f"blanco. {venta}. Despacho a todo Chile por Paket."),
            "parrafos": [
                "A diferencia de los cuchuflís rellenos, que van sin cobertura, estos se "
                "bañan enteros en chocolate. Eliges la cobertura al pedir: chocolate o "
                "chocolate blanco.",
                f"{venta}, y también puedes sumarlos a tu box. "
                f"Tu pedido sale {horas} horas después del pago.",
                "Cuchuflís bañados en chocolate hechos a mano en Santiago, con entrega "
                "coordinada por WhatsApp en la ciudad y despacho a regiones por Paket. "
                "Para un evento o un regalo por cantidad, también se venden por mayor al "
                "mismo precio del catálogo.",
            ],
        },
        "cuchuflis-rellenos": {
            "ancla": "Cuchuflís rellenos de manjar",
            "navidad": "Cuchuflís",
            # 03-11-2026: Google sugiere "cuchuflis rellenos por mayor" y
            # "cuchuflis con manjar por mayor"; el precio se lee de la base.
            "pregunta_precio": "¿Cuánto cuestan los cuchuflís rellenos?",
            "titulo": "Cuchuflís rellenos de manjar",
            "h1": "Cuchuflís rellenos de manjar",
            # Sin "crujientes" en la description: con "por unidad, desde 30"
            # pasaba de 155 caracteres y Google la cortaba.
            "descripcion": (
                f"Cuchuflís rellenos de manjar, sin baño de chocolate. {venta}. "
                "La base de nuestra torta de cuchuflís. Despacho a todo Chile."),
            "parrafos": [
                "Cuchuflís crujientes rellenos de manjar y sin cobertura. Por eso cuestan "
                "menos que los bañados y no llevan chocolate a elegir.",
                "La torta de cuchuflís se arma con cuchuflís rellenos de manjar como estos. "
                f"{venta} y se despachan a todo Chile por Paket.",
                "Se hacen a mano en Santiago, donde la entrega se coordina por WhatsApp, y "
                "también se venden por mayor al mismo precio del catálogo.",
            ],
        },
        # Se arma solo si la pide su ficha (ver ficha()): calcularla para cada
        # producto sumaba una consulta de precio por producto en el pie y el catalogo.
        "pan-de-pascua": _ficha_pan_de_pascua,
        "torta-de-cuchuflis": {
            "ancla": "Torta de cuchuflís",
            # 02-11-2026: Google sugiere "cuanto vale una torta de cuchuflis",
            # "valor torta de cuchufli" y "torta 50 cuchuflis", y la compiten
            # Jumbo, Tottus, Unimarc y Lider. La respuesta va en las preguntas
            # de la ficha con los precios de la BASE (ver _texto_precios).
            "pregunta_precio": "¿Cuánto vale una torta de cuchuflís?",
            # 11-12-2026 (OpenSEO + Search Console, 12-11 a 09-12): "torta de
            # cuchuflis" tiene 6.600 busquedas al mes y Search Console registra
            # para la ficha una posicion media de 58 a 60; las busquedas CON la
            # cantidad ("torta cuchufli 100 unidades", "... 50 unidades") ya
            # registran 9 a 10. El title lleva las cantidades; con ellas el precio
            # no cabe en 60 caracteres y titulo() lo deja fuera (el precio sigue en
            # el fragmento de producto y en la pregunta del precio). "Decorada"
            # pasa al H1: "cuchuflis decorados" registra posicion media 10,7.
            "titulo": "Torta de cuchuflís de 50 o 100 unidades",
            "h1": "Torta de cuchuflís decorada",
            "descripcion": (
                "Torta de cuchuflís rellenos de manjar, de 50 o 100 unidades, sin cobertura o "
                "bañados en chocolate. Con cinta y decoración en tus colores."),
            # 19-10-2026: Google muestra esta ficha para "torta de cuchufli para
            # niños", "50 unidades", "donde comprar" y "precio". Cada frase
            # responde una de esas, con lo que la ficha ya vende.
            "parrafos": [
                "La torta se arma con cuchuflís rellenos de manjar, en 50 o 100 unidades. "
                "Puedes pedirla sin cobertura o con los cuchuflís bañados en chocolate o "
                "chocolate blanco.",
                "Va terminada con cinta y decoración: al hacer el pedido nos cuentas los "
                "colores que quieres. Se vende desde una torta.",
                "Es la clásica de los cumpleaños infantiles y también se pide para "
                "celebraciones de oficina: con la cinta en los colores del homenajeado o "
                "de la empresa, llega lista para la mesa.",
                "El precio depende del tamaño (50 o 100 cuchuflís) y de si van bañados: lo "
                "ves arriba al elegir. Se compra aquí mismo, se despacha a todo Chile por "
                f"Paket y en Santiago se coordina la entrega por WhatsApp, {horas} horas "
                "después del pago.",
            ],
            # 11-12-2026: lo que se pregunta antes de comprar la torta (cuantos
            # lleva, donde se compra, si va en mis colores). Cada respuesta repite
            # un dato de los parrafos de arriba: nada nuevo.
            "preguntas_extra": [
                ("¿Cuántos cuchuflís lleva la torta?",
                 "50 o 100, a elección. Son cuchuflís rellenos de manjar, sin cobertura o bañados en "
                 "chocolate o chocolate blanco."),
                ("¿Dónde comprar una torta de cuchuflís?",
                 "Aquí mismo: la agregas al carrito y la despachamos a todo Chile por Paket. En Santiago "
                 "la entrega se coordina por WhatsApp."),
                ("¿La hacen en los colores que yo quiera?",
                 "Sí. Va terminada con cinta y decoración, y al hacer el pedido nos cuentas los colores: "
                 "los del homenajeado o los de la empresa."),
            ],
        },
    }


def _ficha_pan_de_pascua(producto):
    """Ficha del pan de pascua (20-11-2026).

    Solo lo confirmado: medio kilo y $8.590 (temporada.OFERTAS_NAVIDAD, audios
    de Tamara del 11-11) y, segun Diego el 20-11, retiro y entrega a domicilio
    en Maipu; a otras comunas se coordina por WhatsApp y se cotiza segun la
    comuna. NO se publica lo que no dijo: cuanto dura el pan, despacho a
    regiones, precio por cantidad ni personalizacion. Por eso esta ficha no
    lleva las PREGUNTAS_COMUNES de los dulces ("duran aproximadamente un mes").
    """
    from . import temporada

    oferta = temporada.oferta_navidad()
    precio = _pesos(producto.precio_desde())
    formato = f" de {oferta['pan']['formato']}" if oferta else ""
    parrafos = [f"Pan de pascua artesanal{formato}, hecho a mano. Cuesta ${precio} y lo "
                "puedes comprar aquí mismo o encargarlo por WhatsApp."]
    if oferta and timezone.localdate() < oferta["pan"]["desde"]:
        parrafos.append(f"Lo vendemos desde el {oferta['pan']['desde_texto']}.")
    parrafos.append("Si estás en Maipú, lo retiras o te lo llevamos a tu casa. Para otras comunas "
                    "coordinamos la entrega por WhatsApp y te cotizamos el envío según dónde estés.")
    if oferta and not oferta["cerrado"]:
        parrafos.append(f"Recibimos pedidos de Navidad hasta el {oferta['pedidos_hasta_texto']}.")

    # 03-12-2026: la ficha con mejor clic del sitio (Search Console, 04-11 a 01-12:
    # 7 clics en 47 impresiones, posicion media 3,1) tenia UNA pregunta. Las que
    # siguen responden lo que se busca antes de comprar un pan de pascua ("... a
    # domicilio", "de medio kilo", "maipu", "comprar") y cada respuesta repite algo
    # ya confirmado: el formato y la fecha de OFERTAS_NAVIDAD (audios de Tamara del
    # 11-11), Maipu y otras comunas (Diego, 20-11) y el pago por transferencia (el
    # carrito y el checkout lo dicen). Sin formato ni fecha fuera de temporada.
    extra = []
    if oferta:
        extra.append(("¿De qué tamaño es el pan de pascua?",
                      f"Viene en un solo formato, de {oferta['pan']['formato']}."))
    extra.append(("¿Llevan el pan de pascua a domicilio?",
                  "Sí, en Maipú: lo retiras o te lo llevamos a tu casa. A otras comunas coordinamos la "
                  "entrega por WhatsApp y te cotizamos el envío según dónde estés."))
    if oferta:
        extra.append(("¿Hasta cuándo puedo encargarlo para Navidad?",
                      f"Los pedidos de Navidad cerraron el {oferta['pedidos_hasta_texto']}." if oferta["cerrado"]
                      else f"Recibimos pedidos de Navidad hasta el {oferta['pedidos_hasta_texto']}."))
    extra.append(("¿Cómo lo compro?",
                  "Lo agregas al carrito aquí mismo y pagas por transferencia, o lo encargas por WhatsApp."))
    return {
        "ancla": "Pan de pascua artesanal",
        "pregunta_precio": "¿Cuánto vale el pan de pascua?",
        "titulo": "Pan de pascua artesanal en Maipú",
        "h1": "Pan de pascua artesanal en Maipú",
        "descripcion": (f"Pan de pascua artesanal{formato} a ${precio}. Retiro y entrega a domicilio "
                        "en Maipú; a otras comunas lo coordinamos por WhatsApp."),
        "parrafos": parrafos,
        "preguntas_extra": extra,
        "sin_preguntas_comunes": True,
        # 03-12-2026: la ficha no enlazaba a /navidad/ (la pagina que la agrupa) y
        # decia "Despacho a todo Chile", que el pan NO tiene confirmado (ver arriba).
        # Tampoco "Arma tu box": el pan no va en el box.
        "enlaces": (("Regalos de Navidad", "navidad"), ("Delivery y retiro", "delivery")),
    }


def ficha(producto):
    """El dict de la ficha, o None si el producto no tiene textos propios."""
    datos = _fichas(producto).get(producto.slug or "")
    return datos(producto) if callable(datos) else datos


def titulo(producto, marca=None):
    """Title de la ficha, siempre de 60 caracteres o menos.

    Con precio si cabe ("desde $1.352"): en el resultado de Google el precio
    responde la primera pregunta antes del clic. Si no cabe, se cae el precio,
    nunca la palabra clave.
    """
    marca = marca or settings.BRAND_NAME
    datos = ficha(producto)
    # Sin ficha propia, el nombre tal cual: "X artesanales" quedaba en plural
    # para productos en singular ("PAN DE PASCUA artesanales", 19-11-2026).
    base = datos["titulo"] if datos else producto.nombre
    precio = _pesos(producto.precio_desde())
    for candidato in (f"{base} desde ${precio} | {marca}", f"{base} | {marca}"):
        if len(candidato) <= TITULO_MAX:
            return candidato
    return f"{base} | {marca}"[:TITULO_MAX]


def h1(producto):
    datos = ficha(producto)
    return datos["h1"] if datos else producto.nombre


def ancla(producto):
    """Texto del enlace hacia la ficha desde el resto del sitio.

    03-11-2026: el pie de TODAS las paginas enlazaba con el nombre interno del
    producto ("Cuchuflís bañados", "Alfajores"), que no es la frase que se
    busca. Con la palabra de la ficha ("Cuchuflís bañados en chocolate",
    "Alfajores artesanales") cada enlace interno le dice a Google de que trata
    la pagina de destino. Sin ficha propia, el nombre de siempre.
    """
    datos = ficha(producto)
    return (datos or {}).get("ancla") or producto.nombre


def descripcion(producto):
    """Meta description de 155 caracteres o menos, cortada en una palabra."""
    from django.utils.html import strip_tags

    datos = ficha(producto)
    texto = datos["descripcion"] if datos else " ".join(strip_tags(producto.descripcion or "").split())
    if not texto:
        texto = f"{producto.nombre} hechos a mano por {settings.BRAND_NAME}. Despacho a todo Chile."
    if len(texto) <= DESCRIPCION_MAX:
        return texto
    corte = texto[:DESCRIPCION_MAX - 1].rsplit(" ", 1)[0].rstrip(",.;:")
    return corte + "…"


def parrafos(producto):
    datos = ficha(producto)
    return datos["parrafos"] if datos else []


_ENLACES_FICHA = (("Arma tu box", "arma_tu_box"), ("Despacho a todo Chile", "delivery"),
                  ("Venta corporativa", "corporativo"))


def enlaces(producto):
    """Los enlaces al pie de "Sobre este producto": [(texto, url)].

    Los de siempre, salvo que la ficha diga otros (03-12-2026: el pan de pascua
    no va en el box ni tiene despacho a regiones confirmado).
    """
    from django.urls import reverse

    nombres = (ficha(producto) or {}).get("enlaces") or _ENLACES_FICHA
    return [(texto, reverse(nombre)) for texto, nombre in nombres]


def parrafo_navidad(producto):
    """"¿Cuchuflís para Navidad? Súmalos a un box navideño..." con el enlace a /navidad/, o "".

    03-12-2026: Search Console (04-11 a 01-12) muestra "cuchuflis navideños",
    "cuchufli navidad" y "barquillos navidad" en las FICHAS (16 impresiones,
    posicion media 4 a 6,3, 0 clics), y ninguna ficha decia nada de Navidad. La respuesta es lo que la
    duena confirmo el 11-11 (temporada.py): el box navideño es el Arma tu box en
    empaque navideño con cinta y tarjeta, y los pedidos de Navidad van hasta el
    20 de diciembre.

    Solo para las fichas con sujeto propio ("navidad" en _fichas) y productos que
    van en el box, mientras los pedidos de Navidad estan abiertos: despues del 20
    de diciembre (o fuera de temporada) no se promete un box que ya no llega.
    Nada en el title ni el H1: "regalos / box navideño" es de /navidad/, y esto
    solo le suma un camino hacia alla.
    """
    from django.urls import reverse
    from django.utils.html import format_html

    from . import temporada

    if not producto.en_box:
        return ""
    sujeto = (ficha(producto) or {}).get("navidad")
    oferta = temporada.oferta_navidad() if sujeto else None
    if not oferta or oferta["cerrado"]:
        return ""
    return format_html(
        '¿{} para Navidad? Súmalos a un <a href="{}">box navideño</a>, en empaque navideño con cinta y '
        "tarjeta. Recibimos pedidos de Navidad hasta el {}.",
        sujeto, reverse("navidad"), oferta["pedidos_hasta_texto"])


# Respuestas de la duena (16-10-2026, por WhatsApp a Diego). Son las preguntas
# que la gente hace antes de comprar dulces para regalar o por mayor, y ninguna
# ficha las respondia. Van en TODAS las fichas, despues de las que ella cargue
# en el panel para ese producto.
POR_MAYOR_DESDE = 20
PREGUNTAS_COMUNES = [
    ("¿Cuánto duran y cómo se guardan?",
     "Duran aproximadamente un mes, guardados en un ambiente fresco y seco."),
    ("¿Se pueden personalizar?",
     "Sí. Se pueden personalizar para regalos y eventos: cuéntanos qué necesitas al hacer "
     "el pedido."),
    # {por_mayor} se completa por producto, ver por_mayor_desde().
    ("¿Venden por mayor?",
     "Sí, desde {por_mayor} unidades. Si es para una empresa o un evento, también lo "
     "cotizamos en venta corporativa."),
]


def por_mayor_desde(producto):
    """Desde cuantas unidades es "por mayor" en ESTE producto.

    15-11-2026: los cuchuflis se venden desde 30. Responder "por mayor desde 20"
    en una ficha donde no se puede comprar menos de 30 se contradice sola.
    """
    return max(POR_MAYOR_DESDE, producto.minimo_efectivo())


def _enumerar(nombres):
    """["a", "b", "c"] -> "a, b y c"."""
    nombres = list(nombres)
    if len(nombres) <= 1:
        return "".join(nombres)
    return f"{', '.join(nombres[:-1])} y {nombres[-1]}"


def minimos_propios(productos):
    """"cuchuflís bañados y cuchuflís rellenos, desde 30", o "" si no hay.

    Los productos que piden MAS que el minimo general de la tienda. El sitio
    dice "pedido mínimo de 10 unidades por producto" en el catalogo, el carrito
    y Navidad; con los cuchuflis desde 30 esa frase sola ya no es cierta. Sale
    de la base: si la duena cambia un minimo en el panel, la frase cambia sola.
    """
    general = max(1, int(getattr(settings, "MINIMO_UNIDADES", 1)))
    por_minimo = {}
    for p in productos:
        if p.minimo > general:
            por_minimo.setdefault(p.minimo, []).append(p.nombre.lower())
    return "; ".join(f"{_enumerar(nombres)}, desde {minimo}"
                     for minimo, nombres in sorted(por_minimo.items()))


def por_mayor_propios(productos):
    """"cuchuflís bañados y cuchuflís rellenos, desde 30", o "" si no hay (01-12-2026).

    Los productos cuyo por mayor parte MAS arriba de POR_MAYOR_DESDE porque su
    minimo de venta ya es mayor (ver por_mayor_desde). /por-mayor/ dice "desde
    20 unidades por producto"; sin esta salvedad, la frase no es cierta para
    los cuchuflis. Sale de la base: si la duena cambia un minimo en el panel,
    la frase cambia sola.
    """
    por_desde = {}
    for p in productos:
        desde = por_mayor_desde(p)
        if desde > POR_MAYOR_DESDE:
            por_desde.setdefault(desde, []).append(p.nombre.lower())
    return "; ".join(f"{_enumerar(nombres)}, desde {desde}"
                     for desde, nombres in sorted(por_desde.items()))


def preguntas_por_mayor(productos):
    """Las preguntas visibles de /por-mayor/ y su FAQPage (01-12-2026).

    UNA sola lista para la pagina y para el schema, igual que en las fichas.
    Cada respuesta repite algo que dulcecita.cl YA publica: por mayor desde 20
    al mismo precio por unidad (respuesta de la duena del 19-10), transferencia
    y boleta (carrito, checkout y /corporativo/), Maipu, otras comunas y Paket
    (/delivery/), las horas de salida y el plazo propio de los pedidos grandes
    (/corporativo/).

    Sin descuento por cantidad: la duena lo confirmo por WhatsApp el 01-12-2026
    (por mayor desde 20 AL PRECIO DEL CATALOGO). Por eso la respuesta dice "el
    mismo precio por unidad del catalogo" y la pagina no usa "descuento" ni
    "precio especial": ni para negarlo, para no sugerirlo. No van "¿Cuánto duran?"
    ni "¿Se pueden personalizar?": ya estan en cada ficha, y la misma pregunta
    en dos paginas compite consigo misma.
    """
    horas = getattr(settings, "DESPACHO_HORAS", 48)
    propios = por_mayor_propios(productos)
    salvedad = f"; {propios}" if propios else ""
    return [
        _Pregunta("¿Desde cuántas unidades es por mayor?",
                  f"Desde {POR_MAYOR_DESDE} unidades por producto{salvedad}."),
        _Pregunta("¿Cuánto cuesta comprar por mayor?",
                  "El mismo precio por unidad del catálogo. Lo ves en cada producto y el total "
                  "aparece en el carrito, sin cotizar."),
        _Pregunta("¿Cómo se paga?",
                  "Por transferencia, al confirmar el pedido. Emitimos boleta por el total."),
        _Pregunta("¿Cómo llega el pedido?",
                  "En Maipú lo retiras o te lo llevamos a tu casa; para otras comunas de Santiago "
                  "coordinamos la entrega por WhatsApp y te cotizamos el envío, y a regiones viaja "
                  f"por Paket con seguimiento. Un pedido normal sale {horas} horas después del pago; "
                  "los pedidos grandes se cotizan con su propio plazo de producción."),
        _Pregunta("¿En qué se diferencia de la venta corporativa?",
                  "La venta corporativa es para empresas que quieren su logo o su marca en el "
                  "empaque: se cotiza y tiene su propio plazo. Por mayor compras directo los dulces "
                  "del catálogo, a su precio."),
    ]


class _Pregunta:
    def __init__(self, pregunta, respuesta):
        self.pregunta, self.respuesta = pregunta, respuesta


def _norma(texto):
    import unicodedata
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in t if c.isalnum())


MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")


def _texto_precios(producto):
    """Los precios de cada combinacion en una frase, con el precio que se COBRA.

    "50 cuchuflís: sin cobertura, $14.990; chocolate o chocolate blanco, $17.990."
    Agrupa por la primera opcion (el tamaño) y junta con "o" las que cuestan lo
    mismo.

    Cada precio sale de precio_para(), el mismo camino del carrito, el checkout
    y el pedido: si la duena cambia un precio en el panel o corre una
    promocion, la respuesta cambia sola. Escribir los precios a mano aqui seria
    publicar un numero que un dia deja de ser el que se cobra, y un precio
    publicado mal es el error mas caro de una tienda.
    """
    import itertools
    from .models import Promocion

    grupos = [opciones for _, _, opciones in producto.grupos_opciones()]
    if len(grupos) <= 1:
        texto = _texto_precio_simple(producto, grupos[0] if grupos else [])
    else:
        frases = []
        for primera in grupos[0]:
            por_precio = {}  # precio -> nombres, en el orden en que se eligen
            for resto in itertools.product(*grupos[1:]):
                precio = producto.precio_para([primera.id] + [o.id for o in resto])
                por_precio.setdefault(precio, []).append(" ".join(o.nombre for o in resto).lower())
            partes = [f"{' o '.join(n for n in nombres if n)}, ${_pesos(precio)}" if any(nombres)
                      else f"${_pesos(precio)}" for precio, nombres in por_precio.items()]
            frases.append(f"{primera.nombre}: {'; '.join(partes)}.")
        texto = " ".join(frases)
    promo = Promocion.vigente()
    if promo:
        texto += (f" Precios con {promo.porcentaje}% de descuento hasta el "
                  f"{promo.hasta.day} de {MESES[promo.hasta.month - 1]}.")
    return texto


def unidad_de_venta(producto):
    """A que corresponde el precio: "por unidad" o "la bolsita de 4"."""
    if producto.unidades_por_pack > 1:
        return f"la bolsita de {producto.unidades_por_pack}"
    return "por unidad"


def _texto_precio_simple(producto, opciones):
    """Precio de un producto con un solo grupo de opciones (la cobertura) o sin opciones.

    "$1.290 por unidad, con chocolate o chocolate blanco."
    "$1.590 la bolsita de 4, con chocolate o chocolate blanco."
    "$1.190 la bolsita de 4."
    Si una cobertura costara distinto, cada precio va con la suya. La unidad
    sale de unidades_por_pack: el precio de los cuchuflis es por bolsita.
    """
    unidad = unidad_de_venta(producto)
    if not opciones:
        return f"${_pesos(producto.precio_para([]))} {unidad}."
    por_precio = {}
    for op in opciones:
        por_precio.setdefault(producto.precio_para([op.id]), []).append(op.nombre.lower())
    partes = [f"${_pesos(precio)} {unidad if i == 0 else ''}".rstrip() + f", con {' o '.join(nombres)}"
              for i, (precio, nombres) in enumerate(por_precio.items())]
    return "; ".join(partes) + "."


def pregunta_precio(producto):
    """La pregunta del precio con los precios de la base, o None si la ficha no la pide."""
    datos = ficha(producto)
    if not datos or not datos.get("pregunta_precio"):
        return None
    return _Pregunta(datos["pregunta_precio"], _texto_precios(producto))


def preguntas(producto, limite=8):
    """Las de la duena para este producto, la del precio y las comunes, sin repetir.

    UNA sola lista para la pagina y para el FAQPage del schema: lo que se
    declara es exactamente lo que se ve.
    """
    propias = list(producto.preguntas.filter(activa=True)[:limite])
    vistas = {_norma(p.pregunta) for p in propias}
    precio = pregunta_precio(producto)
    generadas = [precio] if precio and _norma(precio.pregunta) not in vistas else []
    datos = ficha(producto) or {}
    # 03-12-2026: las propias de la ficha (pan de pascua y torta), despues del precio.
    extra = [_Pregunta(p, r) for p, r in datos.get("preguntas_extra", ()) if _norma(p) not in vistas]
    comunes = [] if datos.get("sin_preguntas_comunes") else [
        _Pregunta(p, r.format(por_mayor=por_mayor_desde(producto)))
        for p, r in PREGUNTAS_COMUNES if _norma(p) not in vistas]
    return (propias + generadas + extra + comunes)[:limite]
