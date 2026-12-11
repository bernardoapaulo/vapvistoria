"""Regravações no ciclo novo: pagar antes ou depois de concluir, uma única vez; desfazer pagamento."""
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from financeiro.models import Recebimento
from regravacoes.models import RegistroRegravacao


class CicloRegravacaoTest(__import__("regravacoes.tests.base", fromlist=["BaseRegravacaoTest"]).BaseRegravacaoTest):
    def validos(self):
        return Recebimento.objects.filter(estornado_em__isnull=True)

    def pagar(self, r, usuario=None, **extra):
        self.client.force_login(usuario or self.admin)
        return self.client.post(reverse("regravacao_pagar", args=[r.pk]), {"forma": "pix", **extra}, follow=True)

    def test_pagar_antes_de_concluir_so_registra_e_o_recebimento_entra_ao_concluir(self):
        r = self.registro()
        self.pagar(r)
        r.refresh_from_db()
        self.assertEqual(r.recebimento_situacao, "recebido")
        self.assertFalse(Recebimento.objects.exists())
        self.client.post(reverse("regravacao_concluir", args=[r.pk]), {
            "data_concluida": timezone.localdate().isoformat(), "tecnico": self.tecnico.pk})
        self.assertEqual(self.validos().count(), 1)
        self.assertEqual(self.validos().get().valor, Decimal("400.00"))

    def test_concluir_sem_pagar_cria_conta_a_receber_sem_recebimento(self):
        r = self.registro()
        self.client.force_login(self.admin)
        self.client.post(reverse("regravacao_concluir", args=[r.pk]), {
            "data_concluida": timezone.localdate().isoformat(), "tecnico": self.tecnico.pk})
        r.refresh_from_db()
        self.assertTrue(r.lancado)
        self.assertFalse(Recebimento.objects.exists())
        from dashboard import inicio
        self.assertEqual(sum(d["total"] for d in inicio.devedores()), Decimal("400.00"))

    def test_pagar_depois_de_concluida_cria_um_recebimento_e_duplo_clique_nao_duplica(self):
        r = self.registro()
        self.client.force_login(self.admin)
        self.client.post(reverse("regravacao_concluir", args=[r.pk]), {
            "data_concluida": timezone.localdate().isoformat(), "tecnico": self.tecnico.pk})
        self.pagar(r)
        resposta = self.pagar(r)
        self.assertContains(resposta, "já está")
        self.assertEqual(self.validos().count(), 1)
        r.refresh_from_db()
        self.assertEqual(r.recebimento_situacao, "recebido")

    def test_desfazer_pagamento_estorna_e_volta_a_receber(self):
        r = self.registro()
        self.client.force_login(self.admin)
        self.client.post(reverse("regravacao_concluir", args=[r.pk]), {
            "data_concluida": timezone.localdate().isoformat(), "tecnico": self.tecnico.pk})
        self.pagar(r)
        self.client.post(reverse("regravacao_desfazer_pagamento", args=[r.pk]), {"motivo": "engano"})
        r.refresh_from_db()
        self.assertEqual(r.recebimento_situacao, "pendente")
        self.assertFalse(self.validos().exists())
        self.assertEqual(Recebimento.objects.count(), 1)

    def test_funcionario_nao_desfaz_pagamento(self):
        r = self.registro()
        self.pagar(r)
        self.client.force_login(self.func)
        resposta = self.client.post(reverse("regravacao_desfazer_pagamento", args=[r.pk]), {"motivo": "x"})
        self.assertEqual(resposta.status_code, 403)
