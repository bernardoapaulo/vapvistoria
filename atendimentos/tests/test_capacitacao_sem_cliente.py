"""Capacitação sem cliente vinculado: o aluno é a pessoa atendida; nada muda para os demais serviços nem para os números antigos."""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

from atendimentos.models import Atendimento
from dashboard import periodos
from dashboard.services import Filtros, clientes_novos_e_recorrentes, indicadores_operacionais, top_clientes
from financeiro.models import Recebimento

from .base import BaseAtendimentoTest


class CapacitacaoSemClienteTest(BaseAtendimentoTest):
    def setUp(self):
        self.client.force_login(self.admin)

    def dados_curso(self, **extra):
        dados = dict(cliente=None, tipo_servico=self.curso.pk, veiculo=None, aluno=self.aluno.pk, valor_cobrado="900.00")
        dados.update(extra)
        return self.dados_form(**dados)

    def test_modelo_aceita_capacitacao_sem_cliente(self):
        Atendimento(tipo_servico=self.curso, aluno=self.aluno, valor_cobrado=Decimal("1")).full_clean()

    def test_outros_servicos_continuam_exigindo_cliente(self):
        with self.assertRaises(ValidationError) as erro:
            Atendimento(tipo_servico=self.vistoria, veiculo=self.veiculo, valor_cobrado=Decimal("1")).full_clean()
        self.assertIn("Selecione o cliente", erro.exception.message_dict["cliente"][0])
        resposta = self.client.post(reverse("atendimento_novo"), self.dados_form(cliente=None))
        self.assertContains(resposta, "Selecione o cliente")
        self.assertEqual(Atendimento.objects.count(), 0)

    def test_capacitacao_continua_exigindo_o_aluno(self):
        resposta = self.client.post(reverse("atendimento_novo"), self.dados_curso(aluno=None))
        self.assertContains(resposta, "Informe o aluno")

    def test_cria_pelo_formulario_sem_cliente(self):
        resposta = self.client.post(reverse("atendimento_novo"), self.dados_curso())
        a = Atendimento.objects.get()
        self.assertRedirects(resposta, a.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual((a.cliente, a.aluno, a.pessoa_nome), (None, self.aluno, "Aluno Teste"))
        self.assertIn("Aluno Teste", str(a))

    def test_com_cliente_tambem_continua_valendo(self):
        self.client.post(reverse("atendimento_novo"), self.dados_curso(cliente=self.cliente.pk))
        self.assertEqual(Atendimento.objects.get().cliente, self.cliente)

    def test_formulario_nao_sugere_mais_cliente_pelo_aluno_e_mostra_a_turma(self):
        form = self.client.get(reverse("atendimento_novo")).context["form"]
        self.assertFalse(form.fields["cliente"].required)
        self.assertIn("exceto em capacitação", form.fields["cliente"].help_text)
        self.assertIn("Aluno Teste (Turma de Teste)", [r for _, r in form.fields["aluno"].choices])
        atalho = self.client.get(reverse("atendimento_novo"), {"aluno": self.aluno.pk}).context["form"]
        self.assertEqual(atalho.initial.get("aluno"), self.aluno.pk)
        self.assertNotIn("cliente", atalho.initial)

    def test_telas_mostram_o_aluno_no_lugar_do_cliente(self):
        a = self.criar(cliente=None, tipo_servico=self.curso, veiculo=None, aluno=self.aluno, valor_cobrado=Decimal("900"))
        self.assertContains(self.client.get(reverse("atendimento_lista")), "Aluno Teste")
        detalhe = self.client.get(a.get_absolute_url())
        self.assertEqual(detalhe.status_code, 200)
        self.assertContains(detalhe, "Aluno Teste")
        self.assertContains(self.client.get(self.aluno.get_absolute_url()), "Curso")          # histórico do aluno
        self.assertEqual(self.client.get(reverse("atendimento_lista"), {"q": "Aluno Teste"}).context["object_list"][0], a)

    def test_financeiro_funciona_sem_cliente(self):
        a = self.criar(cliente=None, tipo_servico=self.curso, veiculo=None, aluno=self.aluno, valor_cobrado=Decimal("900"), status="concluido")
        self.receber(a, valor="300", usuario=self.admin)
        for nome in ("recebimento_lista", "contas_receber", "financeiro", "dashboard", "inicio"):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 200, nome)
        recebimento = Recebimento.objects.get()
        self.assertContains(self.client.get(reverse("recebimento_lista")), "Aluno Teste")
        self.assertEqual(self.client.get(reverse("recebimento_detalhe", args=[recebimento.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("recebimento_estornar", args=[recebimento.pk])).status_code, 200)
        a.refresh_from_db()
        self.assertEqual((a.situacao_pagamento, a.valor_pago), ("parcial", Decimal("300.00")))

    def test_agenda_aceita_atendimento_de_capacitacao_sem_cliente(self):
        a = self.criar(cliente=None, tipo_servico=self.curso, veiculo=None, aluno=self.aluno, valor_cobrado=Decimal("900"))
        pagina = self.client.get(reverse("agendamento_novo"))
        self.assertEqual(pagina.status_code, 200)
        rotulos = [r for _, r in pagina.context["form"].fields["atendimento"].choices]
        self.assertTrue(any(r.startswith(f"#{a.pk} · Aluno Teste — Curso") for r in rotulos), rotulos)


class DashboardSemClienteTest(BaseAtendimentoTest):
    """Os números de clientes e de alunos não mudam por causa de atendimentos sem cliente."""
    def setUp(self):
        self.periodo = periodos.Periodo(periodos.PERSONALIZADO, date(2025, 3, 1), date(2025, 3, 31))
        self.f = Filtros(self.periodo)
        self.criar(status="concluido", data_atendimento=date(2025, 3, 5))                       # vistoria da Maria
        self.criar(status="concluido", data_atendimento=date(2025, 3, 6), cliente=self.outro_cliente,
                   veiculo=self.veiculo_outro, tipo_servico=self.limpeza, valor_cobrado=Decimal("100"))

    def antes(self):
        return clientes_novos_e_recorrentes(self.f), top_clientes(self.f)

    def test_numeros_de_clientes_nao_mudam_com_capacitacao_sem_cliente(self):
        novos_antes, top_antes = self.antes()
        self.criar(cliente=None, tipo_servico=self.curso, veiculo=None, aluno=self.aluno,
                   valor_cobrado=Decimal("900"), status="concluido", data_atendimento=date(2025, 3, 15))
        self.assertEqual(clientes_novos_e_recorrentes(self.f), novos_antes)
        self.assertEqual(top_clientes(self.f), top_antes)
        self.assertNotIn(None, [c["nome"] for c in top_clientes(self.f)])

    def test_alunos_atendidos_conta_o_aluno_mesmo_sem_cliente(self):
        self.criar(cliente=None, tipo_servico=self.curso, veiculo=None, aluno=self.aluno,
                   valor_cobrado=Decimal("900"), status="concluido", data_atendimento=date(2025, 3, 15))
        ind = indicadores_operacionais(self.f)
        self.assertEqual((ind["alunos_atendidos"], ind["servicos"]), (1, 3))
        self.assertEqual(clientes_novos_e_recorrentes(self.f)["novos"] + clientes_novos_e_recorrentes(self.f)["recorrentes"], 2)

    def test_atendimentos_com_cliente_na_capacitacao_continuam_entrando_nas_contas_de_cliente(self):
        self.criar(cliente=self.outro_cliente, tipo_servico=self.curso, veiculo=None, aluno=self.aluno,
                   valor_cobrado=Decimal("900"), status="concluido", data_atendimento=date(2025, 3, 15))
        nomes = [c["nome"] for c in top_clientes(self.f)]
        self.assertEqual(nomes[0], self.outro_cliente.nome)
