"""
Confere se o armazenamento de arquivos está funcionando: grava um arquivo FICTÍCIO, lê de volta, compara e apaga.

  python manage.py testar_armazenamento

Vale para o local e para o Cloudflare R2 (FOTOS_STORAGE=s3). Nunca mostra as chaves e não toca em nenhum arquivo real.
"""
import uuid

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError

from vip_preparacao.armazenamento import armazenamento_fotos, usa_nuvem

CONTEUDO = b"arquivo ficticio de teste do armazenamento"


class Command(BaseCommand):
    help = "Grava, lê e apaga um arquivo fictício para conferir o armazenamento (local ou R2/S3)."

    def handle(self, *args, **opcoes):
        self.stdout.write("Armazenamento: " + ("NUVEM (S3/R2)" if usa_nuvem() else "LOCAL (pasta do computador/servidor)"))
        etapa = "configurar"
        try:
            armazenamento = armazenamento_fotos()
            etapa = "gravar"
            nome = armazenamento.save(f"teste/{uuid.uuid4().hex}.txt", ContentFile(CONTEUDO))
            try:
                etapa = "ler"
                with armazenamento.open(nome, "rb") as arquivo:
                    lido = arquivo.read()
                if lido != CONTEUDO:
                    raise CommandError("O arquivo lido é diferente do gravado.")
            finally:
                etapa_apagar = "apagar"
                armazenamento.delete(nome)
            etapa = etapa_apagar
            if armazenamento.exists(nome):
                raise CommandError("O arquivo de teste não foi apagado.")
        except CommandError:
            raise
        except Exception as erro:     # mostra só o tipo e o começo da mensagem (sem chaves)
            raise CommandError(f"Falhou ao {etapa}: {type(erro).__name__}: {str(erro)[:300]}")
        self.stdout.write(self.style.SUCCESS("OK: gravou, leu e apagou um arquivo de teste. O armazenamento está funcionando."))
        if not usa_nuvem():
            self.stdout.write("Atenção: em hospedagem com disco temporário, arquivos locais se perdem. Use FOTOS_STORAGE=s3.")
