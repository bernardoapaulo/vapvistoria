"""
Repasse dos pequenos reparos: só 20% (percentual da configuração) é receita da VAP; o resto é de uma empresa terceirizada.
Cobre a divisão com arredondamento, o histórico (snapshot), o atendimento misto, idempotência, caixa sem contar duas
vezes, mês fechado, dashboard, aba Repasse Serviços (lista, filtros, exportação, rota antiga), permissões e o comando
de correção dos dados antigos.
"""
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from atendimentos.models import Atendimento
from atendimentos.tests.base import BaseAtendimentoTest
from dashboard import periodos, services as dash
from financeiro import regras, repasse, services
from financeiro.models import ConfiguracaoRepasse, FechamentoMes, Recebimento, RepasseRecebimento
from servicos.models import TipoServico
from vip_preparacao.tests.base import BaseVipTest

D = Decimal


def textos(resposta):
    return " ".join(m.message for m in get_messages(resposta.wsgi_request))


class BaseRepasseTest(BaseAtendimentoTest):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.reparo = TipoServico.objects.create(
            nome="Reparo de farol", categoria=TipoServico.Categoria.REPAROS, valor_padrao="250.00")

    def setUp(self):
        self.hoje = timezone.localdate()
        self.periodo_mes = periodos.calcular(periodos.ESTE_MES)

    def reparo_concluido(self, valor="250.00", **extra):
        return self.criar(tipo_servico=self.reparo, status="concluido", valor_cobrado=D(valor),
                          data_atendimento=extra.pop("data_atendimento", self.hoje), **extra)

    def parcela_de(self, recebimento):
        return RepasseRecebimento.objects.get(recebimento=recebimento)


class DivisaoTest(BaseRepasseTest):
    def test_padrao_20_80_e_soma_sempre_bate_com_centavos_quebrados(self):
        for valor in ("250.00", "0.01", "0.03", "33.33", "99.99", "100.01", "1234.56", "0.05", "7.77"):
            vap, rep = repasse.dividir(D(valor), D("20.00"))
            self.assertEqual(vap + rep, D(valor), valor)
            self.assertEqual(vap, vap.quantize(D("0.01")))
        self.assertEqual(repasse.dividir(D("250.00"), D("20.00")), (D("50.00"), D("200.00")))

    def test_arredondamento_meio_para_cima(self):
        self.assertEqual(repasse.dividir(D("0.03"), D("20.00")), (D("0.01"), D("0.02")))     # 0,006 -> 0,01
        self.assertEqual(repasse.dividir(D("0.02"), D("25.00")), (D("0.01"), D("0.01")))     # 0,005 -> 0,01
        self.assertEqual(repasse.dividir(D("99.99"), D("20.00")), (D("20.00"), D("79.99")))  # 19,998 -> 20,00

    def test_percentual_vem_da_configuracao_e_nao_do_codigo(self):
        ConfiguracaoRepasse.objects.update_or_create(pk=1, defaults={"percentual_vap": D("30.00")})
        self.assertEqual(repasse.dividir(D("100.00")), (D("30.00"), D("70.00")))


