from decimal import Decimal

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


def da_casette_a_pagamenti(apps, schema_editor):
    Casetta, Pagamento = apps.get_model("bvm", "Casetta"), apps.get_model("bvm", "Pagamento")
    for c in Casetta.objects.all():
        for tipo in ("acconto", "saldo"):
            if getattr(c, tipo):
                Pagamento.objects.create(casetta=c, tipo=tipo, importo=getattr(c, tipo), data=getattr(c, f"{tipo}_data"),
                                         metodo=getattr(c, f"{tipo}_metodo") or "bonifico")


class Migration(migrations.Migration):
    dependencies = [("bvm", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="Pagamento",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("tipo", models.CharField(choices=[("acconto", "Acconto"), ("saldo", "Saldo")], max_length=10)),
                ("importo", models.DecimalField(decimal_places=2, max_digits=9, verbose_name="cifra",
                                                validators=[django.core.validators.MinValueValidator(Decimal("0.01"))])),
                ("metodo", models.CharField(choices=[("contanti", "Cash"), ("satispay", "Satispay"), ("bonifico", "Bonifico"),
                                                     ("scalato", "Scalare")], max_length=10, verbose_name="metodo")),
                ("data", models.DateField(null=True, verbose_name="data")),
                ("casetta", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="pagamenti", to="bvm.casetta")),
            ],
            options={"ordering": ["data", "pk"]},
        ),
        migrations.RunPython(da_casette_a_pagamenti, migrations.RunPython.noop),
    ]
