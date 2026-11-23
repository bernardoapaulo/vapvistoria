"""Etapa 3 de 3: remove "cliente vinculado" do aluno e torna a turma obrigatória."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("cadastros", "0005_alunos_para_turma_provisoria")]

    operations = [
        migrations.RemoveField(model_name="aluno", name="cliente"),
        migrations.AlterField(
            model_name="aluno", name="turma",
            field=models.ForeignKey(help_text="Todo aluno pertence a uma turma.", on_delete=django.db.models.deletion.PROTECT, related_name="alunos", to="cadastros.turma", verbose_name="turma"),
        ),
    ]
