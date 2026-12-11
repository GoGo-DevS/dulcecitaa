import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone



import contextvars  # noqa: E402

# Lo que se recuerda durante UNA visita (lo llena middleware.MemoriaPorVisita).
_MEMORIA_VISITA = contextvars.ContextVar("memoria_visita", default=None)

class CategoriaProducto(models.Model):
    nombre = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True)
    orden = models.PositiveIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ("orden", "nombre")
        verbose_name = "Categoria"
        verbose_name_plural = "Categorias"

    def __str__(self):
        return self.nombre

class Opcion(models.Model):
    """Lo que el cliente elige dentro de un producto: cobertura, relleno...

    No es un producto aparte. Antes cada cobertura era un Producto propio y el
    alfajor blanco se duplicaba en el catalogo; con relleno ademas de cobertura
    habria que crear un producto por cada combinacion. Aca se carga UNA vez
    ("Chocolate blanco") y se marca en los productos que la ofrecen.
    """
    TIPO_TAMANO = "tamano"
    TIPO_COBERTURA = "cobertura"
    TIPO_RELLENO = "relleno"
    # El orden de TIPOS es el orden en pantalla: primero el tamaño.
    TIPOS = [
        (TIPO_TAMANO, "Tamaño"),
        (TIPO_COBERTURA, "Cobertura"),
        (TIPO_RELLENO, "Relleno"),
    ]

    tipo = models.CharField(max_length=20, choices=TIPOS, default=TIPO_COBERTURA)
    nombre = models.CharField(max_length=60)
    color = models.CharField(
        'Color de la muestra', max_length=7, default="#5b3a29",
        help_text='Hex del circulito que se ve en la tarjeta. Ej: #5b3a29 chocolate.')
    recargo = models.IntegerField(
        default=0, help_text='Se suma al precio por unidad. 0 si cuesta lo mismo.')
    orden = models.PositiveIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ("tipo", "orden", "nombre")
        verbose_name = "Opción"
        verbose_name_plural = "Opciones (coberturas, rellenos)"

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.nombre}"


