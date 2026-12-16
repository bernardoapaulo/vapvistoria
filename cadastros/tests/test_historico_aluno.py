"""
Histórico de movimentações do aluno (linha do tempo, a mesma base do Vip/Preparação): cada evento, sem CPF/RG nem nome de
arquivo, só se acrescenta, só o Administrador vê e acompanha o aluno entre turmas. Só dados FICTÍCIOS.
"""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cadastros import certificado_pdf
from cadastros.dados_ficticios import _cpf
from cadastros.models import Aluno, HistoricoAluno, Origem, Turma
from cadastros.tests.fabrica import criar_aluno, criar_turma, curso_de_teste, liberar_certificado
from cadastros.tests.test_certificados import pdf_valido
from contas.historico_base import como_usuario
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO
from regravacoes.models import ConfiguracaoEmpresa

T = HistoricoAluno.Tipo
HOJE = timezone.localdate()


def textos(aluno, tipo=None):
    qs = aluno.historico.order_by("id") if tipo is None else aluno.historico.filter(tipo=tipo).order_by("id")
    return [h.valor_novo for h in qs]          # em ordem cronológica (a tela mostra do mais recente para o mais antigo)


class BaseHistoricoTest(TestCase):
    def setUp(self):
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.func = usuarios.create_user("func")
        self.func.groups.add(Group.objects.get(name=FUNCIONARIO))
        self.curso = curso_de_teste("Curso Historico Teste", 20, "CHT")
        self.curso.valor_padrao = Decimal("200.00")
        self.curso.save()
        self.outro = curso_de_teste("Outro Curso Teste", 10, "OCT")
        self.turma = criar_turma("Turma Historico A", data_inicio=HOJE - timedelta(days=3), data_termino=HOJE + timedelta(days=3))
        self.turma_b = criar_turma("Turma Historico B", data_inicio=HOJE, data_termino=HOJE + timedelta(days=9))
        self.client.force_login(self.admin)
        with como_usuario(self.admin):
            self.aluno = criar_aluno("Aluno Historico Teste", turma=self.turma, cpf=_cpf("700000011"), curso=self.curso,
                                     carga_horaria=20, identidade="1234567")