class RecebimentoDeReparoTest(BaseRepasseTest):
    def test_pago_cria_a_divisao_uma_vez_e_o_recebimento_guarda_o_dinheiro_todo(self):
        a = self.reparo_concluido()
        r = self.receber(a)
        self.assertEqual(r.valor, D("250.00"))                          # dinheiro que entrou: 100%
        p = self.parcela_de(r)
        self.assertEqual((p.percentual_vap, p.valor_vap, p.valor_repasse), (D("20.00"), D("50.00"), D("200.00")))
        repasse.criar_parcela(r)
        repasse.criar_parcela(r)                                        # idempotente: nenhuma divisão duplicada
        self.assertEqual(RepasseRecebimento.objects.count(), 1)

    def test_outros_servicos_continuam_100_por_cento_vap(self):
        a = self.criar(status="concluido")                              # vistoria
        r = self.receber(a)
        self.assertFalse(RepasseRecebimento.objects.filter(recebimento=r).exists())
        self.assertEqual(services.total_recebido(self.periodo_mes), D("250.00"))

    def test_pagamento_em_partes_divide_cada_recebimento(self):
        a = self.reparo_concluido("99.99")
        r1 = self.receber(a, "33.33")
        r2 = self.receber(a, "66.66")
        p1, p2 = self.parcela_de(r1), self.parcela_de(r2)
        self.assertEqual((p1.valor_vap, p1.valor_repasse), (D("6.67"), D("26.66")))
        self.assertEqual((p2.valor_vap, p2.valor_repasse), (D("13.33"), D("53.33")))
        self.assertEqual(p1.valor_vap + p2.valor_vap + p1.valor_repasse + p2.valor_repasse, D("99.99"))

    def test_mudar_o_percentual_nao_altera_o_historico(self):
        r = self.receber(self.reparo_concluido())
        ConfiguracaoRepasse.objects.update_or_create(pk=1, defaults={"percentual_vap": D("50.00")})
        p = self.parcela_de(r)
        self.assertEqual((p.percentual_vap, p.valor_vap, p.valor_repasse), (D("20.00"), D("50.00"), D("200.00")))
        novo = self.receber(self.reparo_concluido("100.00", veiculo=self.veiculo_outro, cliente=self.outro_cliente))
        self.assertEqual(self.parcela_de(novo).valor_vap, D("50.00"))     # o novo usa 50%
        self.assertEqual(self.parcela_de(r).valor_vap, D("50.00"))        # o antigo continua com os 20% de 250

    def test_a_receber_nao_entra_na_receita(self):
        self.reparo_concluido()                                           # concluído e não pago
        self.assertEqual(services.total_recebido(self.periodo_mes), D("0.00"))
        self.assertEqual(repasse.total_a_repassar(), D("0.00"))

    def test_receita_so_20_por_cento_nos_relatorios(self):
        self.receber(self.reparo_concluido())
        self.receber(self.criar(status="concluido", tipo_servico=self.limpeza, valor_cobrado=D("100.00"), veiculo=self.veiculo_outro, cliente=self.outro_cliente))
        self.assertEqual(services.total_recebido(self.periodo_mes), D("150.00"))        # 50 + 100
        self.assertEqual(services.total_de_terceiros(self.periodo_mes), D("200.00"))
        por_categoria = services.receita_por_categoria(self.periodo_mes)
        self.assertEqual((por_categoria["pequenos_reparos"], por_categoria["limpeza"]), (D("50.00"), D("100.00")))
        serie = services.serie_mensal(1)
        self.assertEqual(serie["entradas"][-1], D("150.00"))
        self.assertEqual(services.resultado_do_periodo(self.periodo_mes)["resultado"], D("150.00"))
        r = services.relatorio_mensal(self.hoje.year, self.hoje.month)
        self.assertEqual(r["recebido"], D("150.00"))

    def test_editar_recebimento_recalcula_com_o_percentual_guardado(self):
        r = self.receber(self.reparo_concluido(), "100.00")
        ConfiguracaoRepasse.objects.update_or_create(pk=1, defaults={"percentual_vap": D("50.00")})
        regras.editar_recebimento(r, D("150.00"), r.data, "pix", "", self.admin)
        p = self.parcela_de(r)
        self.assertEqual((p.percentual_vap, p.valor_vap, p.valor_repasse), (D("20.00"), D("30.00"), D("120.00")))

    def test_estornar_recebimento_tira_da_receita_e_do_a_repassar(self):
        r = self.receber(self.reparo_concluido())
        regras.estornar_recebimento(r, "lançado errado", self.admin)
        self.assertEqual(services.total_recebido(self.periodo_mes), D("0.00"))
        self.assertEqual(repasse.total_a_repassar(), D("0.00"))
        self.assertEqual(services.total_de_terceiros(self.periodo_mes), D("0.00"))


class AtendimentoMistoTest(BaseVipTest):
    def test_so_o_item_de_pequenos_reparos_e_dividido_e_a_limpeza_fica_100_vap(self):
        reparo = TipoServico.objects.create(nome="Reparo", categoria=TipoServico.Categoria.REPAROS, valor_padrao="250.00")
        r = self.registro(itens=[(reparo, D("250.00")), (self.polimento, D("80.00"))])
        self.concluir(r, forma="pix")
        self.assertEqual(Atendimento.objects.count(), 2)
        self.assertEqual(Recebimento.objects.count(), 2)
        (parcela,) = RepasseRecebimento.objects.all()
        self.assertEqual(parcela.recebimento.atendimento.tipo_servico, reparo)
        self.assertEqual((parcela.valor_vap, parcela.valor_repasse), (D("50.00"), D("200.00")))
        periodo = periodos.calcular(periodos.ESTE_MES)
        self.assertEqual(services.total_recebido(periodo), D("130.00"))        # 50 do reparo + 80 da limpeza/polimento