class Producto(models.Model):
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField()
    precio = models.IntegerField()
    categoria = models.ForeignKey(CategoriaProducto, on_delete=models.SET_NULL, null=True, blank=True, related_name="productos")
    destacado = models.BooleanField(default=False)
    visible = models.BooleanField(default=True)
    disponible = models.BooleanField(default=True)
    stock = models.PositiveIntegerField(default=0)
    orden = models.PositiveIntegerField(default=0)
    imagen = models.ImageField(upload_to='productos/')

    # Variantes de un mismo producto (por ejemplo, la cobertura del alfajor).
    # Cada variante es un Producto propio que apunta al principal: asi el
    # carrito, el stock y el pedido siguen funcionando igual, sin tocar nada,
    # y cada cobertura puede tener su precio y su foto.
    variante_de = models.ForeignKey(
        'self', on_delete=models.CASCADE, null=True, blank=True,
        related_name='variantes', verbose_name='Es variante de',
        help_text='Dejar vacío si es un producto normal.')
    variante_nombre = models.CharField(
        'Nombre de la variante', max_length=60, blank=True,
        help_text='Lo que se lee en el selector. Ej: Chocolate blanco.')
    # Cuando el producto se vende en pack, aca se dice de cuantas unidades.
    unidades_por_pack = models.PositiveIntegerField(
        'Unidades por paquete', default=1,
        help_text='Ej: 4 si la bolsita trae 4. Se usa solo para explicarlo.')
    opciones = models.ManyToManyField(
        Opcion, blank=True, related_name='productos',
        help_text='Coberturas y rellenos que el cliente puede elegir.')
    minimo = models.PositiveIntegerField(
        'Mínimo por pedido', default=0,
        help_text='0 = el mínimo general de la tienda (10). Una torta se vende desde 1.')
    en_box = models.BooleanField(
        'Disponible en Arma tu box', default=True,
        help_text='Desmarcar para productos que no caben en una caja (tortas).')
    pide_nota = models.BooleanField(
        'Pide nota al cliente', default=False,
        help_text='En el carrito aparece un campo para describir cinta y decoración.')
    # La direccion de la ficha: /productos/alfajores/ se entiende y posiciona;
    # /producto/15/ no dice nada. Se arma sola desde el nombre si queda vacia.
    slug = models.SlugField(
        'Dirección web', max_length=120, blank=True, db_index=True,
        help_text='Se completa sola desde el nombre. Cambiarla rompe los enlaces ya compartidos.')

    class Meta:
        ordering = ("orden", "nombre")

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if not self.slug:
            from django.utils.text import slugify
            base = slugify(self.nombre)[:110] or "producto"
            slug, n = base, 2
            while Producto.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        from django.urls import reverse
        if self.slug:
            return reverse("producto_ficha", args=[self.slug])
        return reverse("producto_detalle", args=[self.pk])

    def grupos_opciones(self):
        """[(tipo, "Cobertura", [opciones])], un grupo por tipo, en orden."""
        etiquetas = dict(Opcion.TIPOS)
        grupos = {}
        for op in self.opciones.all():
            if op.activa:
                grupos.setdefault(op.tipo, []).append(op)
        return [(t, etiquetas[t], grupos[t]) for t, _ in Opcion.TIPOS if t in grupos]

    def minimo_efectivo(self):
        from django.conf import settings
        return self.minimo or max(1, int(getattr(settings, "MINIMO_UNIDADES", 1)))

    def precio_lista_para(self, opcion_ids):
        """Precio SIN descuento de una combinacion de opciones.

        Si la combinacion tiene precio fijo cargado (tortas: 50 con chocolate
        no es 50 sin cobertura + un recargo parejo), manda ese. Si no, precio
        base mas los recargos de cada opcion.
        """
        clave = "-".join(str(x) for x in sorted(opcion_ids))
        fijos = {pc.clave: pc.precio for pc in self.precios_combinacion.all()}
        if clave in fijos:
            return fijos[clave]
        opciones = [op for op in self.opciones.all() if op.id in set(opcion_ids)]
        return self.precio + sum(op.recargo for op in opciones)

    def precio_para(self, opcion_ids):
        """El precio que se COBRA: con la promocion vigente aplicada.

        El descuento se aplica aqui a proposito, porque este metodo es el unico
        lugar por donde pasa el precio real: el carrito, el checkout, el pedido
        guardado, los correos y el mensaje de WhatsApp todos lo llaman. Ponerlo
        solo en la plantilla mostraria 10% de descuento y cobraria el precio
        entero, que es el bug mas caro que puede tener una tienda.
        """
        precio = self.precio_lista_para(opcion_ids)
        promo = Promocion.vigente()
        return promo.aplicar(precio) if promo else precio

    def precios_json(self):
        """{"3-8": 17990} para que la tarjeta cambie el precio al elegir."""
        import json
        # SIN descuento a proposito: el descuento lo aplica el JS una sola vez
        # al final, para los dos caminos (precio fijo y base+recargo). Si se
        # descontara aqui tambien, el precio fijo saldria con doble descuento.
        return json.dumps({pc.clave: pc.precio for pc in self.precios_combinacion.all()})

    def precio_lista_desde(self):
        """El "desde $X" SIN descuento. Es el precio tachado."""
        fijos = [pc.precio for pc in self.precios_combinacion.all()]
        return min(fijos) if fijos else self.precio

    def precio_desde(self):
        """El "desde $X" que se muestra, con la promocion vigente."""
        precio = self.precio_lista_desde()
        promo = Promocion.vigente()
        return promo.aplicar(precio) if promo else precio

    @property
    def tiene_descuento(self):
        """Para que la plantilla sepa si dibujar el precio tachado."""
        return self.precio_desde() < self.precio_lista_desde()

    def clave_inicial(self):
        """La linea de carrito con la primera opcion de cada grupo: "15-1"."""
        ids = sorted(opciones[0].id for _, _, opciones in self.grupos_opciones())
        return "-".join(str(x) for x in [self.id, *ids])

