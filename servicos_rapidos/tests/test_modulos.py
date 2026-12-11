"""Consultas e Vistoria Cautelar: o mesmo código para os dois módulos, testado nos dois."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.messages import get_messages
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from atendimentos.models import Atendimento
from atendimentos.tests.base import ACESSO_TOTAL, BaseAtendimentoTest
from cadastros.models import Veiculo
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO
from financeiro import regras as financeiro
from financeiro.models import FechamentoMes, Recebimento
from servicos.models import TipoServico

D = Decimal
Cat = TipoServico.Categoria


def textos(resposta):
    return " ".join(m.message for m in get_messages(resposta.wsgi_request))


class BaseModuloTest(BaseAtendimentoTest):
    slug = "consultas"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.consulta = TipoServico.objects.create(nome="Consulta completa", categoria=Cat.CONSULTA, valor_padrao="80.00")

    def setUp(self):
        self.servico = self.consulta if self.slug == "consultas" else self.vistoria
        self.preco = D("80.00") if self.slug == "consultas" else D("250.00")
        self.client.force_login(self.admin)

    def url(self, nome, *args):
        return reverse(f"{self.slug}_{nome}", args=args)

    def dados(self, **extra):
        self.client.get(self.url("novo"))                       # abre o formulário: gera o token de uso único
        token = self.client.session["servicos_rapidos_tokens"][-1]
        dados = {"placa": "abc-1d23", "cliente": self.cliente.pk, "data": timezone.localdate().isoformat(),
                 "servico": self.servico.pk, "pagamento": "a_receber", "token": token}
        dados.update(extra)
        return dados

    def registrar(self, **extra):
        return self.client.post(self.url("novo"), self.dados(**extra))

    def hoje(self, dias=0):
        return timezone.localdate() + timedelta(days=dias)


class ComportamentoDosModulosTest:
    """Executado nos dois módulos (ver as subclasses abaixo)."""

    def test_valor_vem_do_servico_e_a_placa_e_normalizada(self):
        r = self.registrar(pagamento="a_receber")
        self.assertEqual(r.status_code, 302)
        a = Atendimento.objects.get()
        self.assertEqual((a.valor_cobrado, a.status, a.tipo_servico), (self.preco, "concluido", self.servico))
        self.assertEqual(a.veiculo.placa, "ABC1D23")                       # Mercosul, sem hífen e em maiúsculas
        self.assertEqual(Veiculo.objects.get(placa="ABC1D23").marca, "")                  # cadastro rápido: marca e modelo opcionais

    def test_placa_invalida_mostra_erro_e_nao_grava(self):
        r = self.registrar(placa="12")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Placa inválida")
        self.assertEqual(Atendimento.objects.count(), 0)

    def test_pago_cria_o_recebimento_uma_vez_e_aparece_no_financeiro(self):
        r = self.registrar(pagamento="pago", forma="pix", data_recebimento=self.hoje().isoformat())
        self.assertEqual(r.status_code, 302)
        a = Atendimento.objects.get()
        (rec,) = Recebimento.objects.all()
        self.assertEqual((rec.atendimento, rec.valor, rec.forma, rec.data), (a, self.preco, "pix", self.hoje()))
        self.assertEqual((a.situacao_pagamento, a.valor_pago), ("pago", self.preco))
        self.assertContains(self.client.get(reverse("recebimento_lista")), "Pix")

    def test_pago_exige_a_forma_de_pagamento(self):
        r = self.registrar(pagamento="pago", forma="")
        self.assertContains(r, "Informe a forma de pagamento")
        self.assertEqual((Atendimento.objects.count(), Recebimento.objects.count()), (0, 0))

    def test_a_receber_nao_cria_recebimento_e_guarda_a_previsao(self):
        previsao = self.hoje(20)
        self.registrar(pagamento="a_receber", previsao_pagamento=previsao.isoformat())
        a = Atendimento.objects.get()
        self.assertEqual((Recebimento.objects.count(), a.situacao_pagamento, a.valor_em_aberto, a.previsao_pagamento),
                         (0, "pendente", self.preco, previsao))

    def test_pagamento_e_obrigatorio_escolher(self):
        r = self.registrar(pagamento="")
        self.assertContains(r, "Escolha Pago ou A Receber")
        self.assertEqual(Atendimento.objects.count(), 0)

    def test_registrar_recebimento_depois(self):
        self.registrar(pagamento="a_receber")
        a = Atendimento.objects.get()
        r = self.client.post(self.url("receber", a.pk), {"valor": str(self.preco), "forma": "dinheiro"})
        self.assertEqual(r.status_code, 302)
        a.refresh_from_db()
        self.assertEqual((a.situacao_pagamento, Recebimento.objects.count()), ("pago", 1))
        self.assertContains(self.client.get(self.url("lista")), "Pago")

    def test_registrar_recebimento_de_outro_modulo_da_404(self):
        outro = self.criar(tipo_servico=self.limpeza, status="concluido")        # categoria que não é deste módulo
        r = self.client.post(self.url("receber", outro.pk), {"valor": "10", "forma": "pix"})
        self.assertEqual(r.status_code, 404)

    def test_mes_fechado_barra_o_pago_e_nao_deixa_o_servico_pela_metade(self):
        FechamentoMes.objects.create(mes=self.hoje().replace(day=1), fechado=True)
        r = self.registrar(pagamento="pago", forma="pix", data_recebimento=self.hoje().isoformat())
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "fechado")
        self.assertEqual((Atendimento.objects.count(), Recebimento.objects.count()), (0, 0))     # tudo ou nada

    def test_duplo_clique_nao_duplica(self):
        dados = self.dados(pagamento="pago", forma="pix")
        self.assertEqual(self.client.post(self.url("novo"), dados).status_code, 302)
        r = self.client.post(self.url("novo"), dados)                                        # segundo envio, mesmo token
        self.assertEqual(r.status_code, 302)
        self.assertIn("já foi enviado", textos(r))
        self.assertEqual((Atendimento.objects.count(), Recebimento.objects.count()), (1, 1))

    def test_so_o_administrador_altera_o_valor(self):
        self.registrar(valor="1.00")
        self.assertEqual(Atendimento.objects.get().valor_cobrado, D("1.00"))                  # admin: vale o digitado
        Atendimento.objects.all().delete()
        with override_settings(ACESSO_POR_PERFIL=self.mapa_liberado()):
            self.client.force_login(self.func)
            self.registrar(valor="1.00", placa="DEF4G56")
            self.assertEqual(Atendimento.objects.get().valor_cobrado, self.preco)             # funcionário: ignorado

    def test_filtros_da_lista(self):
        self.registrar(pagamento="a_receber")
        self.registrar(pagamento="pago", forma="pix", placa="XYZ9876", cliente=self.outro_cliente.pk)
        lista = lambda **f: self.client.get(self.url("lista"), f)
        self.assertEqual(len(lista().context["object_list"]), 2)
        self.assertEqual(len(lista(pagamento="a_receber").context["object_list"]), 1)
        self.assertEqual(len(lista(pagamento="pago").context["object_list"]), 1)
        self.assertEqual(len(lista(q="xyz-9876").context["object_list"]), 1)
        self.assertEqual(len(lista(q=self.cliente.nome).context["object_list"]), 1)
        self.assertEqual(len(lista(cliente=self.outro_cliente.pk).context["object_list"]), 1)
        self.assertEqual(len(lista(de=self.hoje(1).isoformat()).context["object_list"]), 0)

    def test_receber_tudo_deste_cliente_quita_so_este_modulo(self):
        self.registrar(pagamento="a_receber")
        self.registrar(pagamento="a_receber", placa="DEF4G56")
        outro_modulo = self.criar(tipo_servico=self.limpeza, status="concluido")             # não é deste módulo: fica aberto
        r = self.client.post(self.url("receber_tudo", self.cliente.pk), {"forma": "pix"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Recebimento.objects.count(), 2)
        outro_modulo.refresh_from_db()
        self.assertEqual(outro_modulo.situacao_pagamento, "pendente")
        self.assertIn("2 serviço(s) quitado(s)", textos(r))
        r = self.client.post(self.url("receber_tudo", self.cliente.pk), {"forma": "pix"})     # de novo: nada a receber
        self.assertEqual(Recebimento.objects.count(), 2)
        self.assertIn("nada a receber", textos(r))

    def test_receber_tudo_respeita_mes_fechado_e_nao_deixa_pela_metade(self):
        self.registrar(pagamento="a_receber")
        FechamentoMes.objects.create(mes=self.hoje().replace(day=1), fechado=True)
        self.client.post(self.url("receber_tudo", self.cliente.pk), {"forma": "pix"})
        self.assertEqual(Recebimento.objects.count(), 0)

    def mapa_liberado(self):
        return {ADMINISTRADOR: "todos", FUNCIONARIO: ACESSO_TOTAL[FUNCIONARIO] + (self.slug,)}


class ConsultasTest(ComportamentoDosModulosTest, BaseModuloTest):
    slug = "consultas"


class VistoriaCautelarTest(ComportamentoDosModulosTest, BaseModuloTest):
    slug = "vistoria_cautelar"


class AcessoDosNovosModulosTest(BaseAtendimentoTest):
    """Por padrão só o Administrador; liberar ao Funcionário é uma linha na central de acesso."""

    def test_funcionario_nao_entra_por_padrao_e_o_menu_nao_mostra(self):
        from contas.permissoes import ACESSO_POR_PERFIL
        with override_settings(ACESSO_POR_PERFIL=ACESSO_POR_PERFIL):
            self.client.force_login(self.func)
            for slug in ("consultas", "vistoria_cautelar"):
                self.assertEqual(self.client.get(reverse(f"{slug}_lista")).status_code, 403)
                self.assertEqual(self.client.get(reverse(f"{slug}_novo")).status_code, 403)
                self.assertEqual(self.client.post(reverse(f"{slug}_receber", args=[1]), {}).status_code, 403)
            self.assertNotContains(self.client.get(reverse("vip_lista")), "Vistoria Cautelar")

    def test_administrador_ve_no_menu_e_abre(self):
        self.client.force_login(self.admin)
        pagina = self.client.get(reverse("consultas_lista"))
        self.assertContains(pagina, "Vistoria Cautelar")
        self.assertContains(pagina, ">Todas<")
        self.assertContains(self.client.get(reverse("vistoria_cautelar_lista")), ">Novo<")

    def test_liberar_uma_linha_basta_para_o_funcionario(self):
        mapa = {ADMINISTRADOR: "todos", FUNCIONARIO: ("clientes", "consultas")}
        with override_settings(ACESSO_POR_PERFIL=mapa):
            self.client.force_login(self.func)
            self.assertEqual(self.client.get(reverse("consultas_lista")).status_code, 200)
            self.assertEqual(self.client.get(reverse("vistoria_cautelar_lista")).status_code, 403)

    def test_novos_modulos_estao_na_central_de_acesso(self):
        from contas import acesso
        self.assertEqual(acesso.modulo_da_url("/consultas/novo/"), "consultas")
        self.assertEqual(acesso.modulo_da_url("/vistoria-cautelar/"), "vistoria_cautelar")


class ServicosFinalizadosNoFinanceiroTest(BaseModuloTest):
    """Item 6: todo serviço finalizado aparece no Financeiro (pago = recebimento; não pago = conta a receber)."""

    def a_receber_ids(self):
        from financeiro import services
        return set(services.a_receber_base().values_list("pk", flat=True))

    def test_consulta_e_vistoria_a_receber_estao_em_contas_a_receber(self):
        for slug, servico in (("consultas", self.consulta), ("vistoria_cautelar", self.vistoria)):
            self.slug, self.servico = slug, servico
            self.registrar(pagamento="a_receber", placa="AAA1B23" if slug == "consultas" else "BBB2C34")
        self.assertEqual(self.a_receber_ids(), set(Atendimento.objects.values_list("pk", flat=True)))
        self.assertContains(self.client.get(reverse("contas_receber")), "Consulta completa")


class CicloNosModulosTest(BaseModuloTest):
    """Consultas e Vistoria Cautelar usam o mesmo ciclo (concluir, pagar, desfazer) e só mexem nos próprios registros."""
    def test_pagar_desfazer_e_reabrir_no_modulo(self):
        a = self.criar(tipo_servico=self.servico, status="concluido", valor_cobrado=self.preco)
        self.client.post(self.url("pagar", a.pk), {"forma": "pix"})
        self.client.post(self.url("pagar", a.pk), {"forma": "pix"})
        self.assertEqual(Recebimento.objects.filter(atendimento=a, estornado_em__isnull=True).count(), 1)
        self.client.post(self.url("desfazer_pagamento", a.pk), {"motivo": "engano"})
        a.refresh_from_db()
        self.assertEqual(a.situacao_pagamento, "pendente")
        self.client.post(self.url("reabrir_servico", a.pk))
        a.refresh_from_db()
        self.assertEqual(a.status, "em_andamento")
        self.client.post(self.url("concluir", a.pk))
        a.refresh_from_db()
        self.assertEqual(a.status, "concluido")

    def test_nao_age_em_servico_de_outro_modulo(self):
        outro = self.criar(tipo_servico=self.limpeza, status="concluido")
        self.assertEqual(self.client.post(self.url("pagar", outro.pk), {"forma": "pix"}).status_code, 404)

    def test_filtros_de_situacao_e_pagamento(self):
        a = self.criar(tipo_servico=self.servico, status="concluido", valor_cobrado=self.preco)
        b = self.criar(tipo_servico=self.servico, status="em_andamento", valor_cobrado=self.preco, veiculo=self.veiculo_outro, cliente=self.outro_cliente)
        self.client.post(self.url("pagar", a.pk), {"forma": "pix"})
        lista = self.client.get(self.url("lista") + "?situacao=andamento").content.decode()
        self.assertIn(b.veiculo.placa, lista)
        self.assertNotIn(a.veiculo.placa, lista)
        lista = self.client.get(self.url("lista") + "?pagamento=pago").content.decode()
        self.assertIn(a.veiculo.placa, lista)
        self.assertNotIn(b.veiculo.placa, lista)