class EventosTest(BaseHistoricoTest):
    def test_cadastro_manual_e_importacao_viram_a_primeira_linha(self):
        self.assertEqual(textos(self.aluno), ["Cadastrado na turma Turma Historico A"])
        self.assertEqual(self.aluno.historico.get().usuario, self.admin)
        importado = criar_aluno("Importado Teste", turma=self.turma, origem=Origem.IMPORTADO, importado_em=HOJE, cobranca_ativa=False)
        linha = importado.historico.get()
        self.assertEqual(linha.tipo, T.IMPORTACAO)
        self.assertIn("Importado para a turma Turma Historico A", linha.valor_novo)
        self.assertIsNone(linha.usuario)                                      # sem usuário: "sistema"

    def test_edicao_de_campos_registra_antes_e_depois(self):
        with como_usuario(self.admin):
            a = Aluno.objects.get(pk=self.aluno.pk)
            a.nome, a.empresa, a.carga_horaria, a.curso = "Nome Novo Teste", "Empresa Fictícia", 30, self.outro
            a.valor_curso = Decimal("150.00")
            a.save()
        linhas = " | ".join(textos(self.aluno, T.EDICAO))
        for trecho in ("Nome: Aluno Historico Teste → Nome Novo Teste", "Empresa: — → Empresa Fictícia", "Carga horária: 20 → 30",
                       "Curso: Curso Historico Teste → Outro Curso Teste", "Valor do curso: R$ 200,00 → R$ 150,00"):
            self.assertIn(trecho, linhas)
        self.assertTrue(all(h.usuario == self.admin for h in self.aluno.historico.exclude(tipo=T.CADASTRO)))

    def test_cpf_e_rg_nunca_aparecem_so_dizem_que_mudaram(self):
        antigo_cpf, antigo_rg = self.aluno.cpf, self.aluno.identidade
        a = Aluno.objects.get(pk=self.aluno.pk)
        a.cpf, a.identidade = _cpf("700000022"), "7654321"
        a.celular, a.email = "(27) 98888-7777", "novo@exemplo.com"
        a.save()
        todo = " | ".join(f"{h.valor_anterior} {h.valor_novo}" for h in self.aluno.historico.all())
        for sensivel in (antigo_cpf, a.cpf, antigo_rg, "7654321", "98888", "novo@exemplo"):
            self.assertNotIn(sensivel, todo)
        self.assertIn("CPF alterado", todo)
        self.assertIn("RG alterado", todo)
        self.assertIn("Celular alterado", todo)

    def test_situacao_incluindo_interessado_e_troca_de_turma(self):
        a = Aluno.objects.get(pk=self.aluno.pk)
        a.situacao = Aluno.Situacao.INTERESSADO
        a.save()
        a.situacao, a.turma = Aluno.Situacao.APROVADO, self.turma_b
        a.save()
        self.assertEqual(textos(self.aluno, T.SITUACAO), ["Inscrito → Interessado", "Interessado → Aprovado"])
        self.assertEqual(textos(self.aluno, T.TURMA), ["Turma Historico A → Turma Historico B"])
        self.assertTrue(self.aluno.historico.filter(tipo=T.CADASTRO).exists())        # acompanha o aluno na nova turma

    def test_comprovante_pagamento_e_estorno(self):
        url = reverse("aluno_comprovante_anexar", args=[self.aluno.pk])
        dados = {"forma": "pix", "data": HOJE.isoformat(), "confirmo_valor": "on"}
        self.client.post(url, {**dados, "arquivo": SimpleUploadedFile("segredo-do-arquivo.pdf", pdf_valido(), content_type="application/pdf")})
        self.client.post(url, {**dados, "arquivo": SimpleUploadedFile("outro.pdf", pdf_valido("2"), content_type="application/pdf")})
        self.assertEqual(textos(self.aluno, T.COMPROVANTE), ["Comprovante anexado", "Comprovante substituído"])
        pagamento = textos(self.aluno, T.PAGAMENTO)
        self.assertEqual(len(pagamento), 1)
        self.assertIn("R$ 200,00", pagamento[0])
        self.assertIn("Pix", pagamento[0])
        self.assertNotIn("segredo-do-arquivo", " ".join(textos(self.aluno)))              # nome do arquivo nunca
        self.client.post(reverse("aluno_comprovante_remover", args=[self.aluno.pk]), {"estornar": "sim", "motivo": "erro de lançamento"})
        self.assertIn("Comprovante removido", textos(self.aluno, T.COMPROVANTE))
        self.assertTrue(any(t.startswith("Pagamento estornado: R$ 200,00") for t in textos(self.aluno, T.PAGAMENTO)))

    def test_certificado_emitido_e_listas_da_turma(self):
        cfg = ConfiguracaoEmpresa.obter()
        cfg.razao_social, cfg.nome_centro, cfg.cnpj = "Empresa de Teste Ltda", "Centro Teste", "11.222.333/0001-81"
        cfg.endereco, cfg.cidade = "Rua de Teste, 1, Centro, Cidade Teste - UF", "Cidade Teste, UF"
        cfg.instrutor_nome, cfg.instrutor_cargo = "Instrutor Teste", "Instrutor"
        cfg.save()
        liberar_certificado(self.aluno)
        resposta = self.client.post(reverse("aluno_certificado_gerar", args=[self.aluno.pk]), {"data": HOJE.isoformat(), "com_numero": "on"})
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(any(t.startswith("Certificado emitido (nº ") for t in textos(self.aluno, T.CERTIFICADO)))
        self.assertTrue(self.aluno.certificados_emitidos.get().emitido_por == self.admin)       # log de emissão: quem emitiu
        self.client.get(reverse("turma_lista_presenca", args=[self.turma.pk]))
        self.client.get(reverse("turma_oficio_aprovados", args=[self.turma.pk]))
        lista = textos(self.aluno, T.LISTA)
        self.assertIn("Entrou na lista de presença da turma Turma Historico A", lista)
        self.assertIn("Entrou na lista de aprovados da turma Turma Historico A", lista)