class Carrito(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)
    # estado por ejemplo: activo, pagado, cancelado (opcional)

class CarritoItem(models.Model):
    carrito = models.ForeignKey(Carrito, on_delete=models.CASCADE, related_name='items')
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    cantidad = models.PositiveIntegerField(default=1)


# --- Pedido y PedidoItem (checkout) ---
class PedidoQuerySet(models.QuerySet):
    def ventas(self):
        """Los pedidos que cuentan como venta en el panel (11-12-2026).

        Un pedido por transferencia cuenta desde que se crea, como siempre.
        Uno con tarjeta (Mercado Pago) recien cuenta cuando Mercado Pago confirma
        el pago: si el cliente abandona la pasarela, ese intento no es una venta.
        """
        return self.filter(models.Q(metodo_pago=Pedido.PAGO_TRANSFERENCIA)
                           | models.Q(estado_pago=Pedido.ESTADO_PAGADO))


class PedidoItemQuerySet(models.QuerySet):
    def de_ventas(self):
        """Las lineas de los pedidos que cuentan como venta (ver PedidoQuerySet.ventas)."""
        return self.filter(models.Q(pedido__metodo_pago=Pedido.PAGO_TRANSFERENCIA)
                           | models.Q(pedido__estado_pago=Pedido.ESTADO_PAGADO))


class Pedido(models.Model):
    TIPO_ENTREGA_RETIRO = "retiro"
    TIPO_ENTREGA_DESPACHO = "despacho"
    TIPOS_ENTREGA = [
        (TIPO_ENTREGA_RETIRO, "Retiro en punto"),
        (TIPO_ENTREGA_DESPACHO, "Despacho a domicilio"),
    ]

    nombre_cliente = models.CharField(max_length=100)
    email_cliente = models.EmailField()
    telefono = models.CharField(max_length=20)
    tipo_entrega = models.CharField(max_length=20, choices=TIPOS_ENTREGA, default=TIPO_ENTREGA_RETIRO)
    comuna_sector = models.CharField(max_length=120, default="")
    direccion = models.TextField()
    costo_despacho = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    cantidad_cajas = models.PositiveIntegerField(default=1)
    costo_caja = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    comentario_ocasion = models.TextField(default="")
    creado = models.DateTimeField(auto_now_add=True)
    total = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    # 11-12-2026: pago con tarjeta por Mercado Pago, ademas de la transferencia.
    PAGO_TRANSFERENCIA = "transferencia"
    PAGO_MERCADOPAGO = "mercadopago"
    METODOS_PAGO = [
        (PAGO_TRANSFERENCIA, "Transferencia"),
        (PAGO_MERCADOPAGO, "Tarjeta (Mercado Pago)"),
    ]
    ESTADO_PENDIENTE = "pendiente"
    ESTADO_PAGADO = "pagado"
    ESTADO_RECHAZADO = "rechazado"
    ESTADOS_PAGO = [
        (ESTADO_PENDIENTE, "Pendiente"),
        (ESTADO_PAGADO, "Pagado"),
        (ESTADO_RECHAZADO, "Rechazado"),
    ]
    # La pagina de confirmacion se abre con esta clave y no con el id: el id es
    # correlativo y cualquiera podia recorrer /checkout/exito/1/, /2/... y ver la
    # comuna, la ocasion y el total de pedidos ajenos.
    clave = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    metodo_pago = models.CharField(max_length=20, choices=METODOS_PAGO, default=PAGO_TRANSFERENCIA)
    # Solo lo mueve Mercado Pago (o la duena a mano): una transferencia queda
    # "pendiente" hasta que ella la confirme, igual que hoy.
    estado_pago = models.CharField(max_length=20, choices=ESTADOS_PAGO, default=ESTADO_PENDIENTE)
    pago_referencia = models.CharField(max_length=64, blank=True, default="")
    pagado_en = models.DateTimeField(null=True, blank=True)

    objects = PedidoQuerySet.as_manager()

    @property
    def es_tarjeta(self):
        return self.metodo_pago == self.PAGO_MERCADOPAGO

    @property
    def pagado(self):
        return self.estado_pago == self.ESTADO_PAGADO

    @property
    def cuenta_como_venta(self):
        return not self.es_tarjeta or self.pagado

    @property
    def etiqueta_pago(self):
        """Lo que ve la duena en las listas del panel: un intento con tarjeta
        abandonado no puede parecer una venta."""
        if not self.es_tarjeta:
            return "Transferencia"
        if self.pagado:
            return "Tarjeta · pagado"
        if self.estado_pago == self.ESTADO_RECHAZADO:
            return "Tarjeta · rechazado"
        return "Tarjeta · sin pagar"

    def __str__(self):
        return f"Pedido {self.id} - {self.nombre_cliente}"


