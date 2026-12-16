from django.apps import AppConfig


class CadastrosConfig(AppConfig):
    name = 'cadastros'

    def ready(self):
        from . import historico_aluno  # noqa: F401  (liga os sinais do histórico do aluno)
