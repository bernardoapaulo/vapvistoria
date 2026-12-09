"""Documentos dos alunos antigos: classificação, compressão e anexação. Só dados e imagens FICTÍCIOS."""
import csv
import os
import shutil
import tempfile
from io import BytesIO, StringIO
from unittest import mock

from django.core.files.storage import InMemoryStorage
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from PIL import Image
from pypdf import PdfReader

from cadastros.importacao import arquivos as A
from cadastros.models import Aluno, CertificadoAluno
from cadastros.tests.fabrica import criar_aluno
from contas.management.commands.extrair_alunos_antigos import COLUNAS_ALUNO
from regravacoes import anexos


def imagem(lado=2600, formato="JPEG"):
    saida = BytesIO()
    Image.effect_noise((lado, lado), 40).convert("RGB").save(saida, formato, quality=95)
    return saida.getvalue()


def pdf(lado=1800):
    saida = BytesIO()
    Image.open(BytesIO(imagem(lado))).save(saida, "PDF", quality=95)
    return saida.getvalue()


class ClassificacaoTest(SimpleTestCase):
    def test_cada_arquivo_no_seu_campo(self):
        casos = {
            "CNH EXEMPLO.pdf": "documento_identificacao", "RG_frente.jpg": "documento_identificacao",
            "Certidão negativa.pdf": "certidao_negativa", "ANTECEDENTE criminal.pdf": "antecedentes_criminais",
            "CERTIFICADO Fulano.pptx": "certificado", "Certificado ensino médio.pdf": "conclusao_ensino_medio",
            "Histórico escolar.pdf": "conclusao_ensino_medio", "FOTO 3x4.jpeg": "foto",
        }
        for nome, campo in casos.items():
            self.assertEqual(A.campo_do_arquivo(nome), campo, nome)

    def test_o_que_nao_se_sabe_fica_de_fora(self):
        for nome in ("WhatsApp Image 2026.jpeg", "NOTA FISCAL.pdf", "comprovante de residencia.pdf", "Jorge Margarida.pdf",
                     "certidão de nascimento.pdf", "lista.docx", "CNH.html", "CNH modelo.pptx", "foto.pdf"):
            self.assertEqual(A.campo_do_arquivo(nome), "", nome)


class VerificacaoDePdfTest(SimpleTestCase):
    def test_fonte_comecando_com_aa_nao_e_script(self):
        for trecho in (b"/BaseFont /AAAAAA+Arial", b"/AAAAAB+Calibri>>", b"/JSmith ", b"/Launcher "):
            self.assertIsNone(anexos.PERIGOSOS.search(trecho), trecho)

    def test_scripts_e_anexos_continuam_recusados(self):
        for trecho in (b"/AA <<", b"/AA<<", b"/JS(", b"/JavaScript\n", b"/OpenAction[", b"/Launch/", b"/EmbeddedFile ",
                       b"/EmbeddedFiles<<", b"/JS"):
            self.assertIsNotNone(anexos.PERIGOSOS.search(trecho), trecho)


class CompressaoTest(SimpleTestCase):
    def test_imagem_grande_encolhe_e_cabe(self):
        original = imagem()
        ext, saida = A.montar("documento_identificacao", [(".jpg", original)])
        self.assertEqual(ext, "jpg")
        self.assertLess(len(saida), len(original))
        self.assertLessEqual(max(Image.open(BytesIO(saida)).size), 2000)

    def test_varios_arquivos_viram_um_pdf(self):
        ext, saida = A.montar("documento_identificacao", [(".pdf", pdf(900)), (".png", imagem(900, "PNG"))])
        self.assertEqual(ext, "pdf")
        self.assertEqual(len(PdfReader(BytesIO(saida)).pages), 2)
        self.assertTrue(A.pdf_aceito(saida))

    def test_pdf_pequeno_ou_que_nao_diminui_fica_igual(self):
        pequeno = pdf(100)
        self.assertEqual(A.montar("certidao_negativa", [(".pdf", pequeno)]), ("pdf", pequeno))

    def test_pdf_grande_nunca_aumenta(self):
        original = pdf()
        _, saida = A.montar("antecedentes_criminais", [(".pdf", original)])
        self.assertLessEqual(len(saida), len(original))

    def test_arquivo_quebrado_da_erro(self):
        with self.assertRaises(Exception):
            A.montar("certidao_negativa", [(".pdf", b"%PDF-1.4 quebrado")])


