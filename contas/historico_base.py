"""
Base ÚNICA dos históricos em linha do tempo (Vip/Preparação e Aluno): "o que mudou, de quê para quê, quem e quando".

- Só se acrescenta: salvar de novo, excluir (objeto, queryset ou update em lote) é barrado. A única exclusão possível é a
  em cascata, quando o próprio registro dono do histórico é apagado.
- `usuario_atual` guarda, durante a requisição, quem está logado; assim o histórico sabe QUEM fez a mudança também nos
  caminhos que não passam por tela (importação, comandos, sinais). Sem usuário: "sistema".
- A tela é um componente só: templates/partials/linha_do_tempo.html.
"""
from contextvars import ContextVar

from django.conf import settings
from django.db import models
from django.utils import timezone

_usuario = ContextVar("usuario_do_historico", default=None)


def usuario_atual():
    usuario = _usuario.get()
    return usuario if usuario is not None and getattr(usuario, "is_authenticated", False) else None


class UsuarioAtualMiddleware:
    """Guarda o usuário da requisição para o histórico. Não altera nada na resposta."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        marca = _usuario.set(getattr(request, "user", None))
        try:
            return self.get_response(request)
        finally:
            _usuario.reset(marca)


class SomenteAcrescentarQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise models.ProtectedError("O histórico só aceita novos registros.", set())

    def delete(self):
        raise models.ProtectedError("O histórico não pode ser apagado.", set())


class HistoricoBase(models.Model):
    """Campos comuns. Cada histórico define o seu `tipo` (com opções) e a chave para o registro dono."""

    valor_anterior = models.CharField("de", max_length=300, blank=True)
    valor_novo = models.CharField("para", max_length=300)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="usuário", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+")
    data_hora = models.DateTimeField("data e hora", default=timezone.now)

    objects = SomenteAcrescentarQuerySet.as_manager()

    class Meta:
        abstract = True
        ordering = ["-data_hora", "-id"]       # da mais recente para a mais antiga

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.valor_anterior} -> {self.valor_novo}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise models.ProtectedError("O histórico não pode ser alterado.", {self})
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("O histórico não pode ser apagado.", {self})


def pagina_do_historico(consulta, request, por_pagina=20, parametro="historico"):
    """Página do histórico (mais recente primeiro) para o componente partials/linha_do_tempo.html."""
    from django.core.paginator import Paginator
    return Paginator(consulta, por_pagina).get_page(request.GET.get(parametro))


from contextlib import contextmanager


@contextmanager
def como_usuario(usuario):
    """Faz o histórico atribuir as mudanças a este usuário (comandos e dados fictícios)."""
    marca = _usuario.set(usuario)
    try:
        yield
    finally:
        _usuario.reset(marca)
