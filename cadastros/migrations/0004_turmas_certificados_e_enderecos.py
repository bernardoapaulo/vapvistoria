"""Etapa 1 de 3: cria Turma, certificados e campos novos do Aluno (a turma do aluno começa opcional, só até a etapa 2)."""
import django.db.models.deletion
import django.utils.timezone
import vip_preparacao.armazenamento
from django.conf import settings
from django.db import migrations, models

import cadastros.validators


class Migration(migrations.Migration):

    dependencies = [
        ("cadastros", "0003_aluno_novos_campos_e_documentos"),
        ("servicos", "0002_criado_por"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Turma",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nome", models.CharField(error_messages={"unique": "Já existe uma turma com este nome."}, help_text="Ex.: Turma 01/2026.", max_length=100, unique=True, verbose_name="nome/código")),
                ("curso_outro", models.CharField(blank=True, max_length=120, verbose_name="curso (texto livre)")),
                ("data_inicio", models.DateField(verbose_name="data de início")),
                ("data_termino", models.DateField(blank=True, null=True, verbose_name="data de término")),
                ("datas_aproximadas", models.BooleanField(default=False, help_text="Marque para turmas antigas, cujas datas não são exatas.", verbose_name="datas aproximadas")),
                ("dias_horario", models.CharField(blank=True, help_text="Ex.: Seg. a sex., 19h às 22h.", max_length=150, verbose_name="dias e horário")),
                ("carga_horaria", models.PositiveSmallIntegerField(blank=True, null=True, verbose_name="carga horária (horas)")),
                ("instrutor", models.CharField(blank=True, max_length=120, verbose_name="instrutor")),
                ("local", models.CharField(blank=True, max_length=150, verbose_name="local")),
                ("vagas", models.PositiveSmallIntegerField(blank=True, null=True, verbose_name="número de vagas")),
                ("status", models.CharField(choices=[("planejada", "Planejada"), ("em_andamento", "Em andamento"), ("concluida", "Concluída"), ("cancelada", "Cancelada")], default="planejada", max_length=14, verbose_name="status")),
                ("observacoes", models.TextField(blank=True, verbose_name="observações")),
                ("provisoria", models.BooleanField(default=False, editable=False, verbose_name="turma provisória")),
                ("origem", models.CharField(choices=[("manual", "Cadastro manual"), ("importado", "Importado")], default="manual", editable=False, max_length=10, verbose_name="origem")),
                ("importado_em", models.DateField(blank=True, editable=False, null=True, verbose_name="data da importação")),
                ("criado_em", models.DateTimeField(auto_now_add=True, verbose_name="criada em")),
                ("atualizado_em", models.DateTimeField(auto_now=True, verbose_name="alterada em")),
                ("criado_por", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL, verbose_name="criada por")),
                ("curso", models.ForeignKey(blank=True, help_text="Escolha um tipo de serviço de Capacitação ou descreva o curso no campo abaixo.", limit_choices_to={"categoria": "capacitacao"}, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="turmas", to="servicos.tiposervico", verbose_name="curso (tipo de serviço)")),
            ],
            options={"verbose_name": "turma", "verbose_name_plural": "turmas", "ordering": ["-data_inicio", "nome"]},
        ),
        migrations.AlterModelOptions(
            name="aluno",
            options={
                "ordering": ["nome"], "verbose_name": "aluno", "verbose_name_plural": "alunos",
                "permissions": [
                    ("anexar_certificado", "Pode anexar, trocar e remover certificados de alunos"),
                    ("baixar_certificado", "Pode baixar certificados de alunos"),
                    ("exportar_alunos", "Pode exportar a lista de alunos em CSV"),
                ],
            },
        ),
        migrations.AlterField(
            model_name="aluno", name="endereco",
            field=models.CharField(default="", max_length=255, verbose_name="rua/logradouro"),
        ),
        migrations.AddField(
            model_name="aluno", name="numero",
            field=models.CharField(blank=True, help_text="Número da residência (ex.: 120 ou S/N).", max_length=15, verbose_name="número"),
        ),
        migrations.AddField(model_name="aluno", name="bairro", field=models.CharField(blank=True, max_length=80, verbose_name="bairro")),
        migrations.AddField(model_name="aluno", name="cidade", field=models.CharField(blank=True, max_length=80, verbose_name="cidade")),
        migrations.AddField(
            model_name="aluno", name="origem",
            field=models.CharField(choices=[("manual", "Cadastro manual"), ("importado", "Importado")], default="manual", editable=False, max_length=10, verbose_name="origem do cadastro"),
        ),
        migrations.AddField(
            model_name="aluno", name="importado_em",
            field=models.DateField(blank=True, editable=False, null=True, verbose_name="data da importação"),
        ),
        migrations.AddField(
            model_name="aluno", name="turma",
            field=models.ForeignKey(null=True, help_text="Todo aluno pertence a uma turma.", on_delete=django.db.models.deletion.PROTECT, related_name="alunos", to="cadastros.turma", verbose_name="turma"),
        ),
        migrations.CreateModel(
            name="CertificadoAluno",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("arquivo", models.FileField(storage=vip_preparacao.armazenamento.armazenamento_fotos, upload_to="certificados/%Y/%m/", verbose_name="arquivo")),
                ("nome_original", models.CharField(blank=True, max_length=150, verbose_name="nome do arquivo enviado")),
                ("content_type", models.CharField(max_length=30)),
                ("tamanho", models.PositiveIntegerField(default=0)),
                ("enviado_em", models.DateTimeField(default=django.utils.timezone.now)),
                ("aluno", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="certificado", to="cadastros.aluno")),
                ("enviado_por", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name": "certificado de aluno", "verbose_name_plural": "certificados de alunos"},
        ),
        migrations.CreateModel(
            name="HistoricoCertificado",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("acao", models.CharField(choices=[("anexado", "Anexado"), ("trocado", "Trocado"), ("removido", "Removido"), ("baixado", "Baixado")], max_length=10, verbose_name="ação")),
                ("detalhe", models.CharField(blank=True, max_length=200, verbose_name="detalhe")),
                ("data_hora", models.DateTimeField(default=django.utils.timezone.now, verbose_name="data e hora")),
                ("aluno", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="historico_certificado", to="cadastros.aluno")),
                ("usuario", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL, verbose_name="usuário")),
            ],
            options={"verbose_name": "histórico de certificado", "verbose_name_plural": "históricos de certificados", "ordering": ["-data_hora", "-id"]},
        ),
    ]
