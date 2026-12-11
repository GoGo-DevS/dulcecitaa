"""Pago con tarjeta (Mercado Pago) y clave secreta del pedido web (11-12-2026).

Solo AGREGA columnas. Los pedidos que ya existen quedan como transferencia
pendiente, que es exactamente lo que eran.

La clave va en tres pasos porque un default=uuid4 en AddField le pone la MISMA
clave a todas las filas existentes y el indice unico fallaria: primero se agrega
sin unique, despues se llena una por una, y recien ahi se exige unica.
"""
import uuid

from django.db import migrations, models


def llenar_claves(apps, schema_editor):
    Pedido = apps.get_model("BebesitaAPP", "Pedido")
    for pedido in Pedido.objects.all().only("id"):
        Pedido.objects.filter(pk=pedido.pk).update(clave=uuid.uuid4())


class Migration(migrations.Migration):

    dependencies = [
        ("BebesitaAPP", "0022_torta_unica_y_nombres"),
    ]

    operations = [
        migrations.AddField(
            model_name="pedido",
            name="metodo_pago",
            field=models.CharField(choices=[("transferencia", "Transferencia"), ("mercadopago", "Tarjeta (Mercado Pago)")],
                                   default="transferencia", max_length=20),
        ),
        migrations.AddField(
            model_name="pedido",
            name="estado_pago",
            field=models.CharField(choices=[("pendiente", "Pendiente"), ("pagado", "Pagado"), ("rechazado", "Rechazado")],
                                   default="pendiente", max_length=20),
        ),
        migrations.AddField(
            model_name="pedido",
            name="pago_referencia",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="pedido",
            name="pagado_en",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="pedido",
            name="clave",
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.RunPython(llenar_claves, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="pedido",
            name="clave",
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
    ]
