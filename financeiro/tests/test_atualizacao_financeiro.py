"""
Item 6 (todo serviço finalizado vai para o Financeiro, em todos os módulos, com "A Receber" no Vip e nas Regravações,
e os comandos de verificação e correção) e Item 7 (nova categoria de despesa na hora).
"""
from datetime import date
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.urls import reverse

from atendimentos.models import Atendimento
from atendimentos.tests.base import ACESSO_TOTAL, BaseAtendimentoTest
from financeiro import services, verificacao
from financeiro.models import CategoriaDespesa, Recebimento
from regravacoes.models import RegistroRegravacao
from regravacoes.tests.base import BaseRegravacaoTest
from servicos_rapidos.tests.test_modulos import BaseModuloTest
from vip_preparacao.tests.base import BaseVipTest

D = Decimal


def a_receber_ids():
    return set(services.a_receber_base().values_list("pk", flat=True))


class VipConcluirAReceberTest(BaseVipTest):
    def test_padrao_continua_sendo_recebido_agora(self):
        r = self.registro()
        self.concluir(r)
        self.assertEqual(Recebimento.objects.count(), 1)

    def test_a_receber_conclui_sem_recebimento_e_vira_conta_a_receber_com_previsao(self):
        r = self.registro(previsao_pagamento=self.dias(10))
        resposta = self.concluir(r, pagamento="a_receber", forma="")
        self.assertContains(resposta, "conta a receber")
        r.refresh_from_db()
        self.assertTrue(r.concluido)
        (a,) = Atendimento.objects.all()
        self.assertEqual((Recebimento.objects.count(), a.status, a.valor_em_aberto, a.previsao_pagamento),
                         (0, "concluido", D("150.00"), self.dias(10)))
        self.assertEqual(a_receber_ids(), {a.pk})

    def test_a_receber_nao_exige_forma_mas_recebido_exige(self):
        r = self.registro()
        resposta = self.concluir(r, pagamento="recebido", forma="")
        self.assertContains(resposta, "forma de pagamento")
        r.refresh_from_db()
        self.assertFalse(r.concluido)

    def test_receber_depois_pelo_atendimento_e_reabrir_funciona(self):
        r = self.registro()
        self.concluir(r, pagamento="a_receber", forma="")
        a = Atendimento.objects.get()
        self.receber(a)
        a.refresh_from_db()
        self.assertEqual(a.situacao_pagamento, "pago")
        self.client.post(reverse("vip_reabrir", args=[r.pk]))
        r.refresh_from_db()
        self.assertFalse(r.concluido)

    def test_a_receber_em_mes_fechado_e_permitido_pois_nao_ha_recebimento(self):
        from financeiro.models import FechamentoMes
        FechamentoMes.objects.create(mes=date.today().replace(day=1), fechado=True)
        r = self.registro()
        self.concluir(r, pagamento="a_receber", forma="")
        r.refresh_from_db()
        self.assertTrue(r.concluido)


class RegravacaoAReceberTest(BaseRegravacaoTest):
    def concluir(self, r, **extra):
        self.client.force_login(self.admin)
        dados = {"data_concluida": self.dias(-1).isoformat(), "tecnico": self.tecnico.pk, "situacao": "pendente"}
        dados.update(extra)
        return self.client.post(reverse("regravacao_concluir", args=[r.pk]), dados, follow=True)

    def test_concluida_a_receber_aparece_no_financeiro_e_recebe_depois_sem_duplicar(self):
        r = self.registro()
        self.assertContains(self.concluir(r), "conta a receber")
        r.refresh_from_db()
        (a,) = Atendimento.objects.all()
        self.assertEqual((r.lancado, r.quitada, a.situacao_pagamento), (True, False, "pendente"))
        self.assertEqual(a_receber_ids(), {a.pk})
        self.concluir(r, situacao="recebido", forma="pix", data_recebimento=self.dias(0).isoformat())
        self.concluir(r, situacao="recebido", forma="pix", data_recebimento=self.dias(0).isoformat())
        r.refresh_from_db()
        a.refresh_from_db()
        self.assertEqual((Atendimento.objects.count(), Recebimento.objects.count(), r.quitada, a.situacao_pagamento),
                         (1, 1, True, "pago"))

    def test_sem_valor_informado_vale_o_valor_padrao_do_servico_quando_a_receber(self):
        r = self.registro(valor=None, servico_chassi=True, servico_motor=False)
        self.concluir(r)
        r.refresh_from_db()
        self.assertEqual(r.valor, D(self.srv_chassi.valor_padrao))
        self.assertEqual(Atendimento.objects.get().valor_cobrado, D(self.srv_chassi.valor_padrao))

    def test_reabrir_a_regravacao_a_receber_volta_ao_andamento(self):
        r = self.registro()
        self.concluir(r)
        self.client.post(reverse("regravacao_reabrir", args=[r.pk]))
        r.refresh_from_db()
        self.assertEqual((r.lancado, Atendimento.objects.get().status), (False, "em_andamento"))


