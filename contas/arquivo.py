"""
"Excluir" um serviço ou pagamento é ARQUIVAR: o registro fica no banco (com quem, quando e por quê), some das listas
e dos totais e, quando faz sentido, o Administrador pode restaurar.

`objects` só enxerga os ativos; `todos` enxerga também os excluídos. Acessos diretos de um registro a outro
(recebimento.atendimento, item.atendimento) continuam funcionando mesmo que o alvo esteja excluído.
"""
from django.conf import settings
from django.db import models


class Arquivavel(models.Model):
    excluido_em = models.DateTimeField("excluído em", null=True, blank=True, editable=False, db_index=True)
    excluido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="excluído por", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+", editable=False)
    motivo_exclusao = models.CharField("motivo da exclusão", max_length=300, blank=True, default="", db_default="", editable=False)

    class Meta:
        abstract = True

    @property
    def excluido(self):
        return self.excluido_em is not None


def gerenciadores(queryset_classe):
    """(objects, todos): o primeiro (padrão) esconde os excluídos."""
    class Ativos(models.Manager.from_queryset(queryset_classe)):
        def get_queryset(self):
            return super().get_queryset().filter(excluido_em__isnull=True)

    return Ativos(), queryset_classe.as_manager()
