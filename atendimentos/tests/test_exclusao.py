"""Exclusão (arquivamento) de serviços e pagamentos: estorno, mês fechado, totais, permissões e clique duplo."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils import timezone

from agenda.models import Agendamento
from atendimentos import exclusao
from atendimentos.models import Atendimento
from financeiro import services
from financeiro.models import FechamentoMes, Recebimento, RegistroAuditoria

from .base import BaseAtendimentoTest

HOJE = timezone.localdate()
D = Decimal


def textos(resposta):
    return " ".join(str(m) for m in get_messages(resposta.wsgi_request))


class BaseExclusaoTest(BaseAtendimentoTest):
    def setUp(self):
        self.client.force_login(self.admin)

    def excluir(self, a, **extra):
        dados = {"motivo": "Lançado por engano"}
        dados.update(extra)
        return self.client.post(reverse("atendimento_excluir", args=[a.pk]), dados, follow=True)

    def excluir_pagamento(self, r, motivo="Pago em duplicidade"):
        return self.client.post(reverse("recebimento_excluir", args=[r.pk]), {"motivo": motivo}, follow=True)


class ExcluirServicoTest(BaseExclusaoTest):
    def test_sem_pagamentos_sai_das_listas_e_fica_guardado_com_quem_e_por_que(self):
        a = self.criar()
        resposta = self.excluir(a)
        self.assertIn("Serviço excluído", textos(resposta))
        self.assertFalse(Atendimento.objects.filter(pk=a.pk).exists())
        a = Atendimento.todos.get(pk=a.pk)
        self.assertEqual((a.excluido_por, a.motivo_exclusao), (self.admin, "Lançado por engano"))
        self.assertTrue(a.historico.filter(tipo="exclusao").exists())
        self.assertEqual(self.client.get(reverse("atendimento_detalhe", args=[a.pk])).status_code, 404)

    def test_tela_lista_os_pagamentos_e_o_total_sem_falar_em_veiculos(self):
        a = self.criar(valor_cobrado=D("900.00"))
        self.receber(a, "810")
        self.receber(a, "90")
        pagina = self.client.get(reverse("atendimento_excluir", args=[a.pk]))
        self.assertContains(pagina, "2 pagamentos registrados no Financeiro (R$ 810,00 e R$ 90,00)")
        self.assertContains(pagina, "Excluir o serviço e seus pagamentos")
        self.assertNotContains(pagina, "veículos")

    def test_com_pagamento_parcial_e_agendamento_estorna_tudo_e_os_totais_mudam(self):
        a = self.criar(status="concluido")
        self.receber(a, "100")
        inicio = timezone.now() + timedelta(days=1)
        Agendamento.objects.create(atendimento=a, inicio=inicio, fim=inicio + timedelta(hours=1))
        periodo = services.dash.periodos.Periodo("p", HOJE, HOJE)
        self.assertEqual(sum(r.valor for r in Recebimento.objects.validos()), D("100"))
        self.excluir(a)
        self.assertFalse(Recebimento.objects.filter(atendimento=a).exists())
        r = Recebimento.todos.get(atendimento=a)
        self.assertTrue(r.estornado and r.excluido)
        self.assertEqual(sum((x.valor for x in Recebimento.objects.validos().no_periodo(periodo.inicio, periodo.fim)), D(0)), D(0))
        self.assertFalse(Agendamento.objects.filter(atendimento=a).exists())
        self.assertEqual(Agendamento.todos.filter(atendimento=a).count(), 1)      # volta se restaurar
        self.assertFalse(Atendimento.objects.em_aberto().filter(pk=a.pk).exists())
        self.assertTrue(RegistroAuditoria.objects.filter(entidade="recebimento", objeto_id=r.pk, acao="excluido").exists())

    def test_clique_duplo_nao_duplica_estorno(self):
        a = self.criar()
        self.receber(a, "100")
        self.excluir(a)
        resposta = self.excluir(a)
        self.assertIn("já foi excluído", textos(resposta))
        r = Recebimento.todos.get()
        self.assertEqual(RegistroAuditoria.objects.filter(objeto_id=r.pk, acao="estornado").count(), 1)

    def test_sem_motivo_nada_muda(self):
        a = self.criar()
        self.receber(a, "100")
        resposta = self.excluir(a, motivo="")
        self.assertIn("Informe o motivo", textos(resposta))
        self.assertTrue(Atendimento.objects.filter(pk=a.pk).exists())
        self.assertFalse(Recebimento.objects.get().estornado)

    def test_mes_fechado_barra_tudo_com_o_mes_na_mensagem(self):
        antigo = HOJE.replace(day=1) - timedelta(days=1)
        a = self.criar()
        self.receber(a, "100", data=antigo)
        self.receber(a, "50")
        FechamentoMes.objects.create(mes=antigo.replace(day=1), fechado=True)
        resposta = self.excluir(a)
        self.assertContains(resposta, f"O mês de {antigo:%m/%Y} está fechado. Reabra o mês para excluir este pagamento.")
        self.assertTrue(Atendimento.objects.filter(pk=a.pk).exists())
        self.assertEqual(Recebimento.objects.validos().count(), 2)               # nada saiu pela metade

    def test_funcionario_nao_exclui_nem_restaura(self):
        a = self.criar()
        r = self.receber(a, "100")
        self.client.force_login(self.func)
        for nome, args in (("atendimento_excluir", [a.pk]), ("recebimento_excluir", [r.pk]), ("excluidos", [])):
            self.assertEqual(self.client.get(reverse(nome, args=args)).status_code, 403, nome)
            self.assertEqual(self.client.post(reverse(nome, args=args), {"motivo": "xxx"}).status_code in (403, 405), True)
        self.assertEqual(self.client.post(reverse("restaurar_excluido", args=["servico", a.pk])).status_code, 403)
        self.assertTrue(Atendimento.objects.filter(pk=a.pk).exists())

    def test_restaurar_traz_o_servico_de_volta_sem_os_pagamentos(self):
        a = self.criar()
        self.receber(a, "100")
        self.excluir(a)
        self.assertContains(self.client.get(reverse("excluidos")), "Lançado por engano")
        self.client.post(reverse("restaurar_excluido", args=["servico", a.pk]))
        a = Atendimento.objects.get(pk=a.pk)
        self.assertEqual((a.situacao_pagamento, a.valor_pago), ("pendente", D("0")))
        self.assertEqual(Recebimento.objects.count(), 0)

    def test_cliente_com_servico_excluido_diz_o_que_bloqueia(self):
        a = self.criar()
        self.excluir(a)
        resposta = self.client.post(reverse("cliente_excluir", args=[self.cliente.pk]))
        self.assertContains(resposta, "1 atendimento (excluído, guardado em Excluídos)")
        self.assertContains(resposta, "1 veículo")


class ExcluirPagamentoTest(BaseExclusaoTest):
    def situacao(self, a):
        a.refresh_from_db()
        return a.situacao_pagamento, a.valor_pago

    def test_recalcula_pago_parcial_e_a_receber(self):
        a = self.criar()                                       # R$ 250,00
        r1, r2 = self.receber(a, "150"), self.receber(a, "100")
        self.assertEqual(self.situacao(a), ("pago", D("250")))
        resposta = self.excluir_pagamento(r2)
        self.assertIn("excluído e estornado", textos(resposta))
        self.assertEqual(self.situacao(a), ("parcial", D("150")))
        self.excluir_pagamento(r1)
        self.assertEqual(self.situacao(a), ("pendente", D("0")))

    def test_clique_duplo_e_motivo_obrigatorio(self):
        r = self.receber(self.criar(), "100")
        self.assertIn("Informe o motivo", textos(self.excluir_pagamento(r, "")))
        self.excluir_pagamento(r)
        self.assertIn("já foi excluído", textos(self.excluir_pagamento(r)))
        self.assertIsNone(exclusao.excluir_recebimento(r, "de novo", self.admin))
        self.assertEqual(RegistroAuditoria.objects.filter(objeto_id=r.pk, acao="estornado").count(), 1)

    def test_mes_fechado(self):
        antigo = HOJE.replace(day=1) - timedelta(days=1)
        r = self.receber(self.criar(), "100", data=antigo)
        FechamentoMes.objects.create(mes=antigo.replace(day=1), fechado=True)
        resposta = self.excluir_pagamento(r)
        self.assertContains(resposta, f"O mês de {antigo:%m/%Y} está fechado")
        self.assertFalse(Recebimento.objects.get(pk=r.pk).estornado)