class RegrasDoHistoricoTest(BaseHistoricoTest):
    def test_so_se_acrescenta_ninguem_edita_nem_apaga(self):
        linha = self.aluno.historico.get()
        linha.valor_novo = "adulterado"
        with self.assertRaises(ProtectedError):
            linha.save()
        with self.assertRaises(ProtectedError):
            linha.delete()
        with self.assertRaises(ProtectedError):
            HistoricoAluno.objects.filter(aluno=self.aluno).update(valor_novo="x")
        with self.assertRaises(ProtectedError):
            HistoricoAluno.objects.filter(aluno=self.aluno).delete()
        self.assertEqual(self.aluno.historico.get().valor_novo, "Cadastrado na turma Turma Historico A")

    def test_nao_existe_tela_nem_rota_de_edicao_do_historico(self):
        self.assertEqual(self.client.post(f"/cursos/{self.aluno.pk}/historico/", {}).status_code, 404)

    def test_so_o_administrador_ve_o_historico(self):
        pagina = self.client.get(self.aluno.get_absolute_url())
        self.assertContains(pagina, "Histórico de movimentações")
        self.assertContains(pagina, "Cadastrado na turma Turma Historico A")
        self.assertTrue(self.admin.has_perm("cadastros.ver_historico_aluno"))
        self.assertFalse(self.func.has_perm("cadastros.ver_historico_aluno"))
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(self.aluno.get_absolute_url()).status_code, 403)       # sem acesso a Cursos

    def test_linha_do_tempo_mais_recente_primeiro_com_data_hora_e_paginacao(self):
        with como_usuario(self.admin):
            for i in range(25):
                HistoricoAluno.objects.create(aluno=self.aluno, tipo=T.EDICAO, valor_novo=f"Evento {i:02d}", usuario=self.admin)
        pagina = self.client.get(self.aluno.get_absolute_url()).content.decode()
        self.assertLess(pagina.index("Evento 24"), pagina.index("Evento 10"))
        self.assertNotIn("Evento 00", pagina)                                        # vai para a segunda página
        self.assertIn("Mais antigos", pagina)
        segunda = self.client.get(self.aluno.get_absolute_url(), {"historico": 2}).content.decode()
        self.assertIn("Evento 00", segunda)
        self.assertRegex(pagina, r"\d{2}/\d{2}/\d{4} \d{2}:\d{2} · adm")

    def test_o_vip_usa_o_mesmo_componente_e_a_mesma_base(self):
        from contas.historico_base import HistoricoBase
        from vip_preparacao.models import HistoricoVip
        self.assertTrue(issubclass(HistoricoVip, HistoricoBase) and issubclass(HistoricoAluno, HistoricoBase))
        modelo = open("templates/vip_preparacao/detalhe.html", encoding="utf-8").read()
        self.assertIn("partials/linha_do_tempo.html", modelo)
        self.assertIn("partials/linha_do_tempo.html", open("templates/cadastros/aluno_detalhe.html", encoding="utf-8").read())

    def test_o_historico_do_vip_tambem_so_se_acrescenta(self):
        from vip_preparacao.models import HistoricoVip
        self.assertTrue(hasattr(HistoricoVip.objects.all(), "update"))
        with self.assertRaises(ProtectedError):
            HistoricoVip.objects.all().update(valor_novo="x")

    def test_aluno_antigo_tem_uma_unica_linha_historico_iniciado_sem_eventos_inventados(self):
        # a migração faz exatamente isto para cada aluno que já existia
        import importlib
        from django.apps import apps
        migracao = importlib.import_module("cadastros.migrations.0011_cobranca_historico_aluno")
        HistoricoAluno.objects.all().delete() if False else None
        antigo = criar_aluno("Antigo Historico Teste", turma=self.turma)
        HistoricoAluno.objects.filter(aluno=antigo)._raw_delete(HistoricoAluno.objects.db)
        migracao.iniciar_historico(apps, None)
        linhas = HistoricoAluno.objects.filter(aluno=antigo)
        self.assertEqual([h.tipo for h in linhas], ["inicio"])
        self.assertEqual(linhas.get().valor_novo, "Histórico iniciado")
        self.assertContains(self.client.get(antigo.get_absolute_url()), "Histórico iniciado")


