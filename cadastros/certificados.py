"""
Certificado do aluno (arquivo anexado pela equipe; o sistema não gera certificados).

- Aceita PDF, JPEG e PNG; o conteúdo é conferido DE VERDADE (PDF com pypdf, sem scripts; imagem com Pillow, sem EXIF/GPS).
- Limite de tamanho configurável: CERTIFICADO_MAX_MB (padrão 10 MB).
- O arquivo vai para o armazenamento privado (o mesmo do Vip/Regravações: pasta local ou S3 por variável de ambiente), com
  nome aleatório, e só sai pela view protegida. Anexar, trocar, remover e baixar ficam no histórico.
"""
import os
import re
import uuid

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction

from .models import CertificadoAluno, HistoricoCertificado

ACOES = HistoricoCertificado.Acao
MENSAGEM_TIPO = "Envie o certificado em PDF, JPEG ou PNG."


def limite_bytes():
    return int(float(os.environ.get("CERTIFICADO_MAX_MB", "10")) * 1024 * 1024)


def processar(arquivo):
    """Devolve {conteudo, content_type, nome_original} ou levanta ValidationError (em português)."""
    from regravacoes import anexos          # a mesma verificação de PDF e imagem dos anexos de Regravações

    limite = limite_bytes()
    if arquivo.size > limite:
        raise ValidationError(f"Arquivo muito grande. O tamanho máximo é {limite / 1024 / 1024:g} MB.")
    cabecalho = arquivo.read(8)
    arquivo.seek(0)
    if not (cabecalho[:5] == b"%PDF-" or cabecalho[:3] == b"\xff\xd8\xff" or cabecalho[:8] == b"\x89PNG\r\n\x1a\n"):
        raise ValidationError(MENSAGEM_TIPO)      # WebP, GIF, Word etc. não valem aqui
    try:
        dados = anexos.processar_com_limite(arquivo, limite)
    except ValidationError:
        raise ValidationError(MENSAGEM_TIPO)
    return {"conteudo": dados["conteudo"], "content_type": dados["content_type"], "nome_original": dados["nome_original"]}


def registrar(aluno, acao, usuario, detalhe=""):
    HistoricoCertificado.objects.create(aluno=aluno, acao=acao, usuario=usuario, detalhe=detalhe[:200])


@transaction.atomic
def anexar(aluno, dados, usuario):
    """Anexa ou troca (um certificado por aluno). Devolve a ação feita (ANEXADO ou TROCADO)."""
    anterior = CertificadoAluno.objects.filter(aluno=aluno).first()
    apagar = None
    if anterior:
        apagar = (anterior.arquivo.storage, anterior.arquivo.name)
        anterior.delete()
    certificado = CertificadoAluno(
        aluno=aluno, content_type=dados["content_type"], tamanho=len(dados["conteudo"]),
        nome_original=dados["nome_original"], enviado_por=usuario)
    certificado.arquivo.save(f"{uuid.uuid4().hex}.{certificado.extensao}", ContentFile(dados["conteudo"]), save=False)
    certificado.save()
    acao = ACOES.TROCADO if anterior else ACOES.ANEXADO
    registrar(aluno, acao, usuario, dados["nome_original"])
    if apagar:
        def limpar(armazenamento=apagar[0], nome=apagar[1]):
            try:
                armazenamento.delete(nome)
            except Exception:
                pass
        transaction.on_commit(limpar)
    return acao


@transaction.atomic
def remover(aluno, usuario):
    certificado = CertificadoAluno.objects.filter(aluno=aluno).first()
    if not certificado:
        return False
    certificado.delete()          # o arquivo sai do armazenamento pelo sinal post_delete
    registrar(aluno, ACOES.REMOVIDO, usuario)
    return True


def nome_do_download(certificado):
    """"Certificado - Nome do aluno - Turma.pdf", sem caracteres que o sistema de arquivos não aceita."""
    aluno = certificado.aluno
    bruto = f"Certificado - {aluno.nome} - {aluno.turma.nome}"
    limpo = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", bruto)
    limpo = re.sub(r"\s+", " ", limpo).strip()[:150]
    return f"{limpo}.{certificado.extensao}"
