from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("bvm", "0002_pagamenti")]

    operations = [
        *[migrations.RemoveField("casetta", f"{tipo}{campo}") for tipo in ("acconto", "saldo") for campo in ("", "_data", "_metodo")],
        migrations.AlterField("partecipante", "vestibilita", models.CharField(
            blank=True, choices=[("M", "Maschile"), ("F", "Femminile")], max_length=1, verbose_name="vestibilità")),
    ]
