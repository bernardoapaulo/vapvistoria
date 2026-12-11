"""Item 1: devedores (soma por cliente, atrasados, pagos fora da lista) e as 4 caixas da página inicial."""
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from agenda.models import Agendamento
from atendimentos.models import Atendimento
from atendimentos.tests.base import BaseAtendimentoTest
from dashboard import inicio

D = Decimal


class BaseDevedoresTest(BaseAtendimentoTest):
    def setUp(self):
        self.hoje = timezone.localdate()
        self.mes_passado = self.hoje.replace(day=1) - timedelta(days=5)

    def concluido(self, cliente=None, valor="100.00", data=None, previsao=None, pago=False, **extra):
        a = self.criar(cliente=cliente or self.cliente, valor_cobrado=D(valor), status="concluido",
                       data_atendimento=data or self.hoje, previsao_pagamento=previsao, **extra)
        if pago:
            self.receber(a)
        return a

    def linhas(self, **filtros):
        return {d["cliente__nome"]: d for d in inicio.preparar(inicio.devedores(self.hoje, **filtros), self.hoje)}


class DevedoresTest(BaseDevedoresTest):
    def test_soma_por_cliente_quantidade_e_mais_antigo(self):
        self.concluido(valor="100.00", data=self.hoje - timedelta(days=3))
        self.concluido(valor="50.50", data=self.hoje - timedelta(days=1))
        self.concluido(cliente=self.outro_cliente, valor="30.00")
        linhas = self.linhas()
        maria = linhas[self.cliente.nome]
        self.assertEqual((maria["total"], maria["quantidade"], maria["mais_antigo"], maria["dias_mais_antigo"]),
                         (D("150.50"), 2, self.hoje - timedelta(days=3), 3))
        self.assertEqual(linhas[self.outro_cliente.nome]["total"], D("30.00"))

    def test_servico_pago_fica_fora_e_o_parcial_conta_so_o_saldo(self):
        self.concluido(valor="100.00", pago=True)
        parcial = self.concluido(valor="100.00")
        self.receber(parcial, valor="40.00")
        linhas = self.linhas()
        self.assertEqual(list(linhas), [self.cliente.nome])
        self.assertEqual((linhas[self.cliente.nome]["total"], linhas[self.cliente.nome]["quantidade"]), (D("60.00"), 1))

    def test_so_servico_realizado_conta_e_cancelado_ou_em_andamento_nao(self):
        self.criar(valor_cobrado=D("90.00"), status="em_andamento")
        self.criar(valor_cobrado=D("70.00"), status="cancelado")
        self.assertEqual(self.linhas(), {})

    def test_atrasado_por_mes_anterior_ou_previsao_vencida(self):
        self.concluido(cliente=self.cliente, data=self.mes_passado)                                    # mês anterior, sem previsão
        self.concluido(cliente=self.outro_cliente, previsao=self.hoje - timedelta(days=1))              # previsão vencida
        corrente = Atendimento.objects.create(                                                          # mês corrente: a receber normal
            cliente=self.criar().cliente, tipo_servico=self.vistoria, veiculo=self.veiculo, valor_cobrado=D("10.00"),
            status="concluido", data_atendimento=self.hoje)
        linhas = self.linhas()
        self.assertTrue(linhas[self.cliente.nome]["atrasado"])
        self.assertTrue(linhas[self.outro_cliente.nome]["atrasado"])
        corrente.delete()
        self.assertEqual(set(self.linhas(so_atrasados=True)), {self.cliente.nome, self.outro_cliente.nome})

    def test_mes_corrente_sem_previsao_vencida_nao_e_atrasado(self):
        self.concluido(data=self.hoje)
        self.concluido(cliente=self.outro_cliente, data=self.mes_passado, previsao=self.hoje + timedelta(days=5))
        linhas = self.linhas()
        self.assertFalse(linhas[self.cliente.nome]["atrasado"])
        self.assertFalse(linhas[self.outro_cliente.nome]["atrasado"])          # previsão futura vale mais que o mês
        self.assertEqual(self.linhas(so_atrasados=True), {})

    def test_filtros_de_busca_cliente_e_periodo_e_ordenacao(self):
        self.concluido(valor="500.00", data=self.hoje - timedelta(days=2))
        self.concluido(cliente=self.outro_cliente, valor="900.00", data=self.hoje - timedelta(days=20))
        self.assertEqual(list(self.linhas(termo="joão")), [self.outro_cliente.nome])
        self.assertEqual(list(self.linhas(cliente=self.cliente)), [self.cliente.nome])
        self.assertEqual(list(self.linhas(de=self.hoje - timedelta(days=5))), [self.cliente.nome])
        ordem = lambda o: [d["cliente__nome"] for d in inicio.devedores(self.hoje, ordem=o)]
        self.assertEqual(ordem("maior_valor")[0], self.outro_cliente.nome)
        self.assertEqual(ordem("mais_antigo")[0], self.outro_cliente.nome)
        self.assertEqual(ordem("nome")[0], self.outro_cliente.nome)       # "João" antes de "Maria"

    def test_resumo_limita_a_lista_mas_o_total_geral_e_de_todos(self):
        for i in range(10):
            c = self.cliente.__class__.objects.create(nome=f"Devedor {i:02d}")
            self.concluido(cliente=c, valor=f"{10 + i}.00")
        r = inicio.resumo_devedores(limite=8, hoje=self.hoje)
        self.assertEqual((len(r["linhas"]), r["quantidade_clientes"], r["mostrando"]), (8, 10, 8))
        self.assertEqual(r["total_geral"], sum(D(f"{10 + i}.00") for i in range(10)))
        self.assertEqual(r["linhas"][0]["total"], D("19.00"))             # os maiores primeiro


