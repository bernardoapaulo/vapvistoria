"""Assinatura nos PDFs: recorte das bordas, tamanho pelo traço visível, ajuste do Administrador e acesso protegido."""
from io import BytesIO

import fitz
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image, ImageDraw
from reportlab.lib.units import mm

from cadastros import assinatura as A
from cadastros import certificado_pdf
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO
from regravacoes.forms import EmpresaForm
from regravacoes.models import ConfiguracaoEmpresa


def png(imagem):
    saida = BytesIO()
    imagem.save(saida, "PNG")
    return saida.getvalue()


def traco(fundo, tamanho=(1000, 400), caixa=(300, 150, 700, 250), modo="RGBA"):
    """Rabisco fictício azul dentro de `caixa`, sobre o fundo dado."""
    imagem = Image.new(modo, tamanho, fundo)
    ImageDraw.Draw(imagem).rectangle(caixa, fill=(20, 40, 120, 255) if modo == "RGBA" else (20, 40, 120))
    return imagem


class RecorteTest(TestCase):
    def test_recorta_margem_transparente_sem_alterar_o_traco(self):
        recortada = Image.open(BytesIO(A.recortar(png(traco((0, 0, 0, 0))))))
        self.assertLessEqual(recortada.width, 400 + 2 * 8)
        self.assertLessEqual(recortada.height, 100 + 2 * 8)
        self.assertEqual(recortada.getpixel((recortada.width // 2, recortada.height // 2)), (20, 40, 120, 255))

    def test_recorta_margem_branca(self):
        recortada = Image.open(BytesIO(A.recortar(png(traco((255, 255, 255), modo="RGB")))))
        self.assertLessEqual(recortada.width, 416)
        self.assertLessEqual(recortada.height, 116)

    def test_imagem_sem_margem_continua_do_mesmo_tamanho(self):
        original = png(traco((0, 0, 0, 0), tamanho=(400, 100), caixa=(0, 0, 399, 99)))
        recortada = Image.open(BytesIO(A.recortar(original)))
        self.assertEqual(recortada.size, (400, 100))

    def test_imagem_vazia_ou_invalida_volta_como_veio(self):
        vazia = png(Image.new("RGBA", (50, 50), (0, 0, 0, 0)))
        self.assertEqual(A.recortar(vazia), vazia)
        self.assertEqual(A.recortar(b"nao e imagem"), b"nao e imagem")

    def test_aviso_de_baixa_resolucao(self):
        self.assertIn("serrilhada", A.aviso_de_resolucao(png(Image.new("RGBA", (200, 80), "black"))))
        self.assertEqual(A.aviso_de_resolucao(png(Image.new("RGBA", (900, 300), "black"))), "")


class TamanhoTest(TestCase):
    def test_tamanho_cresce_com_o_percentual_e_respeita_a_altura_livre(self):
        a, _ = A.dimensionar(800, 200, A.FRENTE, 100, 30 * mm)
        b, _ = A.dimensionar(800, 200, A.FRENTE, 200, 30 * mm)
        self.assertAlmostEqual(a / mm, 84 * 0.65, places=1)
        self.assertAlmostEqual(b / a, 2.0, places=2)
        _, alto = A.dimensionar(800, 200, A.FRENTE, 250, 15 * mm)
        self.assertLessEqual(alto, 15 * mm + 0.01)

    def test_cada_documento_tem_seu_tamanho_base(self):
        frente, _ = A.dimensionar(800, 200, A.FRENTE, 100, 30 * mm)
        verso, _ = A.dimensionar(800, 200, A.VERSO, 100, 30 * mm)
        self.assertGreater(frente, verso)

    def test_validacao_do_intervalo(self):
        for ruim in (0, 49, 251, None):
            with self.assertRaises(Exception):
                A.validar_tamanho(ruim)
        for bom in (50, 100, 250):
            A.validar_tamanho(bom)


def texto_do_pdf(pdf):
    return " ".join(p.get_text() for p in fitz.open(stream=pdf, filetype="pdf"))


class PdfTest(TestCase):
    def dados(self, **extra):
        base = dict(centro="Centro Exemplo", cnpj="0", nome="Ana Lima", cpf="000.000.000-00", rg="", curso="Curso Exemplo",
                    carga=40, periodo="01/01/2026 a 05/01/2026", cidade="Cidade", data="5 de janeiro de 2026",
                    instrutor="Instrutor Exemplo", cargo="Instrutor", qualificacao="", numero="1", logo=None,
                    conteudo="Tópico 1\nTópico 2")
        base.update(extra)
        return base

    def imagens(self, pdf):
        doc = fitz.open(stream=pdf, filetype="pdf")
        return [[img for img in p.get_image_info()] for p in doc]

    def largura_da_assinatura(self, escala):
        pdf = certificado_pdf.gerar(self.dados(assinatura=A.recortar(png(traco((0, 0, 0, 0)))), escala_assinatura=escala))
        return self.imagens(pdf)[0][-1]["bbox"]            # a marca d'água vem antes; a assinatura é a última imagem

    def test_assinatura_maior_com_percentual_maior(self):
        pequeno, grande = self.largura_da_assinatura(50), self.largura_da_assinatura(150)
        self.assertGreater(grande[2] - grande[0], (pequeno[2] - pequeno[0]) * 2.5)

    def test_frente_e_verso_levam_a_assinatura_e_o_texto_continua(self):
        com = certificado_pdf.gerar(self.dados(assinatura=A.recortar(png(traco((0, 0, 0, 0)))), escala_assinatura=100))
        sem = certificado_pdf.gerar(self.dados(assinatura=None, escala_assinatura=100))
        for pagina in (0, 1):
            self.assertEqual(len(self.imagens(com)[pagina]), len(self.imagens(sem)[pagina]) + 1)
        self.assertIn("Instrutor Exemplo", texto_do_pdf(com))
        self.assertEqual(texto_do_pdf(com).split(), texto_do_pdf(sem).split())      # nenhum texto mudou

    def test_sem_assinatura_sai_a_linha_em_branco(self):
        pdf = certificado_pdf.gerar(self.dados(assinatura=None, escala_assinatura=100))
        self.assertEqual([len(p) for p in self.imagens(pdf)], [1, 0])           # só a marca d'água na frente
        self.assertIn("Instrutor Exemplo", texto_do_pdf(pdf))

    def test_assinatura_no_limite_maximo_nao_passa_da_pagina(self):
        x0, y0, x1, y1 = self.largura_da_assinatura(250)
        self.assertGreaterEqual(x0, 0)
        self.assertLessEqual(x1, 842)
        self.assertGreater(y0, 0)

    def test_pdf_de_exemplo_usa_assinatura_ficticia_quando_nao_ha_cadastrada(self):
        pdf = certificado_pdf.gerar_exemplo(None, 100)
        self.assertEqual([len(p) for p in self.imagens(pdf)], [2, 1])
        self.assertIn("Exemplo", texto_do_pdf(pdf))


class EmpresaAssinaturaTest(TestCase):
    def setUp(self):
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.func = usuarios.create_user("func")
        self.func.groups.add(Group.objects.get(name=FUNCIONARIO))
        self.cfg = ConfiguracaoEmpresa.obter()
        self.client.force_login(self.admin)

    def dados_form(self, **extra):
        form = EmpresaForm(instance=self.cfg)
        base = {n: (c.initial if c.initial is not None else "") for n, c in form.fields.items()
                if n in form.initial or c.initial is not None}
        base = {k: ("" if v is None else v) for k, v in form.initial.items() if not k.startswith("servico_")}
        base = {k: v for k, v in base.items() if v is not False}
        base.update(extra)
        return base

    def test_padrao_e_100(self):
        for campo in ("certificado", "oficio", "lista", "regravacoes"):
            self.assertEqual(getattr(self.cfg, f"tamanho_assinatura_{campo}"), 100)

    def test_tela_mostra_os_quatro_ajustes_e_o_botao_visualizar(self):
        pagina = self.client.get(reverse("empresa"))
        for campo in ("certificado", "oficio", "lista", "regravacoes"):
            self.assertContains(pagina, f'name="tamanho_assinatura_{campo}"')
        self.assertContains(pagina, "Visualizar")

    def test_valor_fora_do_intervalo_e_rejeitado_no_servidor(self):
        for ruim in ("49", "251", "0", "abc", "-5"):
            form = EmpresaForm(self.dados_form(tamanho_assinatura_certificado=ruim), instance=self.cfg)
            self.assertFalse(form.is_valid(), ruim)
            self.assertIn("tamanho_assinatura_certificado", form.errors)
        for bom in ("50", "100", "250"):
            form = EmpresaForm(self.dados_form(tamanho_assinatura_certificado=bom), instance=self.cfg)
            form.is_valid()
            self.assertNotIn("tamanho_assinatura_certificado", form.errors, bom)

    def test_em_branco_mantem_o_valor_atual(self):
        self.cfg.tamanho_assinatura_certificado = 140
        self.cfg.save()
        form = EmpresaForm(self.dados_form(tamanho_assinatura_certificado=""), instance=self.cfg)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().tamanho_assinatura_certificado, 140)

    def test_envio_guarda_o_original_e_a_copia_recortada(self):
        original = png(traco((0, 0, 0, 0)))
        form = EmpresaForm(self.dados_form(), {"assinatura_nova": SimpleUploadedFile("a.png", original, content_type="image/png")},
                           instance=self.cfg)
        self.assertTrue(form.is_valid(), form.errors)
        cfg = form.save()
        cfg.refresh_from_db()
        original_guardado = Image.open(BytesIO(bytes(cfg.assinatura_instrutor)))
        recortada = Image.open(BytesIO(bytes(cfg.assinatura_recortada)))
        self.assertEqual(original_guardado.size, (1000, 400))
        self.assertLess(recortada.width, 500)
        self.assertEqual(bytes(cfg.assinatura_para_pdf()), bytes(cfg.assinatura_recortada))

    def test_assinatura_antiga_sem_copia_e_recortada_na_hora(self):
        self.cfg.assinatura_instrutor = png(traco((0, 0, 0, 0)))
        self.cfg.assinatura_recortada = None
        self.cfg.save()
        self.assertLess(Image.open(BytesIO(self.cfg.assinatura_para_pdf())).width, 500)

    def test_remover_apaga_original_e_copia(self):
        self.cfg.assinatura_instrutor = png(traco((0, 0, 0, 0)))
        self.cfg.assinatura_recortada = A.recortar(self.cfg.assinatura_instrutor)
        self.cfg.save()
        form = EmpresaForm(self.dados_form(remover_assinatura="on"), instance=self.cfg)
        self.assertTrue(form.is_valid(), form.errors)
        cfg = form.save()
        self.assertIsNone(cfg.assinatura_instrutor)
        self.assertIsNone(cfg.assinatura_recortada)
        self.assertIsNone(cfg.assinatura_para_pdf())

    def test_previa_gera_pdf_fictício_e_nao_salva_nada(self):
        resposta = self.client.post(reverse("empresa_assinatura_previa", args=["certificado"]),
                                    {"tamanho_assinatura_certificado": "180"})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["Content-Type"], "application/pdf")
        self.assertIn("no-store", resposta["Cache-Control"])
        self.assertTrue(resposta.content.startswith(b"%PDF"))
        self.cfg.refresh_from_db()
        self.assertEqual(self.cfg.tamanho_assinatura_certificado, 100)

    def test_previa_rejeita_valor_fora_do_intervalo(self):
        resposta = self.client.post(reverse("empresa_assinatura_previa", args=["certificado"]),
                                    {"tamanho_assinatura_certificado": "999"})
        self.assertEqual(resposta.status_code, 302)

    def test_previa_so_para_administrador_e_so_por_post(self):
        url = reverse("empresa_assinatura_previa", args=["certificado"])
        self.client.logout()
        self.assertEqual(self.client.post(url, {"tamanho_assinatura_certificado": "100"}).status_code, 302)   # login
        self.client.force_login(self.func)
        self.assertEqual(self.client.post(url, {"tamanho_assinatura_certificado": "100"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_assinatura_nao_tem_endereco_publico(self):
        self.cfg.assinatura_instrutor = png(traco((0, 0, 0, 0)))
        self.cfg.save()
        pagina = self.client.get(reverse("empresa"))
        self.assertNotContains(pagina, "assinatura_instrutor")
        self.assertNotContains(pagina, "data:image")
        self.client.logout()
        for caminho in ("/media/assinatura.png", "/assinatura/", "/empresa/assinatura/"):
            self.assertIn(self.client.get(caminho).status_code, (302, 404))