class CaixaSemContarDuasVezesTest(BaseRepasseTest):
    def test_repassar_vira_saida_no_caixa_e_nao_duplica_nem_vira_despesa(self):
        r = self.receber(self.reparo_concluido())
        p = self.parcela_de(r)
        self.assertEqual(repasse.total_a_repassar(), D("200.00"))
        quantidade, total = repasse.repassar([p.pk], self.hoje, "pix", self.admin)
        self.assertEqual((quantidade, total), (1, D("200.00")))
        p.refresh_from_db()
        self.assertEqual((p.repassado_em, p.forma_repasse, p.repassado_por), (self.hoje, "pix", self.admin))
        fluxo = services.fluxo_de_caixa(self.periodo_mes)
        self.assertEqual((fluxo["total_entradas"], fluxo["total_saidas"], fluxo["saldo"]),
                         (D("250.00"), D("200.00"), D("50.00")))               # caixa real
        self.assertEqual(fluxo["total_repasses"], D("200.00"))
        resultado = services.resultado_do_periodo(self.periodo_mes)
        self.assertEqual((resultado["recebido"], resultado["pago"], resultado["resultado"]),
                         (D("50.00"), D("0.00"), D("50.00")))                   # receita 50; repasse não é despesa
        self.assertEqual(repasse.total_a_repassar(), D("0.00"))
        from financeiro.models import Despesa
        self.assertEqual(Despesa.objects.count(), 0)

    def test_repassar_duas_vezes_nao_duplica_a_saida(self):
        p = self.parcela_de(self.receber(self.reparo_concluido()))
        repasse.repassar([p.pk], self.hoje, "pix", self.admin)
        with self.assertRaises(ValidationError):
            repasse.repassar([p.pk], self.hoje, "pix", self.admin)
        self.assertEqual(services.fluxo_de_caixa(self.periodo_mes)["total_repasses"], D("200.00"))

    def test_repasse_em_lote_e_estorno_do_repasse(self):
        ps = [self.parcela_de(self.receber(self.reparo_concluido(v, veiculo=self.veiculo_outro, cliente=self.outro_cliente)))
              for v in ("100.00", "99.99")]
        quantidade, total = repasse.repassar([p.pk for p in ps], self.hoje, "dinheiro", self.admin)
        self.assertEqual((quantidade, total), (2, D("80.00") + D("79.99")))
        with self.assertRaisesMessage(ValidationError, "motivo"):
            repasse.estornar_repasse(ps[0], "", self.admin)
        repasse.estornar_repasse(ps[0], "valor errado", self.admin)
        ps[0].refresh_from_db()
        self.assertIsNone(ps[0].repassado_em)
        self.assertEqual(repasse.total_a_repassar(), D("80.00"))

    def test_data_futura_ou_anterior_ao_recebimento_ou_forma_invalida(self):
        p = self.parcela_de(self.receber(self.reparo_concluido()))
        with self.assertRaisesMessage(ValidationError, "futuro"):
            repasse.repassar([p.pk], self.hoje + timedelta(days=1), "pix", self.admin)
        with self.assertRaisesMessage(ValidationError, "forma de pagamento"):
            repasse.repassar([p.pk], self.hoje, "", self.admin)

    def test_mes_fechado_bloqueia_repasse_estorno_edicao_e_estorno_do_recebimento(self):
        r = self.receber(self.reparo_concluido())
        p = self.parcela_de(r)
        repasse.repassar([p.pk], self.hoje, "pix", self.admin)
        # repasse pago: não deixa estornar nem mudar o valor do recebimento sem estornar o repasse antes
        with self.assertRaisesMessage(ValidationError, "Estorne o repasse"):
            regras.estornar_recebimento(r, "motivo", self.admin)
        with self.assertRaisesMessage(ValidationError, "Estorne o repasse"):
            regras.editar_recebimento(r, D("200.00"), r.data, "pix", "", self.admin)
        FechamentoMes.objects.create(mes=self.hoje.replace(day=1), fechado=True)
        with self.assertRaisesMessage(ValidationError, "fechado"):
            repasse.estornar_repasse(p, "motivo", self.admin)
        outro = self.parcela_de(self.receber(self.reparo_concluido(veiculo=self.veiculo_outro, cliente=self.outro_cliente), data=self.hoje - timedelta(days=400)))
        with self.assertRaises(ValidationError):
            repasse.repassar([outro.pk], self.hoje, "pix", self.admin)