class AnexarTest(TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp(prefix="anexar_")
        self.addCleanup(shutil.rmtree, self.pasta, ignore_errors=True)
        campos = [Aluno._meta.get_field(c) for c, _ in Aluno.DOCUMENTOS] + [CertificadoAluno._meta.get_field("arquivo")]
        for field in campos:                                   # nada vai para o disco
            self.addCleanup(setattr, field, "storage", field.storage)
            field.storage = InMemoryStorage()
        self.aluno = criar_aluno("Aluna Exemplo", cpf="529.982.247-25")
        self.gravar("revisao_alunos.csv", COLUNAS_ALUNO, [
            {"importar": "sim", "linha": 1, "nome": "Aluna Exemplo", "cpf": "529.982.247-25"},
            {"importar": "sim", "linha": 2, "nome": "Ninguem Aqui", "cpf": "", "turma_sugerida": "Outra"}])
        for nome, conteudo in (("cnh.jpg", imagem(200)), ("certificado.pdf", pdf(100)), ("outro.jpg", imagem(200))):
            with open(os.path.join(self.pasta, nome), "wb") as f:
                f.write(conteudo)
        self.gravar("manifesto.csv", ["linha", "campo", "arquivo"], [
            {"linha": 1, "campo": "documento_identificacao", "arquivo": "cnh.jpg"},
            {"linha": 1, "campo": "certificado", "arquivo": "certificado.pdf"},
            {"linha": 2, "campo": "foto", "arquivo": "outro.jpg"}])

    def gravar(self, nome, colunas, linhas):
        with open(os.path.join(self.pasta, nome), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, colunas, delimiter=";", restval="")
            w.writeheader()
            w.writerows(linhas)

    def rodar(self, *args):
        saida = StringIO()
        call_command("anexar_arquivos_antigos", f"--pasta={self.pasta}", f"--arquivos={self.pasta}", *args, stdout=saida)
        return saida.getvalue()

    @mock.patch.dict(os.environ, {"FOTOS_STORAGE": "local"})
    def test_simulacao_nao_grava(self):
        saida = self.rodar()
        self.assertIn("a anexar: certificado: 1", saida)
        self.assertFalse(CertificadoAluno.objects.exists())
        self.assertFalse(Aluno.objects.get(pk=self.aluno.pk).documento_identificacao)

    @mock.patch.dict(os.environ, {"FOTOS_STORAGE": "local"})
    def test_grava_e_rodar_de_novo_nao_substitui(self):
        saida = self.rodar("--gravar")
        self.assertIn("aluno não encontrado no banco: 1", saida)
        self.assertNotIn("Aluna", saida)                        # nada de nomes na tela
        aluno = Aluno.objects.get(pk=self.aluno.pk)
        nome = aluno.documento_identificacao.name
        self.assertTrue(nome.startswith("alunos/identificacao/"))
        self.assertEqual(aluno.certificado.content_type, "application/pdf")
        self.assertIn("já tinha arquivo (mantido): 2", self.rodar("--gravar"))
        self.assertEqual(Aluno.objects.get(pk=aluno.pk).documento_identificacao.name, nome)

    @mock.patch.dict(os.environ, {"FOTOS_STORAGE": "s3"})
    def test_banco_local_nao_envia_para_a_nuvem(self):
        with self.assertRaises(CommandError):
            self.rodar("--gravar")
