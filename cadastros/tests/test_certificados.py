"""Certificado do aluno: tipos aceitos, conteúdo verificado, tamanho, acesso protegido, histórico e nome do download."""
import shutil
import tempfile
from io import BytesIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from reportlab.pdfgen import canvas

from cadastros import certificados
from cadastros.models import CertificadoAluno, HistoricoCertificado
from cadastros.tests.fabrica import criar_aluno, criar_turma, liberar_certificado
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO


def pdf_valido(texto="certificado"):
    saida = BytesIO()
    c = canvas.Canvas(saida)
    c.drawString(72, 700, texto)
    c.save()
    return saida.getvalue()


def imagem(formato="PNG"):
    saida = BytesIO()
    Image.new("RGB", (60, 40), "white").save(saida, formato)
    return saida.getvalue()


class BaseCertificadoTest(TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp(prefix="cert_")
        self.addCleanup(shutil.rmtree, self.pasta, ignore_errors=True)
        armazenamento = CertificadoAluno._meta.get_field("arquivo").storage
        for atributo in ("base_location", "location"):
            armazenamento.__dict__[atributo] = self.pasta
        self.addCleanup(lambda: [armazenamento.__dict__.pop(k, None) for k in ("base_location", "location")])
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.func = usuarios.create_user("func")
        self.func.groups.add(Group.objects.get(name=FUNCIONARIO))
        self.aluno = criar_aluno("Maria da Silva", turma=criar_turma("Turma 05/2026"))
        self.client.force_login(self.admin)

    def enviar(self, conteudo, nome="certificado.pdf", tipo="application/pdf", aluno=None):
        return self.client.post(reverse("aluno_certificado_anexar", args=[(aluno or self.aluno).pk]),
                                {"arquivo": SimpleUploadedFile(nome, conteudo, content_type=tipo)}, follow=True)


class AnexarCertificadoTest(BaseCertificadoTest):
    def test_aceita_pdf(self):
        resposta = self.enviar(pdf_valido())
        self.assertContains(resposta, "Certificado anexado")
        c = CertificadoAluno.objects.get()
        self.assertEqual((c.content_type, c.enviado_por, c.nome_original), ("application/pdf", self.admin, "certificado.pdf"))

    def test_aceita_jpeg_e_png(self):
        self.enviar(imagem("JPEG"), "c.jpg", "image/jpeg")
        self.assertEqual(CertificadoAluno.objects.get().content_type, "image/jpeg")
        outro = criar_aluno("Outro Aluno", turma=self.aluno.turma)
        self.enviar(imagem("PNG"), "c.png", "image/png", aluno=outro)
        self.assertEqual(CertificadoAluno.objects.count(), 2)

    def test_rejeita_outros_tipos_mesmo_com_extensao_enganosa(self):
        for conteudo, nome in ((b"MZ\x90\x00 programa", "virus.pdf"), (b"texto qualquer", "cert.pdf"),
                               (b"GIF89a" + b"0" * 20, "c.png"), (b"PK\x03\x04 docx", "c.pdf")):
            resposta = self.enviar(conteudo, nome)
            self.assertContains(resposta, "Envie o certificado em PDF, JPEG ou PNG")
        self.assertEqual(CertificadoAluno.objects.count(), 0)

    def test_rejeita_webp(self):
        self.enviar(imagem("WEBP"), "c.webp", "image/webp")
        self.assertEqual(CertificadoAluno.objects.count(), 0)

    def test_rejeita_pdf_com_script(self):
        perigoso = pdf_valido().replace(b"%%EOF", b"/JavaScript (app.alert(1))\n%%EOF")
        self.assertContains(self.enviar(perigoso), "Envie o certificado")
        self.assertEqual(CertificadoAluno.objects.count(), 0)

    def test_rejeita_arquivo_acima_do_limite_configuravel(self):
        with mock.patch.dict("os.environ", {"CERTIFICADO_MAX_MB": "0.0001"}):
            self.assertContains(self.enviar(pdf_valido()), "Arquivo muito grande")
        self.assertEqual(CertificadoAluno.objects.count(), 0)
        with mock.patch.dict("os.environ", {"CERTIFICADO_MAX_MB": "10"}):
            self.enviar(pdf_valido())
        self.assertEqual(CertificadoAluno.objects.count(), 1)

    def test_arquivo_obrigatorio(self):
        resposta = self.client.post(reverse("aluno_certificado_anexar", args=[self.aluno.pk]), {})
        self.assertContains(resposta, "Escolha o arquivo do certificado")

    def test_nome_guardado_nao_e_adivinhavel(self):
        self.enviar(pdf_valido(), "Maria da Silva.pdf")
        nome = CertificadoAluno.objects.get().arquivo.name
        self.assertNotIn("maria", nome.lower())
        self.assertNotIn("Silva", nome)
        self.assertRegex(nome, r"certificados/\d{4}/\d{2}/[0-9a-f]{32}\.pdf$")

    def test_trocar_substitui_o_arquivo_e_apaga_o_antigo(self):
        self.enviar(pdf_valido("um"))
        antigo = CertificadoAluno.objects.get().arquivo.name
        resposta = self.enviar(pdf_valido("dois"))
        self.assertContains(resposta, "Certificado trocado")
        self.assertEqual(CertificadoAluno.objects.count(), 1)
        self.assertNotEqual(CertificadoAluno.objects.get().arquivo.name, antigo)
        self.assertFalse(FileSystemStorage(location=self.pasta).exists(antigo))

    def test_remover_apaga_o_arquivo_e_volta_a_mostrar_que_falta(self):
        self.enviar(pdf_valido())
        nome = CertificadoAluno.objects.get().arquivo.name
        resposta = self.client.post(reverse("aluno_certificado_remover", args=[self.aluno.pk]), follow=True)
        self.assertContains(resposta, "Certificado removido")
        self.assertContains(resposta, "Certificado ainda não anexado")
        self.assertFalse(FileSystemStorage(location=self.pasta).exists(nome))

    def test_excluir_o_aluno_apaga_o_certificado(self):
        self.enviar(pdf_valido())
        nome = CertificadoAluno.objects.get().arquivo.name
        self.aluno.delete()
        self.assertEqual(CertificadoAluno.objects.count(), 0)
        self.assertFalse(FileSystemStorage(location=self.pasta).exists(nome))

    def test_historico_registra_anexou_trocou_removeu_e_baixou(self):
        self.enviar(pdf_valido("um"))
        self.enviar(pdf_valido("dois"))
        liberar_certificado(self.aluno)
        self.client.get(reverse("aluno_certificado_baixar", args=[self.aluno.pk]))
        self.client.post(reverse("aluno_certificado_remover", args=[self.aluno.pk]))
        acoes = list(HistoricoCertificado.objects.order_by("id").values_list("acao", "usuario__username"))
        self.assertEqual(acoes, [("anexado", "adm"), ("trocado", "adm"), ("baixado", "adm"), ("removido", "adm")])
        self.assertTrue(all(h.data_hora for h in HistoricoCertificado.objects.all()))

    def test_remover_so_aceita_post(self):
        self.assertEqual(self.client.get(reverse("aluno_certificado_remover", args=[self.aluno.pk])).status_code, 405)


class BaixarCertificadoTest(BaseCertificadoTest):
    def test_download_com_nome_legivel(self):
        self.enviar(pdf_valido())
        liberar_certificado(self.aluno)
        resposta = self.client.get(reverse("aluno_certificado_baixar", args=[self.aluno.pk]))
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta["Content-Disposition"].startswith("attachment;"))
        self.assertIn("Certificado - Maria da Silva - Turma 05", resposta["Content-Disposition"])
        self.assertIn(".pdf", resposta["Content-Disposition"])
        self.assertTrue(b"".join(resposta.streaming_content).startswith(b"%PDF-"))
        self.assertEqual(resposta["Cache-Control"], "private, no-store")

    def test_nome_do_arquivo_baixado_sem_caracteres_invalidos(self):
        aluno = criar_aluno('Zé "da/Barra"', turma=criar_turma("Turma 01/2026"))
        self.enviar(imagem("PNG"), "c.png", "image/png", aluno=aluno)
        nome = certificados.nome_do_download(CertificadoAluno.objects.get())
        self.assertEqual(nome, "Certificado - Zé da Barra - Turma 01 2026.jpg")

    def test_sem_arquivo_da_404_e_sem_login_vai_para_o_login(self):
        url = reverse("aluno_certificado_baixar", args=[self.aluno.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.enviar(pdf_valido())
        self.client.logout()
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_arquivo_sumido_do_disco_da_404_sem_quebrar(self):
        self.enviar(pdf_valido())
        liberar_certificado(self.aluno)
        CertificadoAluno.objects.get().arquivo.storage.delete(CertificadoAluno.objects.get().arquivo.name)
        self.assertEqual(self.client.get(reverse("aluno_certificado_baixar", args=[self.aluno.pk])).status_code, 404)

    def test_exige_permissao_de_baixar_alem_do_login(self):
        self.enviar(pdf_valido())
        from django.contrib.auth.models import Permission
        sem = get_user_model().objects.create_user("sem")
        sem.user_permissions.add(Permission.objects.get(codename="view_aluno"))
        self.client.force_login(sem)
        url = reverse("aluno_certificado_baixar", args=[self.aluno.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(reverse("aluno_certificado_remover", args=[self.aluno.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("aluno_certificado_anexar", args=[self.aluno.pk])).status_code, 403)
        self.assertEqual(HistoricoCertificado.objects.filter(acao="baixado").count(), 0)

    def test_tela_mostra_botao_ou_texto_de_ausencia(self):
        pagina = self.client.get(self.aluno.get_absolute_url())
        self.assertContains(pagina, "Certificado ainda não anexado")
        self.assertNotContains(pagina, "Baixar certificado")
        self.assertContains(self.client.get(reverse("aluno_lista")), "Certificado ainda não anexado")
        self.enviar(pdf_valido())
        self.assertContains(self.client.get(self.aluno.get_absolute_url()), "Baixar certificado")
        self.assertContains(self.client.get(reverse("aluno_lista")), "Baixar certificado")