class DashboardTest(BaseRepasseTest):
    def test_dashboard_so_conta_a_parte_da_vap_dos_pequenos_reparos(self):
        self.reparo_concluido()                                           # 250 -> 50
        self.criar(status="concluido", tipo_servico=self.limpeza, valor_cobrado=D("100.00"),
                   veiculo=self.veiculo_outro, cliente=self.outro_cliente)
        f = dash.Filtros(periodos.calcular(periodos.ESTE_MES))
        self.assertEqual(dash.faturamento(f)["faturamento"], D("150.00"))
        self.assertEqual(dash.faturamento_por_categoria(f)["pequenos_reparos"], D("50.00"))
        self.assertEqual(dash.faturamento_mensal(f)["total"][-1], D("150.00"))
        self.assertEqual(dash.ranking_servicos(f, com_valores=True)[0]["faturamento"], D("100.00"))
        diretas = {l["nome"]: l["receita"] for l in services.margem_por_servico(f.periodo)}
        self.assertEqual(diretas["Reparo de farol"], D("50.00"))
        self.assertEqual(dash.a_receber(f), D("350.00"))                  # o que o cliente deve continua 100%

    def test_dashboard_na_tela_e_financeiro_mostram_a_receita_da_vap(self):
        self.receber(self.reparo_concluido())
        self.client.force_login(self.admin)
        resposta = self.client.get(reverse("financeiro"))
        self.assertContains(resposta, "Receita (VAP)")
        self.assertContains(resposta, "R$ 50,00")
        self.assertContains(resposta, "A repassar (terceiros)")
        self.assertContains(resposta, "R$ 200,00")
        self.assertContains(self.client.get(reverse("dashboard")), "R$ 50,00")


class RepassesAPagarTelaTest(BaseRepasseTest):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.parcela = self.parcela_de(self.receber(self.reparo_concluido()))

    def test_lista_mostra_a_repassar_e_o_botao_em_lote(self):
        resposta = self.client.get(reverse("repasses_a_pagar"))
        self.assertContains(resposta, "A repassar")
        self.assertContains(resposta, "R$ 200,00")
        self.assertContains(resposta, "Marcar selecionados como repassados")

    def test_marcar_como_repassado_pela_tela_e_estornar(self):
        resposta = self.client.post(reverse("repasse_repassar"), {"ids": [self.parcela.pk], "data": self.hoje.isoformat(), "forma": "pix"})
        self.assertEqual(resposta.status_code, 302)
        self.assertIn("1 repasse(s) registrado(s)", textos(resposta))
        self.parcela.refresh_from_db()
        self.assertTrue(self.parcela.repassado)
        pagina = self.client.get(reverse("repasses_a_pagar"), {"situacao": "repassado"})
        self.assertContains(pagina, "Repassado em")
        r = self.client.post(reverse("repasse_estornar", args=[self.parcela.pk]), {"motivo": "pago errado"})
        self.assertEqual(r.status_code, 302)
        self.parcela.refresh_from_db()
        self.assertFalse(self.parcela.repassado)

    def test_sem_selecao_ou_forma_mostra_erro_e_nao_grava(self):
        r = self.client.post(reverse("repasse_repassar"), {"data": self.hoje.isoformat(), "forma": "pix"})
        self.assertIn("Marque ao menos um repasse", textos(r))
        r = self.client.post(reverse("repasse_repassar"), {"ids": [self.parcela.pk], "data": self.hoje.isoformat(), "forma": ""})
        self.assertIn("forma de pagamento", textos(r))
        self.parcela.refresh_from_db()
        self.assertFalse(self.parcela.repassado)

    def test_funcionario_nao_acessa_nem_repassa(self):
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(reverse("repasses_a_pagar")).status_code, 403)
        self.assertEqual(self.client.post(reverse("repasse_repassar"), {"ids": [self.parcela.pk], "data": self.hoje.isoformat(), "forma": "pix"}).status_code, 403)
        self.parcela.refresh_from_db()
        self.assertFalse(self.parcela.repassado)

    def test_fluxo_de_caixa_na_tela_mostra_repasses(self):
        repasse.repassar([self.parcela.pk], self.hoje, "pix", self.admin)
        self.assertContains(self.client.get(reverse("fluxo_caixa")), "Dos quais repasses")

    def test_pagina_inicial_do_administrador_mostra_a_repassar(self):
        self.assertContains(self.client.get(reverse("inicio")), "A Repassar (terceiros)")
        self.client.force_login(self.func)
        self.assertNotContains(self.client.get(reverse("inicio")), "A Repassar")