class PedidoItem(models.Model):
    pedido = models.ForeignKey(Pedido, related_name='items', on_delete=models.CASCADE)
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    cantidad = models.PositiveIntegerField(default=1)
    precio = models.DecimalField(max_digits=10, decimal_places=2)  # precio unitario al momento de compra
    # Texto y no FK: el pedido tiene que seguir diciendo "Chocolate blanco"
    # aunque mañana esa cobertura se renombre o se borre.
    detalle = models.CharField(max_length=200, blank=True, default="")

    objects = PedidoItemQuerySet.as_manager()

    def __str__(self):
        return f"{self.cantidad} x {self.producto.nombre} (Pedido {self.pedido_id})"


class ProductoImagen(models.Model):
    # Sin campo de orden: la ficha las muestra despues de la foto principal en
    # el orden en que se subieron (por id). Se cargan desde el panel desde el
    # 20-11-2026; antes solo desde /admin/.
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE, related_name="imagenes")
    imagen = models.ImageField(upload_to="productos/galeria/")

    def __str__(self):
        return f"Imagen de {self.producto.nombre}"


class RedireccionProducto(models.Model):
    """La direccion de un producto que se borro y a donde lleva ahora (20-11-2026).

    Desde el panel se pueden borrar los productos que nunca se vendieron (los
    duplicados como /productos/pan-de-pascua-2/). Esa direccion pudo quedar
    compartida por WhatsApp o guardada en Google: un 404 ahi pierde la visita y
    lo que Google ya tenia ganado. Con esta fila la direccion vieja responde
    301 al destino que se eligio al borrar (otro producto o el catalogo).

    Tambien es el registro de lo borrado: que producto, cuando y quien.
    """
    slug = models.SlugField("Dirección antigua", max_length=120, unique=True, null=True, blank=True,
                            help_text="Lo que iba después de /productos/.")
    pk_antiguo = models.PositiveIntegerField(
        "Número antiguo", null=True, blank=True, db_index=True,
        help_text="El id del producto borrado, para la dirección vieja /producto/<número>/.")
    nombre = models.CharField("Producto borrado", max_length=100)
    destino = models.ForeignKey(
        Producto, on_delete=models.SET_NULL, null=True, blank=True, related_name="redirecciones_entrantes",
        help_text="A dónde lleva la dirección antigua. Vacío = el catálogo.")
    borrado_por = models.CharField(max_length=150, blank=True, default="")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-creado",)
        verbose_name = "Dirección de producto borrado"
        verbose_name_plural = "Direcciones de productos borrados"

    def __str__(self):
        return f"/productos/{self.slug}/ → {self.url_destino()}"

    def url_destino(self):
        """El producto elegido si sigue a la vista; si no, el catalogo.

        Si el destino se oculta despues, la direccion vieja no debe llevar a
        una pagina que ya no se vende: cae al catalogo hasta que vuelva.
        """
        from django.urls import reverse
        destino = self.destino
        if destino and destino.visible and destino.variante_de_id is None:
            return destino.get_absolute_url()
        return reverse("productos")


