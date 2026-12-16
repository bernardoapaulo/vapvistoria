"""
Cobrança do curso do aluno: valor copiado do curso, recebimento criado UMA vez ao anexar o comprovante, devedores, alunos
antigos sem cobrança, estorno, mês fechado e permissões. Só dados FICTÍCIOS (CPFs gerados com dígitos válidos).
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from atendimentos.models import Atendimento
from cadastros import cobranca
from cadastros.dados_ficticios import _cpf
from cadastros.models import Aluno, ComprovanteAluno, HistoricoAluno
from cadastros.tests.fabrica import criar_aluno, criar_turma, curso_de_teste
from cadastros.tests.test_certificados import pdf_valido
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO
from dashboard import inicio
from financeiro import services
from financeiro.models import FechamentoMes, Recebimento
from regravacoes.models import ConfiguracaoEmpresa

S = Aluno.Situacao
HOJE = timezone.localdate()


class BaseCobrancaTest(TestCase):
    def setUp(self):
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.func = usuarios.create_user("func")
        self.func.groups.add(Group.objects.get(name=FUNCIONARIO))
        self.curso = curso_de_teste("Curso Pago de Teste", 20, "CPT")
        self.curso.valor_padrao = Decimal("300.00")
        self.curso.save()
        self.turma = criar_turma("Turma de Cobranca", data_inicio=HOJE - timedelta(days=5), data_termino=HOJE + timedelta(days=5))
        self.n = 0
        self.client.force_login(self.admin)

    def aluno(self, nome="Aluno Cobrado Teste", **extra):
        self.n += 1
        dados = {"cpf": _cpf(f"{600000000 + self.n * 1237:09d}"), "curso": self.curso, "carga_horaria": 20}
        dados.update(extra)
        return criar_aluno(nome, turma=self.turma, **dados)

    def url(self, aluno):
        return reverse("aluno_comprovante_anexar", args=[aluno.pk])

    def pagar(self, aluno, arquivo=True, **extra):
        dados = {"forma": "pix", "data": HOJE.isoformat(), "confirmo_valor": "on", "motivo": ""}
        dados.update(extra)
        if arquivo:
            dados["arquivo"] = SimpleUploadedFile("c.pdf", pdf_valido(), content_type="application/pdf")
        return self.client.post(self.url(aluno), dados)

    def recebimentos(self, aluno):
        return Recebimento.objects.filter(atendimento__aluno=aluno)


class ValorEDevedorTest(BaseCobrancaTest):
    def test_cadastro_novo_copia_o_valor_do_curso_e_o_valor_do_servico_pode_mudar_depois(self):
        aluno = self.aluno()
        self.assertEqual((aluno.valor_curso, aluno.cobranca_ativa), (Decimal("300.00"), True))
        self.curso.valor_padrao = Decimal("999.00")
        self.curso.save()
        aluno.refresh_from_db()
        self.assertEqual(aluno.valor_curso, Decimal("300.00"))          # o histórico não muda

    def test_aluno_sem_comprovante_aparece_em_devedores_e_na_pagina_inicial_com_a_etiqueta_curso(self):
        aluno = self.aluno("Devedor Curso Teste")
        pagina = self.client.get(reverse("devedores"))
        self.assertContains(pagina, "Devedor Curso Teste")
        self.assertContains(pagina, "Alunos devendo curso (1)")
        self.assertContains(pagina, "Anexar comprovante")
        self.assertContains(pagina, aluno.get_absolute_url())
        inicial = self.client.get(reverse("inicio"))
        self.assertContains(inicial, "Alunos devendo curso")
        self.assertContains(inicial, "Devedor Curso Teste")

    def test_quem_nao_e_devedor(self):
        self.aluno("Interessado Teste", situacao=S.INTERESSADO)
        self.aluno("Cancelado Teste", situacao=S.CANCELADO)
        self.aluno("Ausente Teste", situacao=S.AUSENTE)
        self.aluno("Cortesia Teste", valor_curso=Decimal("0.00"))
        self.aluno("Antigo Teste", cobranca_ativa=False)
        self.aluno("Sem Curso Teste", curso=None, carga_horaria=None)
        self.assertEqual(cobranca.linhas_de_devedores(), [])
        self.assertNotContains(self.client.get(reverse("devedores")), "Alunos devendo curso (")

    def test_situacoes_inscrito_aprovado_e_reprovado_sao_devedoras(self):
        for i, situacao in enumerate((S.INSCRITO, S.APROVADO, S.REPROVADO)):
            self.aluno(f"Devedor {i} Teste", situacao=situacao)
        self.assertEqual(len(cobranca.linhas_de_devedores()), 3)

    def test_atrasado_depois_do_termino_da_turma_ou_trinta_dias_sem_termino(self):
        aluno = self.aluno()
        self.assertFalse(cobranca.atrasado(aluno))
        self.assertTrue(cobranca.atrasado(aluno, HOJE + timedelta(days=6)))
        sem_termino = criar_turma("Sem termino", data_inicio=HOJE)
        a2 = self.aluno("Outro Teste", turma=None) if False else criar_aluno("Outro Teste", turma=sem_termino, curso=self.curso)
        self.assertFalse(cobranca.atrasado(a2))
        self.assertTrue(cobranca.atrasado(a2, HOJE + timedelta(days=31)))

    def test_alunos_ja_existentes_ficam_como_historico_pela_migracao(self):
        campo = Aluno._meta.get_field("cobranca_ativa")
        self.assertEqual((campo.default, campo.db_default), (True, False))      # o banco marca os antigos como histórico

    def test_situacao_em_texto_pago_a_receber_e_sem_cobranca(self):
        aluno = self.aluno()
        self.assertEqual(aluno.pagamento_curso_texto, "A Receber")
        self.assertEqual(self.aluno("Cortesia 2 Teste", valor_curso=Decimal("0.00")).pagamento_curso_texto, "Sem cobrança")
        self.pagar(aluno)
        aluno = Aluno.objects.get(pk=aluno.pk)
        self.assertEqual(aluno.pagamento_curso_texto, "Pago")
        pagina = self.client.get(aluno.get_absolute_url())
        self.assertContains(pagina, "Pago")
        self.assertContains(self.client.get(reverse("turma_detalhe", args=[self.turma.pk])), "Pago")


class PagarComComprovanteTest(BaseCobrancaTest):
    def test_anexar_cria_o_recebimento_uma_vez_e_o_aluno_sai_de_devedor(self):
        aluno = self.aluno()
        resposta = self.pagar(aluno)
        self.assertRedirects(resposta, aluno.get_absolute_url())
        r = self.recebimentos(aluno).get()
        self.assertEqual((r.valor, r.forma, r.data), (Decimal("300.00"), "pix", HOJE))
        self.assertEqual(r.atendimento.tipo_servico, self.curso)
        self.assertEqual(r.atendimento.situacao_pagamento, "pago")
        self.assertTrue(ComprovanteAluno.objects.filter(aluno=aluno).exists())
        self.assertEqual(cobranca.linhas_de_devedores(), [])

    def test_o_valor_entra_na_receita_do_financeiro_como_capacitacao(self):
        self.pagar(self.aluno())
        periodo = services.periodos.calcular(services.periodos.ESTE_MES)
        self.assertEqual(services.total_recebido(periodo), Decimal("300.00"))
        self.assertEqual(services.receita_por_categoria(periodo)["capacitacao"], Decimal("300.00"))

    def test_reanexar_substituir_e_duplo_clique_nunca_duplicam_o_recebimento(self):
        aluno = self.aluno()
        self.pagar(aluno)
        self.pagar(aluno)                                     # duplo clique / reanexar
        self.pagar(aluno)                                     # substituir o arquivo
        self.assertEqual(self.recebimentos(aluno).count(), 1)
        self.assertEqual(Atendimento.objects.filter(aluno=aluno).count(), 1)
        self.assertEqual(ComprovanteAluno.objects.filter(aluno=aluno).count(), 1)

    def test_arquivo_invalido_nao_cria_recebimento_nem_atendimento(self):
        aluno = self.aluno()
        resposta = self.client.post(self.url(aluno), {
            "forma": "pix", "data": HOJE.isoformat(), "confirmo_valor": "on",
            "arquivo": SimpleUploadedFile("x.pdf", b"isto nao e um pdf", content_type="application/pdf")})
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(self.recebimentos(aluno).exists())
        self.assertFalse(Atendimento.objects.filter(aluno=aluno).exists())
        self.assertFalse(ComprovanteAluno.objects.filter(aluno=aluno).exists())
        self.assertEqual(len(cobranca.linhas_de_devedores()), 1)

    def test_falha_no_recebimento_desfaz_tambem_o_arquivo(self):
        FechamentoMes.objects.create(mes=HOJE.replace(day=1), fechado=True)
        aluno = self.aluno()
        resposta = self.pagar(aluno)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "está fechado")
        self.assertFalse(self.recebimentos(aluno).exists())
        self.assertFalse(ComprovanteAluno.objects.filter(aluno=aluno).exists())      # nada foi gravado
        self.assertEqual(len(cobranca.linhas_de_devedores()), 1)

    def test_pede_forma_confirmacao_do_valor_e_data_valida(self):
        aluno = self.aluno()
        self.assertEqual(self.pagar(aluno, forma="").status_code, 200)
        self.assertEqual(self.pagar(aluno, confirmo_valor="").status_code, 200)
        self.assertEqual(self.pagar(aluno, data=(HOJE + timedelta(days=2)).isoformat()).status_code, 200)
        self.assertFalse(self.recebimentos(aluno).exists())

    def test_formas_de_pagamento_da_janelinha(self):
        aluno = self.aluno()
        pagina = self.client.get(aluno.get_absolute_url())
        for forma in ("Dinheiro", "Pix", "Cartão de débito", "Cartão de crédito", "Transferência"):
            self.assertContains(pagina, forma)
        self.assertContains(pagina, "dialogo-pagamento-curso")

    def test_desconto_do_administrador_vale_e_zero_e_cortesia(self):
        aluno = self.aluno(valor_curso=Decimal("250.00"))
        self.pagar(aluno)
        self.assertEqual(self.recebimentos(aluno).get().valor, Decimal("250.00"))
        cortesia = self.aluno("Cortesia 3 Teste", valor_curso=Decimal("0.00"))
        self.pagar(cortesia)                                  # só o arquivo: não há o que receber
        self.assertFalse(self.recebimentos(cortesia).exists())
        self.assertTrue(ComprovanteAluno.objects.filter(aluno=cortesia).exists())

    def test_aluno_antigo_anexa_comprovante_sem_gerar_recebimento(self):
        antigo = self.aluno("Antigo 2 Teste", cobranca_ativa=False)
        self.client.post(self.url(antigo), {"arquivo": SimpleUploadedFile("c.pdf", pdf_valido(), content_type="application/pdf")})
        self.assertTrue(ComprovanteAluno.objects.filter(aluno=antigo).exists())
        self.assertFalse(self.recebimentos(antigo).exists())

    def test_administrador_liga_a_cobranca_de_um_aluno_antigo(self):
        antigo = self.aluno("Antigo 3 Teste", cobranca_ativa=False, valor_curso=Decimal("300.00"))
        self.assertEqual(cobranca.linhas_de_devedores(), [])
        dados = {"nome": antigo.nome, "cpf": antigo.cpf, "curso": self.curso.pk, "carga_horaria": 20, "valor_curso": "300.00",
                 "cobranca_ativa": "on", "situacao": "inscrito", "data_nascimento": "1990-01-01", "sexo": "M", "celular": "(27) 99999-0000",
                 "endereco": "Rua de Teste", "cep": "29000-000", "turma": self.turma.pk, "data_cadastro": HOJE.isoformat()}
        resposta = self.client.post(reverse("aluno_editar", args=[antigo.pk]), dados)
        self.assertEqual(resposta.status_code, 302, getattr(resposta, "context", None) and resposta.context["form"].errors)
        self.assertEqual(len(cobranca.linhas_de_devedores()), 1)


class SemComprovanteTest(BaseCobrancaTest):
    def test_sem_arquivo_exige_motivo(self):
        aluno = self.aluno()
        resposta = self.pagar(aluno, arquivo=False)
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(self.recebimentos(aluno).exists())

    def test_administrador_registra_o_pagamento_sem_arquivo_com_motivo(self):
        aluno = self.aluno()
        self.pagar(aluno, arquivo=False, forma="dinheiro", motivo="pagou em dinheiro no balcão")
        r = self.recebimentos(aluno).get()
        self.assertIn("pagou em dinheiro", r.observacao)
        self.assertFalse(ComprovanteAluno.objects.filter(aluno=aluno).exists())
        self.assertEqual(cobranca.linhas_de_devedores(), [])
        # o certificado continua exigindo o comprovante anexado
        Aluno.objects.filter(pk=aluno.pk).update(situacao=S.APROVADO)
        self.assertEqual(self.client.get(reverse("aluno_certificado_gerar", args=[aluno.pk])).status_code, 403)


class RemoverEEstornarTest(BaseCobrancaTest):
    def setUp(self):
        super().setUp()
        self.aluno_pago = self.aluno("Pago Teste", situacao=S.APROVADO)
        self.pagar(self.aluno_pago)
        self.remover = reverse("aluno_comprovante_remover", args=[self.aluno_pago.pk])

    def test_remover_bloqueia_o_certificado_e_nao_apaga_o_recebimento(self):
        self.client.post(self.remover, {"estornar": "nao"})
        self.assertFalse(ComprovanteAluno.objects.filter(aluno=self.aluno_pago).exists())
        self.assertEqual(self.recebimentos(self.aluno_pago).validos().count(), 1)
        self.assertEqual(self.client.get(reverse("aluno_certificado_gerar", args=[self.aluno_pago.pk])).status_code, 403)
        self.assertEqual(cobranca.linhas_de_devedores(), [])          # continua pago

    def test_a_tela_de_remocao_pergunta_se_quer_estornar(self):
        pagina = self.client.get(self.remover)
        self.assertContains(pagina, "não apaga o recebimento")
        self.assertContains(pagina, "Estornar o recebimento também")

    def test_estorno_exige_motivo_e_volta_a_ser_devedor_sem_apagar_o_registro(self):
        sem_motivo = self.client.post(self.remover, {"estornar": "sim", "motivo": ""})
        self.assertEqual(sem_motivo.status_code, 400)
        self.assertTrue(ComprovanteAluno.objects.filter(aluno=self.aluno_pago).exists())
        self.client.post(self.remover, {"estornar": "sim", "motivo": "pagamento lançado errado"})
        r = self.recebimentos(self.aluno_pago).get()
        self.assertTrue(r.estornado)
        self.assertEqual(r.motivo_estorno, "pagamento lançado errado")
        self.assertFalse(ComprovanteAluno.objects.filter(aluno=self.aluno_pago).exists())
        self.assertEqual(len(cobranca.linhas_de_devedores()), 1)
        self.pagar(self.aluno_pago)                                    # pagar de novo cria novo recebimento válido
        self.assertEqual(self.recebimentos(self.aluno_pago).validos().count(), 1)
        self.assertEqual(self.recebimentos(self.aluno_pago).count(), 2)

    def test_estorno_em_mes_fechado_e_barrado_e_nada_muda(self):
        FechamentoMes.objects.create(mes=HOJE.replace(day=1), fechado=True)
        resposta = self.client.post(self.remover, {"estornar": "sim", "motivo": "motivo qualquer"})
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(ComprovanteAluno.objects.filter(aluno=self.aluno_pago).exists())          # nem o arquivo saiu
        self.assertFalse(self.recebimentos(self.aluno_pago).get().estornado)

    def test_funcionario_nao_remove_nem_estorna(self):
        self.client.force_login(self.func)
        self.assertEqual(self.client.post(self.remover, {"estornar": "sim", "motivo": "x y z"}).status_code, 403)
        self.assertTrue(ComprovanteAluno.objects.filter(aluno=self.aluno_pago).exists())


class PermissoesTest(BaseCobrancaTest):
    def test_funcionario_nao_ve_cursos_valores_nem_devedores_de_curso(self):
        aluno = self.aluno()
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(aluno.get_absolute_url()).status_code, 403)
        self.assertEqual(self.client.get(self.url(aluno)).status_code, 403)
        self.assertEqual(self.pagar(aluno).status_code, 403)
        self.assertEqual(self.client.get(reverse("devedores")).status_code, 403)
        self.assertFalse(self.recebimentos(aluno).exists())
        self.assertNotIn("devedores_cursos", inicio.caixas_da_pagina_inicial(self.func))

    def test_funcionario_nao_altera_valor_nem_cobranca_no_formulario(self):
        from cadastros.forms import AlunoForm
        self.assertNotIn("valor_curso", AlunoForm(usuario=self.func).fields)
        self.assertIn("valor_curso", AlunoForm(usuario=self.admin).fields)

    def test_valor_travado_depois_de_pago(self):
        from cadastros.forms import AlunoForm
        aluno = self.aluno()
        self.pagar(aluno)
        form = AlunoForm(instance=Aluno.objects.get(pk=aluno.pk), usuario=self.admin)
        self.assertTrue(form.fields["valor_curso"].disabled)


class FiltroDePagamentoTest(BaseCobrancaTest):
    def test_filtra_a_lista_de_alunos_e_a_da_turma_por_pagamento(self):
        devedor = self.aluno("Devedor Filtro Teste")
        pago = self.aluno("Pago Filtro Teste")
        sem = self.aluno("Sem Filtro Teste", valor_curso=Decimal("0.00"))
        self.pagar(pago)
        for chave, esperado in (("a_receber", devedor), ("pago", pago), ("sem_cobranca", sem)):
            lista = self.client.get(reverse("aluno_lista"), {"pagamento": chave})
            self.assertContains(lista, esperado.nome)
            outros = {devedor, pago, sem} - {esperado}
            for outro in outros:
                self.assertNotContains(lista, outro.nome)
            turma = self.client.get(reverse("turma_detalhe", args=[self.turma.pk]), {"pagamento": chave})
            self.assertContains(turma, esperado.nome)
            for outro in outros:
                self.assertNotContains(turma, outro.nome)