class PaginaDeDevedoresTest(BaseDevedoresTest):
    def test_pagina_com_filtros_e_permissao(self):
        self.concluido(valor="123.00", data=self.mes_passado)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("devedores"))
        self.assertContains(r, "Maria Teste")
        self.assertContains(r, "Atrasado")
        self.assertContains(r, "R$ 123,00")
        self.assertContains(r, "Receber tudo deste cliente")
        self.assertContains(r, "concluído em")
        self.assertContains(self.client.get(reverse("devedores"), {"q": "zzz"}), "Nenhum cliente devendo")
        self.assertContains(self.client.get(reverse("devedores"), {"atrasados": "on"}), "Maria Teste")

    def test_funcionario_nao_acessa_a_pagina_de_devedores(self):
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(reverse("devedores")).status_code, 403)


class CaixasDaPaginaInicialTest(BaseDevedoresTest):
    def test_administrador_ve_as_quatro_caixas_com_os_valores(self):
        self.concluido(valor="200.00", data=self.mes_passado)
        self.criar(valor_cobrado=D("50.00"), status="em_andamento")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("inicio"))
        self.assertContains(r, "Devedores")
        self.assertContains(r, "R$ 200,00")
        self.assertContains(r, "A Receber")
        self.assertContains(r, "Marcar como pago")                          # botão do ciclo na caixa de devedores
        self.assertContains(r, "Agendados")
        self.assertContains(r, "A Realizar")
        c = r.context["caixas"]
        self.assertEqual((c["a_receber"]["quantidade"], c["a_realizar"]["total"]), (1, 1))

    def test_a_receber_so_conta_o_concluido_e_o_que_esta_em_andamento_e_a_realizar(self):
        self.criar(valor_cobrado=D("80.00"), status="em_andamento")
        self.assertEqual(inicio.a_receber()["total"], D("0.00"))
        self.assertEqual(inicio.resumo_devedores()["quantidade_clientes"], 0)

    def test_agendados_hoje_e_proximos_sete_dias(self):
        a = self.criar(status="agendado")
        agora = timezone.now().replace(hour=15, minute=0, second=0, microsecond=0)
        for dias in (0, 3, 20):
            Agendamento.objects.create(atendimento=a, inicio=agora + timedelta(days=dias),
                                       fim=agora + timedelta(days=dias, hours=1), status="agendado")
        r = inicio.agendados()
        self.assertEqual((len(r["hoje"]), len(r["proximos"]), r["total"]), (1, 1, 2))

    def test_a_realizar_soma_modulos_sem_contar_duas_vezes(self):
        from vip_preparacao.models import RegistroVip
        self.criar(status="solicitado")
        RegistroVip.objects.create(cliente=self.cliente, placa="VIP1A23", marca="Fiat", modelo="Argo", cor="branco",
                                   ano=2021, data_preparacao=self.hoje, criado_por=self.admin, alterado_por=self.admin)
        from regravacoes.models import RegistroRegravacao
        RegistroRegravacao.objects.create(cliente=self.cliente, placa="REG1A23", servico_chassi=True)
        self.assertEqual(inicio.a_realizar(), {"total": 3, "atendimentos": 1, "vip": 1, "regravacoes": 1, "pre_pago": None})

    def test_funcionario_nao_recebe_devedores_nem_valores(self):
        self.concluido(valor="777.00", data=self.mes_passado)
        self.client.force_login(self.func)
        caixas = inicio.caixas_da_pagina_inicial(self.func)
        self.assertNotIn("devedores", caixas)
        self.assertNotIn("a_receber", caixas)
        r = self.client.get(reverse("inicio"))
        self.assertNotContains(r, "Devedores")
        self.assertNotContains(r, "777,00")
        self.assertNotContains(r, "Total devido")