class BeneficioDiferencial(models.Model):
    titulo = models.CharField(max_length=120)
    descripcion = models.TextField()
    orden = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ("orden", "id")
        verbose_name = "Beneficio diferencial"
        verbose_name_plural = "Beneficios diferenciales"

    def __str__(self):
        return self.titulo


class Testimonio(models.Model):
    nombre = models.CharField(max_length=100)
    texto = models.TextField()
    rol = models.CharField(max_length=120, blank=True, default="")
    destacado = models.BooleanField(default=True)
    orden = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ("orden", "id")

    def __str__(self):
        return self.nombre


class PreguntaFrecuente(models.Model):
    """Preguntas frecuentes de la portada o de la ficha de un producto.

    Con producto vacio sale en la portada. Con producto, en SU ficha: las 5
    fichas tenian 115-149 palabras y ningun H2, asi que para Google no habia
    estructura que posicionar y para un asistente que responde "donde compro
    alfajores artesanales" no habia nada que citar. Lo que se cita es una
    pregunta respondida, no un parrafo de marca.
    """
    producto = models.ForeignKey(
        'Producto', on_delete=models.CASCADE, null=True, blank=True,
        related_name='preguntas',
        help_text='Vacio = sale en la portada. Con producto = sale en su ficha.')
    pregunta = models.CharField(max_length=180)
    respuesta = models.TextField()
    orden = models.PositiveIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ("orden", "id")
        verbose_name = "Pregunta frecuente"
        verbose_name_plural = "Preguntas frecuentes"

    def __str__(self):
        return self.pregunta


class CampanaEspecial(models.Model):
    titulo = models.CharField(max_length=130)
    descripcion = models.TextField()
    cta_texto = models.CharField(max_length=50, blank=True, default="")
    cta_url = models.CharField(max_length=180, blank=True, default="")
    orden = models.PositiveIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ("orden", "id")
        verbose_name = "Campana especial"
        verbose_name_plural = "Campanas especiales"

    def __str__(self):
        return self.titulo



class ClicEnlace(models.Model):
    """Un toque en un boton de dulcecita.cl/links.

    La pagina de links vive en la bio de Instagram: sin esto no hay forma de
    saber si la gente entra a pedir, escribe por WhatsApp o solo mira. Se
    guarda solo el boton y la hora; nada que identifique a la persona.
    """
    slug = models.CharField(max_length=40, db_index=True)
    creado = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-creado",)
        verbose_name = "Clic en links"
        verbose_name_plural = "Clics en links (bio de Instagram)"

    def __str__(self):
        return f"{self.slug} · {self.creado:%d-%m %H:%M}"


class PrecioCombinacion(models.Model):
    """Precio fijo de un producto para una combinacion de opciones.

    `clave` son los ids de las opciones ordenados y unidos por guion ("3-8"),
    igual que en la linea del carrito sin el id del producto.
    """
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE, related_name="precios_combinacion")
    opciones = models.ManyToManyField(Opcion, related_name="+")
    clave = models.CharField(max_length=60, editable=False, db_index=True)
    precio = models.IntegerField()

    class Meta:
        verbose_name = "Precio por combinación"
        verbose_name_plural = "Precios por combinación"
        unique_together = ("producto", "clave")

    def actualizar_clave(self):
        self.clave = "-".join(str(x) for x in sorted(self.opciones.values_list("id", flat=True)))
        PrecioCombinacion.objects.filter(pk=self.pk).update(clave=self.clave)

    def __str__(self):
        return f"{self.producto} {self.clave}: ${self.precio}"

