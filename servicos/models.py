from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse


class TipoServico(models.Model):
    class Categoria(models.TextChoices):
        VISTORIA = "vistoria_cautelar", "Vistoria cautelar"
        CONSULTA = "consulta", "Consulta veicular"
        REGRAVACAO = "regravacao", "Regravação"
        CAPACITACAO = "capacitacao", "Capacitação"
        LIMPEZA = "limpeza", "Limpeza"
        REPAROS = "pequenos_reparos", "Pequenos reparos"

    nome = models.CharField("nome", max_length=120)
    categoria = models.CharField("categoria", max_length=30, choices=Categoria.choices)
    valor_padrao = models.DecimalField(
        "valor padrão (R$)", max_digits=10, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"), "O valor não pode ser negativo.")],
    )
    ativo = models.BooleanField("ativo", default=True)
    # Só para cursos (categoria Capacitação): vão para o aluno, as listas e o certificado.
    carga_horaria = models.PositiveSmallIntegerField("carga horária do curso (horas)", null=True, blank=True)
    sigla_curso = models.CharField(
        "sigla do curso", max_length=12, blank=True, default="", db_default="", help_text="Ex.: CFVV (formação) ou CRVV (reciclagem).")
    conteudo_programatico = models.TextField(
        "conteúdo programático", blank=True, default="", db_default="", help_text="Sai no verso do certificado. Uma linha por item.")
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="cadastrado por", null=True, blank=True, editable=False,
        on_delete=models.SET_NULL, related_name="+")

    class Meta:
        verbose_name = "tipo de serviço"
        verbose_name_plural = "tipos de serviço"
        ordering = ["categoria", "nome"]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("servico_detalhe", args=[self.pk])
