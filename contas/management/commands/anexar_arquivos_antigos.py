"""
Anexa aos alunos os arquivos já preparados e conferidos (`preparar_arquivos_antigos`).

  python manage.py anexar_arquivos_antigos --pasta importacao_local/so_2026              # simulação
  python manage.py anexar_arquivos_antigos --pasta importacao_local/so_2026 --gravar

- Nunca substitui arquivo que o aluno já tenha: rodar de novo continua de onde parou.
- Banco online exige --banco-nao-local E FOTOS_STORAGE=s3 (senão o registro apontaria para um arquivo preso neste computador).
  Banco local não aceita FOTOS_STORAGE=s3, para não enviar documentos reais à nuvem sem querer.
- Na tela aparecem só contagens e números de linha da planilha.
"""
import os
from collections import Counter

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from cadastros import certificados
from cadastros.importacao.leitura import cpf_valido
from cadastros.models import Aluno, CertificadoAluno
from vip_preparacao.armazenamento import usa_nuvem

from .importar_alunos_antigos import _importar, _ler, _txt


def achar_aluno(linha):
    cpf = cpf_valido(_txt(linha["cpf"]))
    if cpf:
        return Aluno.objects.filter(cpf=cpf).first()
    achados = list(Aluno.objects.filter(nome__iexact=_txt(linha["nome"]), turma__nome=_txt(linha["turma_sugerida"]))[:2])
    return achados[0] if len(achados) == 1 else None


class Command(BaseCommand):
    help = "Anexa os documentos preparados aos alunos. Simulação por padrão; --gravar grava."

    def add_arguments(self, parser):
        parser.add_argument("--pasta", default="importacao_local", help="Pasta com a planilha revisao_alunos.csv.")
        parser.add_argument("--arquivos", default="importacao_local/arquivos_prontos")
        parser.add_argument("--gravar", action="store_true")
        parser.add_argument("--banco-nao-local", action="store_true")

    def handle(self, *args, pasta, arquivos, gravar, banco_nao_local, **opcoes):
        planilha, manifesto = os.path.join(pasta, "revisao_alunos.csv"), os.path.join(arquivos, "manifesto.csv")
        if not (os.path.isfile(planilha) and os.path.isfile(manifesto)):
            raise CommandError("Planilha ou manifesto não encontrados. Rode antes: preparar_arquivos_antigos.")
        local = connection.vendor == "sqlite"
        if not local and not banco_nao_local:
            raise CommandError("Este não é o banco SQLite local. Use --banco-nao-local só depois de aprovado.")
        if gravar and local and usa_nuvem():
            raise CommandError("Banco local com FOTOS_STORAGE=s3: os documentos iriam para a nuvem. Tire FOTOS_STORAGE.")
        if gravar and not local and not usa_nuvem():
            raise CommandError("Banco online sem FOTOS_STORAGE=s3: os arquivos ficariam presos neste computador.")

        linhas = {int(a["linha"]): a for a in _ler(planilha) if _importar(a)}
        stats, problemas, alunos, planejados = Counter(), [], {}, set()
        # linha maior primeiro: se a mesma pessoa tem duas pastas, vale a mais recente
        for item in sorted(_ler(manifesto), key=lambda i: -int(i["linha"])):
            numero, campo = int(item["linha"]), item["campo"]
            if numero not in linhas:
                continue
            if numero not in alunos:
                alunos[numero] = achar_aluno(linhas[numero])
            aluno = alunos[numero]
            if aluno is None:
                stats["aluno não encontrado no banco"] += 1
                problemas.append(f"linha {numero}: aluno não encontrado ({campo})")
                continue
            if campo != "certificado" and campo not in dict(Aluno.DOCUMENTOS):
                problemas.append(f"linha {numero}: campo desconhecido")
                continue
            ocupado = (CertificadoAluno.objects.filter(aluno=aluno).exists() if campo == "certificado"
                       else Aluno.objects.filter(pk=aluno.pk).exclude(**{campo: ""}).exists())
            if ocupado or (aluno.pk, campo) in planejados:
                stats["já tinha arquivo (mantido)"] += 1
                continue
            planejados.add((aluno.pk, campo))
            if gravar:
                try:
                    self._anexar(aluno, campo, os.path.join(arquivos, item["arquivo"]))
                except Exception as erro:       # segue com os outros; rodar de novo tenta só os que faltam
                    stats["falharam"] += 1
                    problemas.append(f"linha {numero}: {campo} falhou ({type(erro).__name__})")
                    continue
            stats[f"{'anexados' if gravar else 'a anexar'}: {campo}"] += 1

        self.stdout.write("MODO: GRAVOU" if gravar else "MODO: SIMULAÇÃO (nada foi gravado nem enviado)")
        self.stdout.write("Armazenamento: " + ("NUVEM (R2)" if usa_nuvem() else "local"))
        for chave, valor in sorted(stats.items()):
            self.stdout.write(f"{chave}: {valor}")
        for p in problemas[:100]:
            self.stdout.write("  - " + p)

    @staticmethod
    def _anexar(aluno, campo, caminho):
        with open(caminho, "rb") as f:
            conteudo = f.read()
        nome = os.path.basename(caminho)
        if campo == "certificado":
            certificados.anexar(aluno, certificados.processar(SimpleUploadedFile(nome, conteudo)), None)
            return
        arquivo = getattr(aluno, campo)
        arquivo.save(nome, ContentFile(conteudo), save=False)        # o caminho gravado é aleatório (CaminhoUpload)
        aluno.save(update_fields=[campo])