class AbaRepasseServicosTest(BaseRepasseTest):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.pago = self.reparo_concluido("250.00")
        self.receber(self.pago)
        self.aberto = self.reparo_concluido("99.99", veiculo=self.veiculo_outro, cliente=self.outro_cliente,
                                            data_atendimento=self.hoje - timedelta(days=40))
        self.criar(tipo_servico=self.limpeza, status="concluido")        # não é pequeno reparo: fora da lista
        self.criar(tipo_servico=self.reparo, status="solicitado")        # não concluído: fora da lista

    def test_lista_so_pequenos_reparos_concluidos_com_as_colunas_e_totais(self):
        resposta = self.client.get(reverse("repasse_lista"))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(len(resposta.context["object_list"]), 2)
        for texto in ("Data", "Serviço", "Recebido", "VAP (20%)", "A repassar (80%)", "1 serviço"):
            self.assertContains(resposta, texto)
        self.assertContains(resposta, "ABC1234")
        self.assertContains(resposta, "Fiat Uno")
        self.assertEqual(resposta.context["totais"], {"recebido": D("250.00"), "vap": D("70.00"), "a_repassar": D("279.99")})
        self.assertContains(resposta, "A repassar")
        self.assertContains(resposta, "Aguardando pagamento")
        self.assertContains(resposta, "A Receber")                       # situação em texto, não só cor

    def test_filtros_busca_mes_pagamento_repasse_e_ordenacao(self):
        lista = lambda **f: [a.pk for g in self.client.get(reverse("repasse_lista"), f).context["object_list"] for a in g.servicos]
        self.assertEqual(lista(q="xyz-9876"), [self.aberto.pk])
        self.assertEqual(lista(q="uno"), [self.pago.pk])
        self.assertEqual(lista(q="João"), [self.aberto.pk])
        self.assertEqual(lista(mes=f"{self.hoje:%Y-%m}"), [self.pago.pk])
        self.assertEqual(lista(pagamento="pago"), [self.pago.pk])
        self.assertEqual(lista(pagamento="a_receber"), [self.aberto.pk])
        self.assertEqual(lista(repasse="a_repassar"), [self.pago.pk])
        self.assertEqual(lista(repasse="aguardando"), [self.aberto.pk])
        self.assertEqual(lista(ordem="data_desc"), [self.pago.pk, self.aberto.pk])
        self.assertEqual(lista(grupos="placa"), [self.pago.pk, self.aberto.pk])      # ABC1234 antes de XYZ9876
        self.assertEqual(lista(mes="lixo"), lista())                      # filtro inválido não quebra a tela

    def test_situacao_do_repasse_muda_quando_e_repassado(self):
        repasse.repassar([self.parcela_de(self.pago.recebimentos.get()).pk], self.hoje, "pix", self.admin)
        self.assertEqual([a.pk for g in self.client.get(reverse("repasse_lista"), {"repasse": "repassado"}).context["object_list"] for a in g.servicos], [self.pago.pk])
        self.assertContains(self.client.get(reverse("repasse_lista")), "Repassado")

    def test_csv_e_pdf_do_filtro_sem_dados_do_cliente(self):
        csv = self.client.get(reverse("repasse_csv"), {"mes": f"{self.hoje:%Y-%m}"})
        corpo = csv.content.decode("utf-8-sig")
        self.assertEqual(csv.status_code, 200)
        self.assertIn("Placa;Data;Serviço;Valor recebido (R$);Valor VAP (R$);Total a repassar (R$)", corpo)
        self.assertIn("ABC1234", corpo)
        self.assertIn("250,00;50,00;200,00", corpo)
        self.assertNotIn("XYZ9876", corpo)                                # filtro respeitado
        for pessoal in ("Maria", "João", "Teste"):
            self.assertNotIn(pessoal, corpo)
        pdf = self.client.get(reverse("repasse_pdf"))
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertEqual(pdf["Content-Type"], "application/pdf")

    def test_funcionario_nao_tem_acesso_a_nada_da_aba(self):
        self.client.force_login(self.func)
        for nome in ("repasse_lista", "repasse_csv", "repasse_pdf", "repasse_configuracao"):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 403, nome)
        self.assertEqual(self.client.get("/repasse-servicos/").status_code, 403)

    def test_funcionario_com_modulo_liberado_continua_sem_a_permissao(self):
        from contas.permissoes import ADMINISTRADOR, FUNCIONARIO
        with self.settings(ACESSO_POR_PERFIL={ADMINISTRADOR: "todos", FUNCIONARIO: ("clientes", "repasse")}):
            self.client.force_login(self.func)
            self.assertEqual(self.client.get(reverse("repasse_lista")).status_code, 403)
            self.assertEqual(self.client.get(reverse("repasse_csv")).status_code, 403)

    def test_menu_mostra_repasse_servicos_e_nao_mais_veiculos(self):
        pagina = self.client.get(reverse("repasse_lista"))
        self.assertContains(pagina, "Repasse Serviços")
        self.assertNotContains(pagina, '<span class="menu__rotulo">Veículos</span>', html=False)
        self.client.force_login(self.func)
        self.assertNotContains(self.client.get(reverse("vip_lista")), "Repasse Serviços")

    def test_rota_antiga_redireciona_e_o_cadastro_de_veiculos_continua(self):
        antigo = self.client.get("/veiculos/")
        self.assertEqual(antigo.status_code, 301)
        self.assertEqual(antigo["Location"], reverse("repasse_lista"))
        self.assertEqual(self.client.get("/veiculos/", follow=True).status_code, 200)
        cadastrados = self.client.get(reverse("veiculo_lista"))
        self.assertEqual(cadastrados.status_code, 200)
        self.assertContains(cadastrados, "Veículos cadastrados")
        self.assertEqual(self.client.get(reverse("veiculo_detalhe", args=[self.veiculo.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("veiculo_novo")).status_code, 200)
        self.assertContains(self.client.get(reverse("cliente_lista")), "Veículos cadastrados")

    def test_configuracao_so_administrador_e_validacao(self):
        r = self.client.post(reverse("repasse_configuracao"), {"percentual_vap": "30", "empresa_nome": "Funilaria Exemplo"})
        self.assertEqual(r.status_code, 302)
        config = ConfiguracaoRepasse.obter()
        self.assertEqual((config.percentual_vap, config.empresa_nome, config.percentual_repasse), (D("30.00"), "Funilaria Exemplo", D("70.00")))
        ruim = self.client.post(reverse("repasse_configuracao"), {"percentual_vap": "120", "empresa_nome": ""})
        self.assertEqual(ruim.status_code, 200)
        self.assertContains(ruim, "campo__erro")
        self.assertEqual(ConfiguracaoRepasse.obter().percentual_vap, D("30.00"))
        self.assertContains(self.client.get(reverse("repasse_lista")), "Funilaria Exemplo")


class CorrecaoDosDadosAntigosTest(BaseRepasseTest):
    def saida(self, *args):
        buffer = StringIO()
        call_command("corrigir_repasse_pequenos_reparos", *args, stdout=buffer)
        return buffer.getvalue()

    def recebimento_antigo(self, dias_atras=0, valor="250.00"):
        """Como era antes: recebimento de pequeno reparo sem divisão (100% receita)."""
        a = self.reparo_concluido(valor)
        r = self.receber(a, data=self.hoje - timedelta(days=dias_atras))
        RepasseRecebimento.objects.filter(recebimento=r).delete()
        return r

    def test_simula_por_padrao_e_nao_altera_nada(self):
        r = self.recebimento_antigo()
        texto = self.saida()
        self.assertIn("SIMULAÇÃO", texto)
        self.assertIn(f"#{r.pk}", texto)
        self.assertIn("R$ 50,00", texto)
        self.assertNotIn("Maria", texto)
        self.assertEqual(RepasseRecebimento.objects.count(), 0)
        self.assertEqual(services.total_recebido(self.periodo_mes), D("250.00"))

    def test_gravar_cria_a_divisao_sem_mexer_no_recebimento_e_e_idempotente(self):
        r = self.recebimento_antigo()
        self.assertIn("GRAVOU", self.saida("--gravar"))
        self.saida("--gravar")
        self.assertEqual(RepasseRecebimento.objects.count(), 1)
        r.refresh_from_db()
        self.assertEqual(r.valor, D("250.00"))
        self.assertEqual(services.total_recebido(self.periodo_mes), D("50.00"))

    def test_mes_fechado_nunca_e_gravado_so_mostrado(self):
        antigo = self.recebimento_antigo(dias_atras=400)
        FechamentoMes.objects.create(mes=antigo.data.replace(day=1), fechado=True)
        texto = self.saida("--gravar")
        self.assertIn("FECHADOS", texto)
        self.assertIn(f"#{antigo.pk}", texto)
        self.assertEqual(RepasseRecebimento.objects.count(), 0)

    def test_nada_a_corrigir(self):
        self.assertIn("nenhum recebimento", self.saida())


class RepasseAgrupadoPorPlacaTest(BaseRepasseTest):
    """Uma linha por placa (totais certos), PDF de uma e de várias placas, seleção, repasse em lote e permissões."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.a1 = self.reparo_concluido("250.00")                                           # ABC1234 (2 serviços)
        self.a2 = self.reparo_concluido("100.00")
        self.b1 = self.reparo_concluido("200.00", veiculo=self.veiculo_outro, cliente=self.outro_cliente)    # XYZ9876
        for a in (self.a1, self.b1):
            self.receber(a)

    def grupos(self, **f):
        return self.client.get(reverse("repasse_lista"), f).context["object_list"]

    def test_totais_por_placa_conferem_com_a_tela_e_com_o_rodape(self):
        g = {x.placa: x for x in self.grupos()}
        self.assertEqual((g["ABC1234"].quantidade, g["ABC1234"].recebido, g["ABC1234"].vap, g["ABC1234"].a_repassar),
                         (2, D("250.00"), D("70.00"), D("280.00")))
        self.assertEqual((g["XYZ9876"].quantidade, g["XYZ9876"].vap, g["XYZ9876"].a_repassar), (1, D("40.00"), D("160.00")))
        self.assertEqual(self.client.get(reverse("repasse_lista")).context["totais"],
                         {"recebido": D("450.00"), "vap": D("110.00"), "a_repassar": D("440.00")})
        self.assertContains(self.client.get(reverse("repasse_lista")), "2 serviços")

    def test_250_vira_50_de_vap_e_200_de_repasse(self):
        self.assertEqual(self.parcela_de(self.a1.recebimentos.get()).valor_vap, D("50.00"))
        self.assertEqual(self.parcela_de(self.a1.recebimentos.get()).valor_repasse, D("200.00"))

    def _texto_pdf(self, resposta):
        from regravacoes.tests.base import texto_do_pdf
        return texto_do_pdf(resposta.content)

    def test_pdf_de_uma_placa_e_de_varias(self):
        um = self.client.post(reverse("repasse_pdf_selecionados"), {"placas": [self.veiculo.pk]})
        self.assertEqual((um.status_code, um["Content-Type"], um["Cache-Control"]), (200, "application/pdf", "no-store"))
        texto = self._texto_pdf(um)
        for esperado in ("Repasse de serviços", "ABC1234", "Resumo por placa", "Subtotal", "R$ 70,00", "R$ 280,00", "Página 1 de"):
            self.assertIn(esperado, texto)
        self.assertNotIn("XYZ9876", texto)
        varios = self._texto_pdf(self.client.post(reverse("repasse_pdf_selecionados"), {"placas": [self.veiculo.pk, self.veiculo_outro.pk]}))
        self.assertIn("XYZ9876", varios)
        self.assertIn("R$ 110,00", varios)                       # total geral VAP = soma das duas placas
        for pessoal in ("Maria", "João"):
            self.assertNotIn(pessoal, varios)                    # nenhum dado do cliente

    def test_pdf_do_filtro_atual_respeita_o_filtro(self):
        r = self.client.get(reverse("repasse_pdf"), {"q": "xyz"})
        self.assertEqual(r.status_code, 200)
        texto = self._texto_pdf(r)
        self.assertIn("XYZ9876", texto)
        self.assertNotIn("ABC1234", texto)

    def test_validacao_no_servidor(self):
        url = reverse("repasse_pdf_selecionados")
        self.assertEqual(self.client.post(url, {"placas": ["999999"]}, follow=True).redirect_chain[-1][0], reverse("repasse_lista"))
        self.assertIn("Nenhuma das placas", textos(self.client.post(url, {"placas": ["999999"]}, follow=True)))
        self.assertIn("Selecione ao menos", textos(self.client.post(url, {}, follow=True)))
        muitas = [str(i) for i in range(1, 200)]
        self.assertIn("no máximo", textos(self.client.post(url, {"placas": muitas}, follow=True)))
        self.assertEqual(self.client.get(url).status_code, 405)
        # placa sem pequeno reparo concluído (veículo de outro serviço) não entra
        self.criar(tipo_servico=self.limpeza, status="concluido")
        self.assertIn("Nenhuma das placas", textos(self.client.post(url, {"placas": [self.veiculo.pk + 1000]}, follow=True)))

    def test_funcionario_nao_gera_pdf_nem_repassa(self):
        self.client.force_login(self.func)
        self.assertEqual(self.client.post(reverse("repasse_pdf_selecionados"), {"placas": [self.veiculo.pk]}).status_code, 403)
        self.assertEqual(self.client.post(reverse("repasse_repassar_placas"), {"placas": [self.veiculo.pk], "forma": "pix"}).status_code, 403)

    def test_emissao_do_pdf_fica_na_auditoria(self):
        from financeiro.models import RegistroAuditoria
        self.client.post(reverse("repasse_pdf_selecionados"), {"placas": [self.veiculo.pk]})
        self.assertTrue(RegistroAuditoria.objects.filter(acao="pdf_emitido", usuario=self.admin).exists())

    def test_repassar_varias_placas_de_uma_vez_marca_so_o_que_ja_foi_pago(self):
        r = self.client.post(reverse("repasse_repassar_placas"), {
            "placas": [self.veiculo.pk, self.veiculo_outro.pk], "forma": "pix", "data": self.hoje.isoformat()}, follow=True)
        self.assertIn("2 repasse(s)", textos(r))                  # a2 ainda não foi paga: não entra
        from financeiro.models import RepasseRecebimento
        self.assertEqual(RepasseRecebimento.objects.filter(repassado_em__isnull=False).count(), 2)
        again = self.client.post(reverse("repasse_repassar_placas"), {"placas": [self.veiculo.pk], "forma": "pix"}, follow=True)
        self.assertIn("Não há repasse pendente", textos(again))


class QuadroRepasseNoFinanceiroTest(BaseRepasseTest):
    """Pago: 20% é receita da VAP e 80% fica a repassar (nunca despesa). Concluído e não pago: VAP previsto + 100% no devedor."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.pago = self.reparo_concluido("250.00")
        self.receber(self.pago)
        self.devendo = self.reparo_concluido("100.00", veiculo=self.veiculo_outro, cliente=self.outro_cliente)

    def test_resumo_vap_e_repasse(self):
        r = services.resumo_repasse_servicos(periodos.mes_atual() if hasattr(periodos, "mes_atual") else services.periodo_do_mes(self.hoje.year, self.hoje.month))
        self.assertEqual((r["vap_recebido"], r["repasse_pendente"]), (D("50.00"), D("200.00")))
        self.assertEqual((r["vap_a_receber"], r["repasse_previsto"]), (D("20.00"), D("80.00")))
        self.assertEqual((r["repassado_periodo"], r["repassado_total"]), (D("0.00"), D("0.00")))

    def test_oitenta_por_cento_nao_vira_despesa_nem_receita(self):
        painel = services.painel(services.periodo_do_mes(self.hoje.year, self.hoje.month), self.hoje)
        self.assertEqual((painel["recebido"], painel["pago"]), (D("50.00"), D("0.00")))     # receita 50; nenhuma despesa
        self.assertEqual(painel["a_repassar"], D("200.00"))

    def test_tela_mostra_o_quadro_e_o_devedor_mostra_a_parte_da_vap(self):
        self.assertContains(self.client.get(reverse("financeiro")), "Repasse Serviços (pequenos reparos)")
        pagina = self.client.get(reverse("devedores"))
        self.assertContains(pagina, "R$ 100,00")                    # o cliente deve 100%
        self.assertContains(pagina, "VAP R$ 20,00")

    def test_repassar_atualiza_o_quadro(self):
        repasse.repassar([self.parcela_de(self.pago.recebimentos.get()).pk], self.hoje, "pix", self.admin)
        r = services.resumo_repasse_servicos(services.periodo_do_mes(self.hoje.year, self.hoje.month))
        self.assertEqual((r["repasse_pendente"], r["repassado_total"], r["repassado_periodo"]), (D("0.00"), D("200.00"), D("200.00")))
