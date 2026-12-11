"""Vip/Preparação no ciclo novo: concluir não recebe; pagar é à parte, uma vez; desfazer estorna."""
from datetime import date
from decimal import Decimal

from django.urls import reverse

from financeiro.models import Recebimento
from vip_preparacao.tests.base import BaseVipTest


class CicloVipTest(BaseVipTest):
    def concluir_sem_pagar(self, r):
        self.client.force_login(self.admin)
        return self.client.post(reverse("vip_concluir", args=[r.pk]), {"valor": str(r.valor), "data": date.today().isoformat()}, follow=True)

    def test_concluir_sem_pagar_nao_cria_recebimento_e_cliente_vira_devedor(self):
        from dashboard import inicio
        r = self.registro()
        self.concluir_sem_pagar(r)
        r.refresh_from_db()
        self.assertTrue(r.concluido)
        self.assertFalse(Recebimento.objects.exists())
        self.assertEqual(sum(d["total"] for d in inicio.devedores()), Decimal("150.00"))

    def test_pagar_cria_um_recebimento_por_item_uma_vez_e_desfazer_estorna(self):
        r = self.registro(itens=[(self.vip, "100.00"), (self.polimento, "80.00")])
        self.concluir_sem_pagar(r)
        url = reverse("vip_pagar", args=[r.pk])
        self.client.post(url, {"forma": "pix"})
        resposta = self.client.post(url, {"forma": "pix"}, follow=True)          # duplo clique
        self.assertContains(resposta, "já está pago")
        self.assertEqual(Recebimento.objects.filter(estornado_em__isnull=True).count(), 2)
        self.assertEqual(sum(x.valor for x in Recebimento.objects.all()), Decimal("180.00"))
        self.client.post(reverse("vip_desfazer_pagamento", args=[r.pk]), {"motivo": "engano"})
        self.assertFalse(Recebimento.objects.filter(estornado_em__isnull=True).exists())
        self.assertEqual(Recebimento.objects.count(), 2)                         # estornos ficam registrados
        r.refresh_from_db()
        self.assertTrue(r.concluido)                                              # continua concluído, volta a "A Receber"

    def test_nao_paga_registro_nao_concluido(self):
        r = self.registro()
        self.client.force_login(self.admin)
        resposta = self.client.post(reverse("vip_pagar", args=[r.pk]), {"forma": "pix"}, follow=True)
        self.assertContains(resposta, "Conclua o registro antes")
        self.assertFalse(Recebimento.objects.exists())

    def test_lista_mostra_pagamento_e_filtra(self):
        pago, aberto = self.registro(placa="PAG1A23"), self.registro(placa="ABE1A23")
        self.concluir_sem_pagar(pago)
        self.concluir_sem_pagar(aberto)
        self.client.post(reverse("vip_pagar", args=[pago.pk]), {"forma": "pix"})
        base = reverse("vip_lista") + "?status=todos"
        html_pago = self.client.get(base + "&pagamento=pago").content.decode()
        html_aberto = self.client.get(base + "&pagamento=a_receber").content.decode()
        self.assertIn("PAG1A23", html_pago)
        self.assertNotIn("ABE1A23", html_pago)
        self.assertIn("ABE1A23", html_aberto)
        self.assertNotIn("PAG1A23", html_aberto)
