"""Ciclo do serviço: concluir (sem receber), pagar (uma vez), desfazer, devedores, mês fechado e permissões."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from atendimentos import ciclo
from atendimentos.models import Atendimento
from atendimentos.tests.base import BaseAtendimentoTest, Cat
from dashboard import inicio
from financeiro import regras
from financeiro.models import FechamentoMes, Recebimento, RepasseRecebimento
from servicos.models import TipoServico

Status = Atendimento.Status


class CicloTest(BaseAtendimentoTest):
    def andamento(self, **extra):
        return self.criar(status=Status.EM_ANDAMENTO, **extra)

    def recebimentos(self, a):
        return Recebimento.objects.filter(atendimento=a, estornado_em__isnull=True)

    def test_concluir_nao_cria_recebimento_e_grava_a_data(self):
        a = self.andamento()
        ciclo.concluir([a], self.admin, date(2026, 3, 5) if False else timezone.localdate())
        a.refresh_from_db()
        self.assertEqual((a.status, a.situacao_pagamento), (Status.CONCLUIDO, "pendente"))
        self.assertEqual(a.concluido_em, timezone.localdate())
        self.assertFalse(Recebimento.objects.exists())

    def test_concluido_sem_pagar_e_devedor_e_conta_a_receber_e_pago_sai(self):
        a = self.andamento()
        ciclo.concluir([a], self.admin)
        devedores = list(inicio.devedores())
        self.assertEqual([(d["cliente__nome"], d["total"]) for d in devedores], [("Maria Teste", Decimal("250.00"))])
        self.assertEqual(inicio.a_receber()["total"], Decimal("250.00"))
        ciclo.pagar([a], "pix", timezone.localdate(), self.admin)
        self.assertEqual(list(inicio.devedores()), [])
        self.assertEqual(inicio.a_receber()["total"], Decimal("0.00"))

    def test_servico_em_andamento_nao_e_devedor_nem_a_receber_e_o_pago_adiantado_aparece_a_parte(self):
        a = self.andamento()
        self.assertEqual(list(inicio.devedores()), [])
        self.assertEqual(inicio.a_receber()["total"], Decimal("0.00"))
        ciclo.pagar([a], "pix", timezone.localdate(), self.admin)
        self.assertEqual(inicio.a_realizar(com_valores=True)["pre_pago"], Decimal("250.00"))
        self.assertIsNone(inicio.a_realizar()["pre_pago"])
        self.assertEqual(inicio.a_receber()["total"], Decimal("0.00"))

    def test_pagar_cria_um_recebimento_e_clicar_de_novo_nao_duplica(self):
        a = self.andamento()
        ciclo.concluir([a], self.admin)
        ciclo.pagar([a], "pix", timezone.localdate(), self.admin)
        with self.assertRaisesMessage(ValidationError, "já está pago"):
            ciclo.pagar([a], "pix", timezone.localdate(), self.admin)
        self.assertEqual(self.recebimentos(a).count(), 1)
        a.refresh_from_db()
        self.assertEqual((a.situacao_pagamento, a.valor_pago), ("pago", Decimal("250.00")))

    def test_duplo_clique_pela_view_grava_um_so_recebimento(self):
        a = self.andamento()
        self.client.force_login(self.admin)
        url = reverse("atendimento_pagar", args=[a.pk])
        dados = {"forma": "pix"}
        self.client.post(url, dados)
        r = self.client.post(url, dados, follow=True)
        self.assertContains(r, "já está pago")
        self.assertEqual(self.recebimentos(a).count(), 1)

    def test_pago_antes_de_concluir_e_concluir_depois_nao_gera_outro_recebimento(self):
        a = self.andamento()
        ciclo.pagar([a], "dinheiro", timezone.localdate(), self.admin)
        self.assertEqual(self.recebimentos(a).count(), 1)
        self.assertEqual(list(inicio.devedores()), [])
        ciclo.concluir([a], self.admin)
        self.assertEqual(self.recebimentos(a).count(), 1)
        a.refresh_from_db()
        self.assertEqual((a.status, a.situacao_pagamento), (Status.CONCLUIDO, "pago"))

    def test_concluir_de_novo_avisa_e_nao_muda_nada(self):
        a = self.andamento()
        ciclo.concluir([a], self.admin)
        with self.assertRaisesMessage(ValidationError, "já está concluído"):
            ciclo.concluir([a], self.admin)

    def test_pagamento_com_valor_alterado_so_para_quem_pode_editar_recebimento(self):
        a = self.andamento(valor_cobrado=Decimal("300.00"))
        self.client.force_login(self.func)
        self.client.post(reverse("atendimento_pagar", args=[a.pk]), {"forma": "pix", "valor": "10.00"})
        self.assertEqual(self.recebimentos(a).get().valor, Decimal("300.00"))      # Funcionário: sempre o saldo

    def test_desfazer_pagamento_estorna_registra_historico_e_volta_a_receber(self):
        a = self.andamento()
        ciclo.concluir([a], self.admin)
        ciclo.pagar([a], "pix", timezone.localdate(), self.admin)
        self.assertEqual(ciclo.desfazer_pagamento([a], "pago por engano", self.admin), 1)
        a.refresh_from_db()
        self.assertEqual((a.situacao_pagamento, a.valor_pago), ("pendente", Decimal("0.00")))
        rec = Recebimento.objects.get(atendimento=a)
        self.assertIsNotNone(rec.estornado_em)                                  # fica registrado, nunca apagado
        self.assertTrue(a.historico.filter(tipo="pagamento", valor_novo__icontains="estorno").exists())
        self.assertEqual(len(list(inicio.devedores())), 1)
        with self.assertRaisesMessage(ValidationError, "não tem pagamento"):
            ciclo.desfazer_pagamento([a], "", self.admin)

    def test_mes_fechado_bloqueia_pagar_e_desfazer(self):
        a = self.andamento()
        ciclo.concluir([a], self.admin)
        mes_passado = (timezone.localdate().replace(day=1) - timedelta(days=1))
        FechamentoMes.objects.create(mes=mes_passado.replace(day=1), fechado=True)
        with self.assertRaisesMessage(ValidationError, "fechado"):
            ciclo.pagar([a], "pix", mes_passado, self.admin)
        self.assertFalse(Recebimento.objects.exists())
        FechamentoMes.objects.all().delete()
        ciclo.pagar([a], "pix", mes_passado, self.admin)
        FechamentoMes.objects.create(mes=mes_passado.replace(day=1), fechado=True)
        with self.assertRaisesMessage(ValidationError, "fechado"):
            ciclo.desfazer_pagamento([a], "x", self.admin)
        self.assertEqual(self.recebimentos(a).count(), 1)

    def test_reabrir_volta_a_andamento_com_historico(self):
        a = self.andamento()
        ciclo.concluir([a], self.admin)
        ciclo.reabrir([a], self.admin)
        a.refresh_from_db()
        self.assertEqual((a.status, a.data_conclusao), (Status.EM_ANDAMENTO, None))
        self.assertTrue(a.historico.filter(tipo="reabertura", usuario=self.admin).exists())

    def test_cancelado_nao_conclui_nem_recebe(self):
        a = self.criar(status=Status.CANCELADO)
        with self.assertRaises(ValidationError):
            ciclo.concluir([a], self.admin)
        with self.assertRaises(ValidationError):
            ciclo.pagar([a], "pix", timezone.localdate(), self.admin)

    def test_pequeno_reparo_de_250_vira_50_de_receita_e_200_a_repassar(self):
        reparo = TipoServico.objects.create(nome="Reparo", categoria=Cat.REPAROS, valor_padrao="250.00")
        a = self.andamento(tipo_servico=reparo)
        ciclo.concluir([a], self.admin)
        self.assertFalse(RepasseRecebimento.objects.exists())                  # concluir não divide nada
        ciclo.pagar([a], "pix", timezone.localdate(), self.admin)
        parcela = RepasseRecebimento.objects.get()
        self.assertEqual((parcela.valor_vap, parcela.valor_repasse), (Decimal("50.00"), Decimal("200.00")))

    def test_permissoes_funcionario_conclui_e_paga_mas_nao_desfaz_nem_reabre(self):
        a = self.andamento()
        self.client.force_login(self.func)
        self.client.post(reverse("atendimento_concluir", args=[a.pk]))
        self.client.post(reverse("atendimento_pagar", args=[a.pk]), {"forma": "pix"})
        self.assertEqual(self.client.post(reverse("atendimento_desfazer_pagamento", args=[a.pk]), {"motivo": "x"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("atendimento_reabrir_servico", args=[a.pk])).status_code, 403)
        a.refresh_from_db()
        self.assertEqual((a.status, a.situacao_pagamento), (Status.CONCLUIDO, "pago"))

    def test_so_aceita_post(self):
        a = self.andamento()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("atendimento_pagar", args=[a.pk])).status_code, 405)

    def test_lista_mostra_duas_etiquetas_e_os_botoes(self):
        a = self.andamento()
        self.client.force_login(self.admin)
        html = self.client.get(reverse("atendimento_lista")).content.decode()
        for texto in ("Marcar como concluído", "Marcar como pago", "A Receber", "Em andamento"):
            self.assertIn(texto, html)
        ciclo.concluir([a], self.admin)
        ciclo.pagar([a], "pix", timezone.localdate(), self.admin)
        html = self.client.get(reverse("atendimento_lista")).content.decode()
        self.assertNotIn('data-ciclo="pagar" data-url', html)
        self.assertIn("Desfazer pagamento", html)