class ServicoFinalizadoEmTodosOsModulosTest(BaseModuloTest, BaseVipTest):
    """Um serviço finalizado de CADA módulo, não pago, está em Contas a receber; pago, é recebimento."""

    def test_cada_modulo_manda_o_finalizado_ao_financeiro(self):
        # Atendimentos
        atendimento = self.criar(status="concluido", valor_cobrado=D("100.00"))
        # Consultas e Vistoria Cautelar
        for slug, servico, placa in (("consultas", self.consulta, "CON1A23"), ("vistoria_cautelar", self.vistoria, "VIS1A23")):
            self.slug, self.servico = slug, servico
            self.registrar(pagamento="a_receber", placa=placa)
        # Vip/Preparação
        self.concluir(self.registro(), pagamento="a_receber", forma="")
        self.assertEqual(Atendimento.objects.filter(status="concluido").count(), 4)
        self.assertEqual(a_receber_ids(), set(Atendimento.objects.values_list("pk", flat=True)))
        # E ao receber tudo, cada um vira recebimento (entrada de caixa)
        for a in Atendimento.objects.all():
            self.receber(a)
        self.assertEqual((Recebimento.objects.count(), a_receber_ids()), (4, set()))
        self.assertIn(atendimento.pk, [r.atendimento_id for r in Recebimento.objects.all()])


class VerificacaoETesteDeCorrecaoTest(BaseRegravacaoTest):
    def saida(self, comando, *args):
        buffer = StringIO()
        call_command(comando, *args, stdout=buffer)
        return buffer.getvalue()

    def regravacao_concluida_fora_do_financeiro(self):
        """Como era antes: concluída (data + técnico), sem lançamento."""
        return self.registro(data_concluida=self.dias(-1), data_agendada=self.dias(-2), tecnico=self.tecnico)

    def test_verifica_sem_dados_pessoais_e_nao_altera_nada(self):
        r = self.regravacao_concluida_fora_do_financeiro()
        texto = self.saida("verificar_servicos_financeiro")
        self.assertIn("regravacao_sem_lancamento: 1", texto)
        self.assertIn(f"regravacoes #{r.pk}", texto)
        for sensivel in (self.cliente.nome, r.placa, "400"):
            self.assertNotIn(sensivel, texto)
        self.assertEqual(Atendimento.objects.count(), 0)

    def test_corrigir_simula_por_padrao_e_so_grava_com_gravar(self):
        r = self.regravacao_concluida_fora_do_financeiro()
        self.assertIn("SIMULAÇÃO", self.saida("corrigir_servicos_financeiro"))
        self.assertEqual(Atendimento.objects.count(), 0)
        self.assertIn("GRAVOU", self.saida("corrigir_servicos_financeiro", "--gravar"))
        r.refresh_from_db()
        self.assertTrue(r.lancado)
        self.assertEqual(a_receber_ids(), {r.atendimento_id})
        self.assertIn("Tudo certo", self.saida("verificar_servicos_financeiro"))
        self.saida("corrigir_servicos_financeiro", "--gravar")                      # de novo: não duplica
        self.assertEqual(Atendimento.objects.count(), 1)

    def test_pagamento_desatualizado_e_corrigido(self):
        a = self.criar(status="concluido")
        self.receber(a)
        Atendimento.objects.filter(pk=a.pk).update(valor_pago=D("0.00"), situacao_pagamento="pendente")
        self.assertEqual([p[0] for p in verificacao.problemas()], ["pagamento_desatualizado"])
        self.saida("corrigir_servicos_financeiro", "--gravar")
        a.refresh_from_db()
        self.assertEqual((a.valor_pago, a.situacao_pagamento), (a.valor_cobrado, "pago"))

    def test_tudo_certo_quando_nao_ha_problemas(self):
        self.assertIn("Tudo certo", self.saida("verificar_servicos_financeiro"))