class Promocion(models.Model):
    """Un descuento en TODO el catalogo, con fecha de inicio y de termino.

    Para campanas por fecha: Dia del Profesor, Halloween, Navidad. La duena la
    crea, le pone el porcentaje y las fechas, y el sitio se encarga del resto.

    LAS FECHAS NO SON DECORATIVAS. El descuento se aplica en `precio_para()`,
    que es el UNICO lugar por donde pasa el precio que se cobra, asi que una
    promocion vencida deja de cobrarse barata sola. La leccion viene de
    medina4x4 el 02-10-2026: una oferta sin vigencia real se sigue cobrando
    para siempre y nadie se entera.

    Solo puede haber UNA vigente a la vez (`vigente()` toma la de mayor
    descuento si se solapan dos): dos promociones encimadas es la via directa a
    cobrar un precio que la pagina no mostro.
    """
    nombre = models.CharField(
        max_length=80, help_text='Para ti. Ej: Dia del Profesor 2026.')
    porcentaje = models.PositiveSmallIntegerField(
        'Descuento (%)', validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text='Entre 1 y 60. Se aplica a todos los productos.')
    desde = models.DateField(help_text='Primer dia en que se ve el descuento.')
    hasta = models.DateField(help_text='Ultimo dia. Ese dia TODAVIA aplica.')
    etiqueta = models.CharField(
        max_length=60, default='Oferta',
        help_text='Lo que dice el sello sobre el precio. Ej: Dia del Profesor.')
    mensaje = models.CharField(
        max_length=160, blank=True,
        help_text='La franja de arriba. Ej: 10% en todo por el Dia del Profesor.')
    activa = models.BooleanField(
        default=True, help_text='Desmarcar la apaga sin borrar nada ni perder las fechas.')

    class Meta:
        ordering = ('-desde',)
        verbose_name = 'Promocion'
        verbose_name_plural = 'Promociones'

    def __str__(self):
        return f'{self.nombre} ({self.porcentaje}% · {self.desde} a {self.hasta})'

    def clean(self):
        if self.desde and self.hasta and self.hasta < self.desde:
            raise ValidationError({'hasta': 'La fecha de termino no puede ser anterior al inicio.'})

    def esta_vigente(self, hoy=None):
        hoy = hoy or timezone.localdate()
        return bool(self.activa and self.desde <= hoy <= self.hasta)

    @classmethod
    def vigente(cls, hoy=None):
        """La promocion que corre hoy, o None.

        Si dos se solapan gana la de MAYOR descuento: si la duena dejo dos
        encimadas por error, el cliente paga el precio mas bajo de los dos que
        pudo haber visto. Equivocarse hacia el cliente es barato; cobrarle mas
        de lo que vio, no.
        """
        # 16-10-2026: se llamaba UNA vez por cada precio dibujado (37 consultas
        # en la portada, 61 en el catalogo) y con la base en Neon cada una
        # cuesta un viaje de red: la portada tardaba 3-4 s. Dentro de una visita
        # se consulta UNA vez y se recuerda solo durante esa visita (ver
        # MemoriaPorVisita en middleware.py): sin cache compartida, una
        # promocion recien guardada en el panel se ve en la visita siguiente.
        memoria = _MEMORIA_VISITA.get()
        if hoy is None and memoria is not None and "promocion" in memoria:
            return memoria["promocion"]
        promo = (cls.objects.filter(activa=True, desde__lte=hoy or timezone.localdate(),
                                    hasta__gte=hoy or timezone.localdate())
                 .order_by('-porcentaje').first())
        if hoy is None and memoria is not None:
            memoria["promocion"] = promo
        return promo

    def aplicar(self, precio):
        """El precio con el descuento, redondeado a peso."""
        return int(round(precio * (100 - self.porcentaje) / 100))