class CertificadoDoInstrutorTest(BaseHistoricoTest):
    """O rodapé do certificado tem só o instrutor, centralizado; o aluno não assina."""

    def dados(self, assinatura=None):
        return {"centro": "Centro Teste", "cnpj": "11.222.333/0001-81", "nome": "Aluna Teste", "cpf": "111.444.777-35", "rg": "",
                "curso": "Curso Teste", "carga": 10, "periodo": "1 e 2 de janeiro de 2026", "cidade": "Cidade Teste, UF",
                "data": "2 de janeiro de 2026", "instrutor": "Instrutor Teste", "cargo": "Instrutor", "qualificacao": "Esp. Teste",
                "assinatura": assinatura, "numero": "2026/0001", "conteudo": "", "logo": None}

    def test_rodape_centralizado_sem_bloco_do_aluno(self):
        from io import BytesIO
        from pypdf import PdfReader
        pdf = certificado_pdf.gerar(self.dados())
        texto = " ".join(PdfReader(BytesIO(pdf)).pages[0].extract_text().split())
        self.assertNotIn("Candidato", texto)
        self.assertIn("Instrutor Teste", texto)
        self.assertIn("Esp. Teste", texto)
        with mock.patch.object(certificado_pdf, "_linha_de_assinatura") as linha:
            certificado_pdf.gerar(self.dados())
        self.assertEqual(linha.call_count, 1)                                         # um só bloco de assinatura na frente
        self.assertEqual(linha.call_args.args[1], certificado_pdf.MEIO)               # no centro da folha
        self.assertEqual(linha.call_args.args[3:], ("Instrutor Teste", "Instrutor", "Esp. Teste"))

    def test_com_assinatura_digitalizada_ela_fica_no_centro_e_sem_assinatura_nao_da_erro(self):
        from io import BytesIO
        from PIL import Image
        png = BytesIO()
        Image.new("RGBA", (300, 80), (0, 0, 120, 255)).save(png, "PNG")
        with mock.patch.object(certificado_pdf, "_imagem_centrada", wraps=certificado_pdf._imagem_centrada) as imagem:
            com = certificado_pdf.gerar(self.dados(png.getvalue()))
        centros = [c.args[2] for c in imagem.call_args_list]
        self.assertIn(certificado_pdf.MEIO, centros)
        self.assertTrue(com.startswith(b"%PDF"))
        self.assertTrue(certificado_pdf.gerar(self.dados(None)).startswith(b"%PDF"))   # linha em branco, sem erro

    def test_assinatura_nao_tem_url_publica(self):
        cfg = ConfiguracaoEmpresa.obter()
        cfg.assinatura_instrutor = b"\x89PNG\r\n\x1a\n"
        cfg.save()
        self.client.logout()
        for caminho in ("/media/assinatura.png", "/static/assinatura.png", "/empresa/assinatura/"):
            self.assertIn(self.client.get(caminho).status_code, (302, 404))
        self.assertFalse(hasattr(ConfiguracaoEmpresa, "assinatura_url"))
