"""
Comprovante de pagamento do curso (PDF, JPG ou PNG) e a regra que libera o certificado.

- O conteúdo é conferido de verdade (PDF com pypdf, sem scripts; imagem com Pillow, sem EXIF/GPS), não só a extensão.
- Nome do arquivo aleatório, armazenamento privado (o mesmo dos certificados: pasta local ou S3/R2) e download só pela view
  protegida. Anexar, trocar, remover e baixar ficam no histórico (quem e quando).
- `motivo_bloqueio_certificado` é a regra única do certificado: usada no botão (tela) E na view (servidor).
"""
import os
import uuid

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction

from .models import Aluno, ComprovanteAluno, HistoricoAluno, HistoricoComprovante

ACOES = HistoricoComprovante.Acao
MENSAGEM_TIPO = "Envie o comprovante em PDF, JPEG ou PNG."
SEM_COMPROVANTE = "Anexe o comprovante de pagamento para emitir o certificado."
SEM_APROVACAO = "O aluno precisa estar com a situação Aprovado para emitir o certificado."


def limite_bytes():
    return int(float(os.environ.get("COMPROVANTE_MAX_MB", "5")) * 1024 * 1024)


def processar(arquivo):
    from regravacoes import anexos

    limite = limite_bytes()
    if arquivo.size > limite:
        raise ValidationError(f"Arquivo muito grande. O tamanho máximo é {limite / 1024 / 1024:g} MB.")
    cabecalho = arquivo.read(8)
    arquivo.seek(0)
    if not (cabecalho[:5] == b"%PDF-" or cabecalho[:3] == b"\xff\xd8\xff" or cabecalho[:8] == b"\x89PNG\r\n\x1a\n"):
        raise ValidationError(MENSAGEM_TIPO)
    try:
        dados = anexos.processar_com_limite(arquivo, limite)
    except ValidationError:
        raise ValidationError(MENSAGEM_TIPO)
    return {"conteudo": dados["conteudo"], "content_type": dados["content_type"], "nome_original": dados["nome_original"]}


def registrar(aluno, acao, usuario, detalhe=""):
    HistoricoComprovante.objects.create(aluno=aluno, acao=acao, usuario=usuario, detalhe=detalhe[:200])


@transaction.atomic
def anexar(aluno, dados, usuario):
    anterior = ComprovanteAluno.objects.filter(aluno=aluno).first()
    apagar = None
    if anterior:
        apagar = (anterior.arquivo.storage, anterior.arquivo.name)
        anterior.delete()
    comprovante = ComprovanteAluno(
        aluno=aluno, content_type=dados["content_type"], tamanho=len(dados["conteudo"]),
        nome_original=dados["nome_original"], enviado_por=usuario)
    comprovante.arquivo.save(f"{uuid.uuid4().hex}.{comprovante.extensao}", ContentFile(dados["conteudo"]), save=False)
    comprovante.save()
    acao = ACOES.TROCADO if anterior else ACOES.ANEXADO
    registrar(aluno, acao, usuario, dados["nome_original"])
    from . import historico_aluno
    historico_aluno.registrar(
        aluno, HistoricoAluno.Tipo.COMPROVANTE, "Comprovante substituído" if anterior else "Comprovante anexado", usuario)
    if apagar:
        def limpar(armazenamento=apagar[0], nome=apagar[1]):
            try:
                armazenamento.delete(nome)
            except Exception:
                pass
        transaction.on_commit(limpar)
    return acao


@transaction.atomic
def remover(aluno, usuario, estornar=False, motivo=""):
    """
    Remove o arquivo (o certificado volta a ficar bloqueado). O recebimento NÃO é apagado sozinho: só com `estornar=True`
    (motivo obrigatório; mês fechado barra tudo, e então nem o arquivo é removido).
    """
    from . import cobranca, historico_aluno
    comprovante = ComprovanteAluno.objects.filter(aluno=aluno).first()
    if not comprovante:
        return False
    if estornar:
        cobranca.estornar_pagamento(aluno, usuario, motivo)
    comprovante.delete()
    registrar(aluno, ACOES.REMOVIDO, usuario)
    historico_aluno.registrar(aluno, HistoricoAluno.Tipo.COMPROVANTE, "Comprovante removido", usuario)
    return True


def motivo_bloqueio_certificado(aluno):
    """Texto do que falta para liberar o certificado ("" = liberado). Exige comprovante anexado E situação Aprovado."""
    faltas = []
    if not aluno.tem_comprovante:
        faltas.append(SEM_COMPROVANTE)
    if aluno.situacao != Aluno.Situacao.APROVADO:
        faltas.append(SEM_APROVACAO)
    return " ".join(faltas)