class NovaCategoriaDeDespesaTest(BaseAtendimentoTest):
    def criar_rapido(self, nome, usuario=None):
        self.client.force_login(usuario or self.admin)
        return self.client.post(reverse("categoria_despesa_rapida"), {"nome": nome})

    def test_cria_devolve_o_id_e_o_nome(self):
        r = self.criar_rapido("  Seguros   do galpão ")
        self.assertEqual(r.status_code, 201)
        c = CategoriaDespesa.objects.get(nome="Seguros do galpão")
        self.assertEqual(r.json(), {"id": c.pk, "nome": "Seguros do galpão"})
        self.assertTrue(c.ativa)

    def test_nome_obrigatorio(self):
        r = self.criar_rapido("   ")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Informe o nome", r.json()["erro"])

    def test_nome_unico_sem_diferenciar_maiusculas_e_minusculas(self):
        CategoriaDespesa.objects.create(nome="Categoria Repetida")
        r = self.criar_rapido("cAtEgOrIa rEpEtIdA")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Já existe", r.json()["erro"])
        self.assertEqual(CategoriaDespesa.objects.filter(nome__iexact="categoria repetida").count(), 1)

    def test_pagina_de_categorias_tambem_barra_nome_repetido_sem_diferenciar_caixa(self):
        CategoriaDespesa.objects.create(nome="Categoria Dois")
        self.client.force_login(self.admin)
        r = self.client.post(reverse("categoria_despesa_novo"), {"nome": "CATEGORIA DOIS", "ativa": "on"})
        self.assertContains(r, "Já existe uma categoria")

    def test_so_o_administrador_cria(self):
        with self.settings(ACESSO_POR_PERFIL=ACESSO_TOTAL):
            r = self.criar_rapido("Categoria do Funcionário", usuario=self.func)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(CategoriaDespesa.objects.filter(nome="Categoria do Funcionário").exists())

    def test_get_nao_cria_nada(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("categoria_despesa_rapida")).status_code, 405)

    def test_formulario_de_despesa_mostra_o_botao_so_para_quem_pode_e_mantem_as_padrao(self):
        from financeiro.migracao_pagamentos import CATEGORIAS_PADRAO
        for nome in CATEGORIAS_PADRAO:
            CategoriaDespesa.objects.get_or_create(nome=nome)
        self.client.force_login(self.admin)
        pagina = self.client.get(reverse("despesa_novo"))
        self.assertContains(pagina, "data-abrir-dialogo=\"dialogo-categoria\"")
        self.assertContains(pagina, "Aluguel")
        self.assertEqual(CategoriaDespesa.objects.count(), len(CATEGORIAS_PADRAO))

    def test_categoria_nova_ja_pode_ser_usada_na_despesa(self):
        r = self.criar_rapido("Contabilidade")
        categoria = r.json()["id"]
        resposta = self.client.post(reverse("despesa_novo"), {
            "descricao": "Honorários", "categoria": categoria, "valor": "380.00", "vencimento": date.today().isoformat()})
        self.assertEqual(resposta.status_code, 302)
        from financeiro.models import Despesa
        self.assertEqual(Despesa.objects.get().categoria.nome, "Contabilidade")
