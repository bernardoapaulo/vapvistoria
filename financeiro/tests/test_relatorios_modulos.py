"""Placa/marca/modelo nos PDFs do Financeiro e relatórios de Consultas, Vistoria Cautelar, Vip/Preparação e Regravações."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.urls import reverse
from django.utils import timezone

from cadastros.models import Veiculo
from financeiro import relatorios
from financeiro.dinheiro import reais
from financeiro.models import RegistroAuditoria
from regravacoes.models import Parceiro, RegistroRegravacao, Tecnico
from servicos.models import TipoServico
from vip_preparacao import regras as regras_vip
from vip_preparacao.models import ItemServicoVip, RegistroVip

from .base import d
from .test_relatorios_pdf import BaseRelatorio

Cat = TipoServico.Categoria
ABAS_MODULOS = ("consultas", "vistoria_cautelar", "vip", "regravacoes")
ROTAS = {"consultas": "consultas_lista", "vistoria_cautelar": "vistoria_cautelar_lista", "vip": "vip_lista",
         "regravacoes": "regravacao_lista"}


class PlacaMarcaModeloTest(BaseRelatorio):
    """Item 1: as colunas do veículo no PDF do Financeiro."""

    def test_formato_da_placa(self):
        self.assertEqual(relatorios.placa_texto("abc1234"), "ABC-1234")
        self.assertEqual(relatorios.placa_texto("ABC1D23"), "ABC1D23")
        self.assertEqual(relatorios.placa_texto(""), "—")

    def test_recebimentos_mostram_veiculo_e_um_curso_mostra_traco(self):
        filtros = "de=2025-03-01&ate=2025-03-31"
        resposta = self.pdf("recebimentos", filtros)
        texto = self.texto(resposta)
        for esperado in ("Placa", "Marca", "Modelo", "ABC-1234", "Fiat", "Uno"):
            self.assertIn(esperado, texto)
        self.assertIn("—", texto)                                           # o curso não tem veículo
        self.assertIn(reais(self.tela("recebimento_lista", filtros)["total"]), texto)

    def test_totais_nao_mudam_com_ou_sem_as_colunas(self):
        total = reais(self.tela("recebimento_lista")["total"])
        completo = self.texto(self.pdf("recebimentos"))
        sem = self.texto(self.pdf("recebimentos", col=["data", "valor"]))
        self.assertIn(total, completo)
        self.assertIn(total, sem)
        self.assertNotIn("ABC-1234", sem)
        self.assertNotIn("Marca", sem)

    def test_receber_devedores_e_repasses_tem_as_colunas(self):
        for aba in ("receber", "devedores", "repasses"):
            texto = self.texto(self.pdf(aba))
            self.assertIn("Placa", texto, aba)
            self.assertIn("Modelo", texto, aba)
        self.assertIn("XYZ-9876", self.texto(self.pdf("receber")))
        self.assertIn("Ka", self.texto(self.pdf("devedores")))

    def test_varios_servicos_do_cliente_uma_linha_cada_sem_duplicar_o_valor(self):
        texto = self.texto(self.pdf("devedores"))
        self.assertEqual(texto.count("XYZ-9876"), 4)             # 4 serviços em aberto do João, cada um na sua linha
        self.assertIn(reais(self.tela("devedores")["total_geral"]), texto)

    def test_servico_de_veiculo_sem_veiculo_avisa_sem_quebrar(self):
        self.a3.veiculo = None
        self.a3.save(update_fields=["veiculo"])
        texto = self.texto(self.pdf("receber"))
        self.assertIn("1 linha(s) de serviço de veículo sem veículo cadastrado", texto)
        self.assertIn(reais(self.tela("contas_receber")["total"]), texto)

    def test_relatorio_geral_traz_as_colunas(self):
        self.assertIn("ABC-1234", self.texto(self.geral(["recebimentos", "receber"])))


class BaseModulos(BaseRelatorio):
    """Dados fictícios de Consultas, Vistoria Cautelar (as vistorias de BaseFinanceiroTest), Vip e Regravações."""

    def setUp(self):
        super().setUp()
        consulta = TipoServico.objects.create(nome="Consulta teste", categoria=Cat.CONSULTA, valor_padrao="80.00")
        self.v_consulta = Veiculo.objects.create(placa="CON1A23", marca="Honda", modelo="Civic", proprietario=self.cliente)
        self.c1 = self.criar(tipo_servico=consulta, veiculo=self.v_consulta, status="concluido", data_atendimento=d(3),
                             valor_cobrado=Decimal("80"))
        self.receber(self.c1, data=d(4))
        self.c2 = self.criar(tipo_servico=consulta, veiculo=self.veiculo_outro, cliente=self.outro_cliente,
                             status="concluido", data_atendimento=d(6), valor_cobrado=Decimal("90"))
        self.vip1 = self.vip(self.cliente, "VIP0A11", "Chevrolet", "Onix", [("Polimento teste", "100"), ("Lavagem teste", "50")])
        self.vip2 = self.vip(self.outro_cliente, "VIP0A22", "Renault", "Kwid", [("Polimento teste", "100")])
        self.tecnico = Tecnico.objects.create(nome="Técnico Fictício", funcao="Técnico")
        self.parceiro = Parceiro.objects.create(nome="Parceiro Fictício", cidade="Cidade Teste")
        self.rg1 = self.regravacao("REG0A11", "Toyota", "Etios", self.cliente, concluida=True)
        self.rg2 = self.regravacao("REG0A22", "Hyundai", "HB20", self.outro_cliente, pendente=True)

    def vip(self, cliente, placa, marca, modelo, itens):
        r = RegistroVip.objects.create(
            cliente=cliente, placa=placa, marca=marca, modelo=modelo, chassi="9BD00000000000001", data_preparacao=d(2),
            nota_fiscal="NF-77", criado_por=self.admin, alterado_por=self.admin)
        for nome, valor in itens:
            servico, _ = TipoServico.objects.get_or_create(nome=nome, defaults={"categoria": Cat.LIMPEZA, "valor_padrao": valor})
            ItemServicoVip.objects.create(registro=r, servico=servico, valor=Decimal(valor))
        regras_vip.recalcular_total(r)
        return r

    def regravacao(self, placa, marca, modelo, cliente, concluida=False, pendente=False):
        dados = dict(cliente=cliente, placa=placa, marca=marca, modelo=modelo, ano_modelo="2015/2016",
                     chassi="9BD00000000009999", proprietario="Proprietário Fictício", servico_chassi=True,
                     valor=Decimal("400"), parceiro=self.parceiro, pendente=pendente, criado_por=self.admin,
                     alterado_por=self.admin)
        if concluida:
            dados.update(data_agendada=d(5), data_concluida=d(8), tecnico=self.tecnico)
        return RegistroRegravacao.objects.create(**dados)

    def ids(self):
        return {"consultas": [self.c1, self.c2], "vistoria_cautelar": [self.a1, self.a2], "vip": [self.vip1, self.vip2],
                "regravacoes": [self.rg1, self.rg2]}

    PLACAS = {"consultas": ("CON-1A23" if False else "CON1A23", "XYZ-9876"), "vistoria_cautelar": ("ABC-1234", "ABC-1234"),
              "vip": ("VIP0A11", "VIP0A22"), "regravacoes": ("REG0A11", "REG0A22")}


class RelatoriosDasQuatroAbasTest(BaseModulos):
    def test_cada_aba_gera_pdf_com_total_igual_ao_da_tela(self):
        for aba in ABAS_MODULOS:
            resposta = self.pdf(aba)
            texto = self.texto(resposta)
            self.assertEqual(resposta["Cache-Control"], "no-store", aba)
            self.assertIn(relatorios.aba(aba).titulo, texto)
            tela = self.client.get(reverse(ROTAS[aba])).context
            self.assertIn(reais(tela["total_filtro"]), texto, aba)
            self.assertContains(self.client.get(reverse(ROTAS[aba])), "Gerar relatório")

    def test_selecao_por_linha_e_pelo_filtro(self):
        for aba in ABAS_MODULOS:
            primeira, segunda = self.PLACAS[aba]
            if aba == "vistoria_cautelar":
                continue                                     # as duas vistorias usam a mesma placa
            alvo = self.ids()[aba][0]
            texto = self.texto(self.pdf(aba, modo="selecionados", sel=[alvo.pk]))
            self.assertIn(primeira, texto, aba)
            self.assertNotIn(segunda, texto, aba)
            filtrado = self.texto(self.pdf(aba, f"q={primeira}"))
            self.assertIn(primeira, filtrado, aba)
            self.assertNotIn(segunda, filtrado, aba)

    def test_selecao_vazia_invalida_ou_de_outro_modulo_nao_gera_pdf(self):
        for aba in ABAS_MODULOS:
            for ids in ([], ["abc"], ["999999"]):
                self.assertEqual(self.pdf(aba, modo="selecionados", sel=ids).status_code, 302, (aba, ids))
        # o ID de uma regravação não vale na lista de Vip/Preparação (e vice-versa), nem na de Consultas
        self.assertEqual(self.pdf("vip", modo="selecionados", sel=[self.rg1.pk + 5000]).status_code, 302)
        resposta = self.pdf("consultas", modo="selecionados", sel=[self.a1.pk])      # vistoria, não consulta
        self.assertEqual(resposta.status_code, 302)
        self.assertContains(self.client.get(resposta["Location"]), "não existem nesta lista")
        self.assertFalse(RegistroAuditoria.objects.filter(entidade="relatorio").exists())

    def test_filtro_que_nao_acha_nada_gera_pdf_com_nenhum_registro(self):
        for aba in ABAS_MODULOS:
            self.assertIn("Nenhum registro", self.texto(self.pdf(aba, "q=NAOEXISTE")), aba)

    def test_colunas_escolhidas(self):
        texto = self.texto(self.pdf("consultas", col=["data", "valor"], bloco=["detalhe"]))
        self.assertNotIn("Placa", texto)
        self.assertNotIn("CON1A23", texto)
        completo = self.texto(self.pdf("consultas", bloco=["detalhe"]))
        for esperado in ("Placa", "Marca", "Modelo", "Honda", "Civic", "A Receber", "Pago"):
            self.assertIn(esperado, completo)

    def test_resumo_e_totais_sao_blocos_opcionais(self):
        com = self.texto(self.pdf("vip", bloco=["resumo"]))
        self.assertIn("Situação do pagamento", com)
        self.assertNotIn("Detalhamento", com)
        sem = self.texto(self.pdf("vip", bloco=["detalhe"]))
        self.assertNotIn("Situação do pagamento", sem)
        self.assertIn("Polimento teste + Lavagem teste", sem)

    def test_regravacao_pendente_aparece_com_o_status(self):
        texto = self.texto(self.pdf("regravacoes"))
        self.assertIn("Pendente", texto)
        self.assertIn("Parceiro Fictício (Cidade Teste)", texto)

    def test_dados_pessoais_so_se_marcados(self):
        padrao = {aba: self.texto(self.pdf(aba)) for aba in ("vip", "regravacoes")}
        for aba, texto in padrao.items():
            self.assertNotIn("9BD00000000", texto, aba)
            self.assertNotIn("Proprietário", texto, aba)
        self.assertFalse(any("dados pessoais" in r.descricao for r in RegistroAuditoria.objects.filter(entidade="relatorio")))
        marcado = self.texto(self.pdf("regravacoes", col=["placa", "chassi", "proprietario"]))
        self.assertIn("9BD00000000009999", marcado)
        self.assertIn("Proprietário Fictício", marcado)
        self.assertTrue(RegistroAuditoria.objects.filter(entidade="relatorio", descricao__contains="dados pessoais").exists())
        for nome in ("CPF", "RG", "Telefone", "Endereço"):
            self.assertNotIn(nome, marcado)

    def test_ocultar_nomes(self):
        for aba in ABAS_MODULOS:
            texto = self.texto(self.pdf(aba, ocultar="1"))
            self.assertNotIn("Maria", texto, aba)
            self.assertNotIn("João", texto, aba)
        self.assertIn("nomes ocultados", self.texto(self.pdf("vip", ocultar="1")))

    def test_muitas_paginas_repetem_o_cabecalho(self):
        consulta = TipoServico.objects.get(nome="Consulta teste")
        from atendimentos.models import Atendimento
        Atendimento.objects.bulk_create([
            Atendimento(cliente=self.cliente, tipo_servico=consulta, veiculo=self.v_consulta, valor_cobrado=Decimal("10"),
                        status="concluido", data_atendimento=d(9)) for _ in range(150)])
        paginas = self.paginas(self.pdf("consultas", bloco=["detalhe"]))
        self.assertGreater(len(paginas), 2)
        self.assertIn("Pagamento", paginas[1])
        self.assertIn(f"Página 2 de {len(paginas)}", paginas[1])

    def test_limite_de_linhas(self):
        with mock.patch.object(relatorios, "LIMITE_LINHAS", 1):
            resposta = self.pdf("regravacoes")
        self.assertEqual(resposta.status_code, 302)
        self.assertContains(self.client.get(resposta["Location"]), "Reduza o período")

    def test_auditoria_sem_nomes_nem_valores(self):
        for aba in ABAS_MODULOS:
            self.pdf(aba, "q=Maria")
        registros = list(RegistroAuditoria.objects.filter(entidade="relatorio"))
        self.assertEqual(len(registros), 4)
        for r in registros:
            self.assertEqual(r.usuario, self.admin)
            self.assertIn("linhas:", r.descricao)
            for proibido in ("Maria", "R$", "Chevrolet", "VIP0A11", "CON1A23"):
                self.assertNotIn(proibido, r.descricao)


class PermissoesDosRelatoriosTest(BaseModulos):
    def test_funcionario_nao_gera(self):
        self.client.force_login(self.func)
        for aba in ABAS_MODULOS:
            self.assertEqual(self.pdf(aba).status_code, 403, aba)

    def test_funcionario_nao_ve_o_botao_na_lista_do_vip(self):
        self.client.force_login(self.func)
        pagina = self.client.get(reverse("vip_lista"))
        self.assertEqual(pagina.status_code, 200)
        self.assertNotContains(pagina, "Gerar relatório")
        self.assertNotContains(pagina, "form-pdf-vip")
