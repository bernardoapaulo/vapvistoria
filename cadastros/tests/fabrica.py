"""Ajudas para os testes: todo aluno precisa de turma, então estas funções criam uma quando não é informada."""
from datetime import date

from cadastros.models import Aluno, Turma


def criar_turma(nome="Turma de Teste", **extra):
    dados = {"data_inicio": date(2026, 1, 10), "curso_outro": "Curso de teste"}
    dados.update(extra)
    turma, _ = Turma.objects.get_or_create(nome=nome, defaults=dados)
    return turma


def criar_aluno(nome="Aluno Teste", celular="3", turma=None, **extra):
    return Aluno.objects.create(nome=nome, celular=celular, turma=turma or criar_turma(), **extra)


def curso_de_teste(nome="Curso de Teste", carga=10, sigla="", conteudo=""):
    from servicos.models import TipoServico
    curso, _ = TipoServico.objects.get_or_create(nome=nome, categoria="capacitacao", defaults={
        "valor_padrao": "0", "carga_horaria": carga, "sigla_curso": sigla, "conteudo_programatico": conteudo})
    return curso


def liberar_certificado(aluno):
    """Deixa o certificado do aluno liberável: situação Aprovado e comprovante de pagamento anexado (registro de teste)."""
    from cadastros.models import ComprovanteAluno
    Aluno.objects.filter(pk=aluno.pk).update(situacao=Aluno.Situacao.APROVADO)
    aluno.situacao = Aluno.Situacao.APROVADO
    ComprovanteAluno.objects.get_or_create(aluno=aluno, defaults={
        "arquivo": "comprovantes/teste.pdf", "content_type": "application/pdf", "tamanho": 10})
