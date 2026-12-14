"""Armazenamento dos arquivos: escolha local/nuvem, configuração do R2 e documentos funcionando sem disco local."""
import os
import shutil
import tempfile
from io import StringIO
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import FileSystemStorage, InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from cadastros.forms import AlunoForm
from cadastros.models import Aluno, CertificadoAluno
from cadastros.tests.fabrica import criar_aluno, curso_de_teste
from financeiro.models import Despesa
from regravacoes.models import AnexoRegravacao
from vip_preparacao import armazenamento
from vip_preparacao.models import FotoVip

# chaves FICTÍCIAS: nada é enviado para fora (nenhum teste acessa a rede)
R2 = {"FOTOS_STORAGE": "s3", "FOTOS_S3_BUCKET": "balde-teste", "FOTOS_S3_ACCESS_KEY": "chave-ficticia",
      "FOTOS_S3_SECRET_KEY": "segredo-ficticio", "FOTOS_S3_ENDPOINT": "https://conta-ficticia.r2.cloudflarestorage.com/",
      "FOTOS_S3_REGION": ""}


class EscolhaDoArmazenamentoTest(SimpleTestCase):
    @mock.patch.dict(os.environ, {"FOTOS_STORAGE": "local"})
    def test_local_por_padrao(self):
        self.assertIsInstance(armazenamento.armazenamento_fotos(), FileSystemStorage)
        self.assertIsInstance(armazenamento.armazenamento_documentos(), FileSystemStorage)

    @mock.patch.dict(os.environ, R2)
    def test_r2_privado_para_fotos_e_documentos(self):
        for criar in (armazenamento.armazenamento_fotos, armazenamento.armazenamento_documentos):
            s3 = criar()
            self.assertEqual(type(s3).__name__, "S3Storage")
            self.assertEqual((s3.bucket_name, s3.region_name, s3.default_acl, s3.querystring_auth, s3.file_overwrite),
                             ("balde-teste", "auto", None, True, False))
            self.assertEqual(s3.endpoint_url, "https://conta-ficticia.r2.cloudflarestorage.com")

    @mock.patch.dict(os.environ, {**R2, "FOTOS_S3_SECRET_KEY": ""})
    def test_variavel_faltando_diz_o_nome_e_nao_vaza_valores(self):
        with self.assertRaises(ImproperlyConfigured) as erro:
            armazenamento.armazenamento_fotos()
        mensagem = str(erro.exception)
        self.assertIn("FOTOS_S3_SECRET_KEY", mensagem)
        self.assertNotIn("chave-ficticia", mensagem)

    def test_todos_os_campos_de_arquivo_usam_o_armazenamento_configuravel(self):
        """Nenhum campo pode ficar no disco por engano: na nuvem ele se perderia."""
        from django.apps import apps
        from django.db.models import FileField

        permitidos = {"armazenamento_fotos", "armazenamento_documentos", "armazenamento_privado"}
        for modelo in apps.get_models():
            for campo in modelo._meta.get_fields():
                if isinstance(campo, FileField):
                    funcao = getattr(campo, "_storage_callable", None)
                    self.assertIsNotNone(funcao, f"{modelo.__name__}.{campo.name} sem armazenamento configurável")
                    self.assertIn(funcao.__name__, permitidos, f"{modelo.__name__}.{campo.name}")

    @mock.patch.dict(os.environ, R2)
    def test_comprovante_de_despesa_tambem_vai_para_a_nuvem(self):
        from financeiro.models import armazenamento_privado
        self.assertEqual(type(armazenamento_privado()).__name__, "S3Storage")


class DocumentosForaDoDiscoTest(TestCase):
    """Simula um armazenamento remoto (sem caminho no disco) e um arquivo que sumiu."""

    def setUp(self):
        self.memoria = InMemoryStorage()
        for campo, _ in Aluno.DOCUMENTOS:
            field = Aluno._meta.get_field(campo)
            original = field.storage
            field.storage = self.memoria
            self.addCleanup(setattr, field, "storage", original)

    def test_editar_aluno_sem_reenviar_nao_consulta_o_arquivo_gravado(self):
        aluno = criar_aluno(cpf="529.982.247-25", data_nascimento="2000-01-01", sexo="F", endereco="Rua A", cep="29000-000")
        aluno.foto.save("f.png", SimpleUploadedFile("f.png", b"\x89PNG\r\n\x1a\n0000"), save=True)
        self.memoria.delete(aluno.foto.name)                        # o arquivo se perdeu (disco temporário)
        aluno = Aluno.objects.get(pk=aluno.pk)
        form = AlunoForm(data={
            "nome": "Novo Nome", "cpf": aluno.cpf, "data_nascimento": "2000-01-01", "sexo": "F", "celular": "1",
            "endereco": "Rua A", "cep": "29000-000", "turma": aluno.turma_id, "data_cadastro": "2026-01-01",
            "curso": curso_de_teste().pk}, instance=aluno)
        self.assertTrue(form.is_valid(), form.errors)

    def test_envio_novo_continua_validando_tipo_e_tamanho(self):
        from django.core.exceptions import ValidationError

        from cadastros.validators import validar_documento
        with self.assertRaises(ValidationError):
            validar_documento(SimpleUploadedFile("g.pdf", b"0" * (5 * 1024 * 1024 + 1)))
        with self.assertRaises(ValidationError):
            validar_documento(SimpleUploadedFile("g.exe", b"0"))


class ComandoTestarArmazenamentoTest(SimpleTestCase):
    @mock.patch.dict(os.environ, {"FOTOS_STORAGE": "local"})
    def test_grava_le_apaga_e_nao_deixa_lixo(self):
        pasta = tempfile.mkdtemp(prefix="arm_")
        self.addCleanup(shutil.rmtree, pasta, ignore_errors=True)
        with override_settings(ARQUIVOS_PRIVADOS_ROOT=pasta):
            saida = StringIO()
            call_command("testar_armazenamento", stdout=saida)
        self.assertIn("OK: gravou, leu e apagou", saida.getvalue())
        self.assertEqual([f for _, _, fs in os.walk(pasta) for f in fs], [])

    @mock.patch.dict(os.environ, {**R2, "FOTOS_S3_BUCKET": ""})
    def test_configuracao_incompleta_explica_sem_mostrar_chaves(self):
        with self.assertRaises(CommandError) as erro:
            call_command("testar_armazenamento", stdout=StringIO())
        self.assertIn("FOTOS_S3_BUCKET", str(erro.exception))
        self.assertNotIn("segredo-ficticio", str(erro.exception))
