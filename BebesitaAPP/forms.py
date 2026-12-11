from django import forms


class BaseStyledForm(forms.Form):
    """Aplica clases base neutrales para estilos propios del proyecto."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css_class = "field-input"
            if isinstance(field.widget, forms.Textarea):
                field.widget.attrs.setdefault("rows", 4)
                css_class = "field-input field-textarea"
            current = field.widget.attrs.get("class", "")
            field.widget.attrs["class"] = f"{current} {css_class}".strip()


class ContactoForm(BaseStyledForm):
    nombre = forms.CharField(max_length=100, label="Nombre")
    email = forms.EmailField(label="Email")
    mensaje = forms.CharField(label="Mensaje", widget=forms.Textarea)


class CorporativoForm(BaseStyledForm):
    nombre = forms.CharField(max_length=100, label="Tu nombre")
    empresa = forms.CharField(max_length=120, label="Empresa")
    email = forms.EmailField(label="Correo")
    telefono = forms.CharField(max_length=20, label="Telefono")
    mensaje = forms.CharField(label="Describe tu pedido", widget=forms.Textarea)

    def clean_telefono(self):
        telefono = self.cleaned_data["telefono"].strip()
        permitidos = set("+0123456789 -()")
        if len(telefono) < 8 or any(char not in permitidos for char in telefono):
            raise forms.ValidationError("Ingresa un telefono valido.")
        return telefono


class CheckoutForm(BaseStyledForm):
    TIPO_ENTREGA_RETIRO = "retiro"
    TIPO_ENTREGA_DESPACHO = "despacho"
    TIPOS_ENTREGA = [
        (TIPO_ENTREGA_RETIRO, "Retiro en punto"),
        (TIPO_ENTREGA_DESPACHO, "Despacho a domicilio"),
    ]
    PAGO_TRANSFERENCIA = "transferencia"
    PAGO_MERCADOPAGO = "mercadopago"

    nombre = forms.CharField(max_length=100, label="Nombre")
    email = forms.EmailField(label="Email")
    telefono = forms.CharField(max_length=20, label="Telefono")
    tipo_entrega = forms.ChoiceField(label="Metodo de entrega", choices=TIPOS_ENTREGA)
    # 11-12-2026: comuna y direccion solo se piden para DESPACHO. Antes eran
    # obligatorias tambien para retirar, y quien retiraba tenia que inventar una
    # direccion para poder comprar (5 llegaron al checkout en 30 dias, 0 compraron).
    comuna_sector = forms.CharField(max_length=120, label="Comuna o sector", required=False)
    direccion = forms.CharField(label="Direccion", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    # Sin campo de cajas: el pedido normal va en bolsa y la duena decide como
    # lo manda. La caja se cobra solo en "Arma tu box".
    comentario_ocasion = forms.CharField(
        label="¿Para qué ocasión es? (opcional)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Si es un regalo o una fecha especial, cuéntanos.",
    )
    # Las opciones salen del entorno (ver __init__): sin Mercado Pago activo solo
    # existe la transferencia y la plantilla no muestra la eleccion.
    metodo_pago = forms.ChoiceField(label="Cómo pagas", required=False, widget=forms.RadioSelect)

    def __init__(self, *args, tarjeta=False, **kwargs):
        super().__init__(*args, **kwargs)
        # Las dos opciones existen siempre para que un formulario abierto antes de
        # apagar la tarjeta no falle con "opcion invalida": clean_metodo_pago lo
        # baja a transferencia. La plantilla solo muestra la eleccion con tarjeta.
        self.fields["metodo_pago"].choices = [
            (self.PAGO_MERCADOPAGO, "Tarjeta de crédito o débito"),
            (self.PAGO_TRANSFERENCIA, "Transferencia"),
        ]
        self.fields["metodo_pago"].widget.attrs["class"] = "pago-opcion__radio"
        self.tarjeta = tarjeta

    def clean_telefono(self):
        telefono = self.cleaned_data["telefono"].strip()
        permitidos = set("+0123456789 -()")
        if len(telefono) < 8 or any(char not in permitidos for char in telefono):
            raise forms.ValidationError("Ingresa un telefono valido.")
        return telefono

    def clean_metodo_pago(self):
        # Sin eleccion, o con la tarjeta apagada => transferencia.
        metodo = self.cleaned_data.get("metodo_pago")
        if not self.tarjeta or metodo != self.PAGO_MERCADOPAGO:
            return self.PAGO_TRANSFERENCIA
        return metodo

    def clean(self):
        cleaned = super().clean()
        tipo_entrega = cleaned.get("tipo_entrega")
        direccion = (cleaned.get("direccion") or "").strip()
        comuna = (cleaned.get("comuna_sector") or "").strip()

        if tipo_entrega == self.TIPO_ENTREGA_DESPACHO:
            if not comuna:
                self.add_error("comuna_sector", "Indica la comuna para el despacho.")
            if len(direccion) < 8:
                self.add_error("direccion", "Ingresa una direccion completa para el despacho.")

        return cleaned
