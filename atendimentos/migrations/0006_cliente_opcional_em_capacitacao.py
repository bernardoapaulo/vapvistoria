"""O cliente passa a ser opcional no banco; a regra "obrigatório fora de capacitação" fica em Atendimento.clean()."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("atendimentos", "0005_pagamento_calculado"),
        ("cadastros", "0006_remover_cliente_e_exigir_turma"),
    ]

    operations = [
        migrations.AlterField(
            model_name="atendimento", name="cliente",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="atendimentos", to="cadastros.cliente", verbose_name="cliente"),
        ),
    ]
