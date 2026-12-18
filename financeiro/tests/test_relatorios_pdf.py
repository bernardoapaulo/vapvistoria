"""PDFs do Financeiro: números iguais aos da tela, seleção, relatório geral, permissões e auditoria. Dados FICTÍCIOS."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from atendimentos.tests.base import ACESSO_TOTAL
from cadastros.tests.fabrica import criar_aluno
from financeiro import regras, relatorios
from financeiro.dinheiro import reais
from financeiro.models import Despesa, Recebimento, RegistroAuditoria

from .base import BaseFinanceiroTest, d

PERIODO_MARCO = {"tipo_periodo": "mes", "mes": "2025-03"}


@override_settings(ACESSO_POR_PERFIL=ACESSO_TOTAL)
class BaseRelatorio(BaseFinanceiroTest):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def pdf(self, aba, filtros="", modo="filtro", **extra):
        info = relatorios.aba(aba)
        dados = {"filtros": filtros, "modo": modo, "bloco": [b for b, _ in info.blocos], "col": [c.chave for c in info.colunas if c.padrao]}
        dados.update(extra)
        return self.client.post(reverse("relatorio_pdf_aba", args=[aba]), dados)

    def geral(self, abas, **extra):
        return self.client.post(reverse("relatorio_pdf_geral"), {"abas": abas, **PERIODO_MARCO, **extra})

    def paginas(self, resposta):
        self.assertEqual(resposta.status_code, 200, resposta.get("Location"))
        self.assertEqual(resposta["Content-Type"], "application/pdf")
        return [" ".join(p.extract_text().split()) for p in PdfReader(BytesIO(resposta.content)).pages]

    def texto(self, resposta):
        return " ".join(self.paginas(resposta))

    def tela(self, rota, filtros=""):
        return self.client.get(reverse(rota) + (f"?{filtros}" if filtros else "")).context


class TotaisIguaisAosDaTelaTest(BaseRelatorio):
    def test_cada_aba_gera_pdf_sem_cache(self):
        for aba in relatorios.ABAS:
            resposta = self.pdf(aba, **PERIODO_MARCO)
            self.assertIn(relatorios.ABAS[aba].titulo, self.texto(resposta), aba)
            self.assertEqual(resposta["Cache-Control"], "no-store", aba)
            self.assertIn("attachment", resposta["Content-Disposition"])

    def test_totais_de_receber_pagar_e_devedores(self):
        for aba, rota, chave in (("receber", "contas_receber", "total"), ("pagar", "contas_pagar", "total"),
                                 ("devedores", "devedores", "total_geral")):
            self.assertIn(reais(self.tela(rota)[chave]), self.texto(self.pdf(aba)), aba)

    def test_totais_de_recebimentos_e_despesas_com_filtro(self):
        for aba, rota, filtros in (("recebimentos", "recebimento_lista", "de=2025-03-01&ate=2025-03-31"),
                                   ("despesas", "despesa_lista", "de=2025-03-01&ate=2025-03-31&situacao=pagas")):
            texto = self.texto(self.pdf(aba, filtros))
            self.assertIn(reais(self.tela(rota, filtros)["total"]), texto, aba)
            self.assertIn("01/03/2025 a 31/03/2025", texto)

    def test_resumo_fluxo_resultado_e_repasses(self):
        periodo = "periodo=personalizado&de=2025-03-01&ate=2025-03-31"
        p = self.tela("financeiro", periodo)["p"]
        texto = self.texto(self.pdf("resumo", periodo))
        for chave in ("recebido", "pago", "resultado", "a_receber", "a_pagar"):
            self.assertIn(reais(p[chave]), texto, chave)
        fluxo = self.tela("fluxo_caixa", periodo)["fluxo"]
        texto = self.texto(self.pdf("fluxo", periodo))
        self.assertIn(reais(fluxo["total_entradas"]), texto)
        self.assertIn(reais(fluxo["saldo"]), texto)
        r = self.tela("relatorio_mensal", "mes=2025-03")["r"]
        self.assertIn(reais(r["resultado"]), self.texto(self.pdf("resultado", "mes=2025-03")))
        self.assertIn(reais(self.tela("repasses_a_pagar")["total_a_repassar"]), self.texto(self.pdf("repasses")))

    def test_periodo_sem_dados_diz_nenhum_registro(self):
        texto = self.texto(self.pdf("despesas", "de=2001-01-01&ate=2001-01-31"))
        self.assertIn("Nenhum registro", texto)
        self.assertIn("Nenhum registro", self.texto(self.geral(["categorias", "fluxo"], mes="2001-01")))

    def test_mes_fechado_aparece(self):
        regras.fechar_mes(date(2025, 3, 1), self.admin)
        self.assertIn("Mês fechado", self.texto(self.pdf("despesas", "de=2025-03-01&ate=2025-03-31")))
        self.assertIn("Mês fechado", self.texto(self.geral(["categorias"])))


class SelecaoTest(BaseRelatorio):
    def test_so_as_linhas_marcadas(self):
        texto = self.texto(self.pdf("despesas", modo="selecionados", sel=[self.d1.pk, self.d2.pk]))
        self.assertIn(reais(Decimal("1060")), texto)
        self.assertIn("Material de limpeza", texto)
        self.assertNotIn("Água/Luz/Internet", texto)

    def test_colunas_desmarcadas_saem_e_o_total_fica(self):
        texto = self.texto(self.pdf("despesas", col=["data", "descricao"], bloco=["detalhe"]))
        self.assertNotIn("Categoria", texto)
        self.assertIn(reais(self.tela("despesa_lista")["total"]), texto)

    def test_selecao_vazia_invalida_ou_de_outra_lista_nao_gera_pdf(self):
        for ids in ([], ["abc"], ["999999"], [str(self.d1.pk)]):      # d1 está paga: não é da lista "A pagar"
            resposta = self.pdf("pagar", modo="selecionados", sel=ids)
            self.assertEqual(resposta.status_code, 302, ids)
        self.assertFalse(RegistroAuditoria.objects.filter(entidade="relatorio").exists())
        aviso = self.client.get(resposta["Location"])
        self.assertContains(aviso, "não existem nesta lista")

    def test_devedores_selecionados_por_cliente_e_aluno(self):
        aluno = criar_aluno("Aluno Devedor Fictício", curso=self.curso, valor_curso="321.00", cobranca_ativa=True,
                            situacao="inscrito")
        texto = self.texto(self.pdf("devedores", modo="selecionados", sel=[self.cliente.pk], sel_alunos=[aluno.pk]))
        self.assertIn("Maria Teste", texto)
        self.assertNotIn("João Teste", texto)
        self.assertIn("R$ 321,00", texto)
        self.assertEqual(self.pdf("devedores", modo="selecionados", sel=[self.cliente.pk], sel_alunos=[999999]).status_code, 302)

    def test_ocultar_nomes(self):
        texto = self.texto(self.pdf("receber", f"cliente={self.cliente.pk}", ocultar="1"))
        self.assertNotIn("Maria", texto)
        self.assertIn("M. T.", texto)
        self.assertIn("nomes ocultados", texto)


class RelatorioGeralTest(BaseRelatorio):
    def test_secoes_escolhidas_com_indice(self):
        paginas = self.paginas(self.geral(["despesas", "recebimentos", "categorias", "resultado"]))
        self.assertIn("Índice", paginas[0])
        for titulo in ("Recebimentos", "Despesas", "Categorias", "Resultado do mês"):
            self.assertIn(titulo, paginas[0])
        texto = " ".join(paginas)
        self.assertNotIn("Devedores", texto)
        self.assertIn("01/03/2025 a 31/03/2025", texto)
        for pagina in paginas:                                              # nenhuma folha só com o rodapé
            self.assertGreater(len(pagina), 120, pagina)

    def test_todas_as_abas_no_ano(self):
        self.assertIn("Fechamento de meses", self.texto(self.geral(list(relatorios.ABAS), tipo_periodo="ano", ano="2025")))

    def test_sem_abas_ou_periodo_invalido(self):
        self.assertEqual(self.geral([]).status_code, 302)
        self.assertEqual(self.geral(["despesas"], tipo_periodo="intervalo", de="x").status_code, 302)

    def test_muitas_paginas_repetem_o_cabecalho_e_o_limite_avisa(self):
        Despesa.objects.bulk_create([
            Despesa(descricao=f"Item {i:03d}", categoria=self.cat["Outros"], valor=Decimal("1.00"), vencimento=d(1))
            for i in range(200)])
        paginas = self.paginas(self.pdf("despesas", bloco=["detalhe"]))
        self.assertGreater(len(paginas), 2)
        for numero, pagina in enumerate(paginas, 1):
            self.assertIn(f"Página {numero} de {len(paginas)}", pagina)
        self.assertIn("Vencimento", paginas[1])
        with mock.patch.object(relatorios, "LIMITE_LINHAS", 50):
            resposta = self.pdf("despesas")
        self.assertEqual(resposta.status_code, 302)
        self.assertContains(self.client.get(resposta["Location"]), "Reduza o período")


class PermissaoEAuditoriaTest(BaseRelatorio):
    def test_funcionario_nao_gera_nada(self):
        self.client.force_login(self.func)
        for aba in relatorios.ABAS:
            self.assertEqual(self.pdf(aba).status_code, 403, aba)
        self.assertEqual(self.geral(["resumo"]).status_code, 403)

    def test_so_post_e_aba_inexistente(self):
        self.assertEqual(self.client.get(reverse("relatorio_pdf_aba", args=["despesas"])).status_code, 405)
        self.assertEqual(self.client.post(reverse("relatorio_pdf_aba", args=["nada"])).status_code, 404)

    def test_auditoria_sem_nomes_nem_valores(self):
        self.pdf("receber", "q=Maria")
        self.pdf("recebimentos", f"q=Maria&cliente={self.cliente.pk}")
        registros = list(RegistroAuditoria.objects.filter(entidade="relatorio"))
        self.assertEqual(len(registros), 2)
        for r in registros:
            self.assertEqual(r.usuario, self.admin)
            self.assertIn("linhas:", r.descricao)
            self.assertNotIn("Maria", r.descricao)
            self.assertNotIn("R$", r.descricao)

    def test_nenhum_pdf_traz_cpf(self):
        criar_aluno("Aluno Documento Fictício", curso=self.curso, valor_curso="10", cobranca_ativa=True, situacao="inscrito",
                    cpf="111.444.777-35")
        texto = self.texto(self.geral(list(relatorios.ABAS)))
        self.assertNotIn("111.444.777-35", texto)
        self.assertNotIn("CPF", texto)

    def test_telas_mostram_os_botoes_e_a_selecao(self):
        for aba, info in relatorios.ABAS.items():
            pagina = self.client.get(reverse(info.url))
            self.assertContains(pagina, f"dialogo-pdf-{aba}")
            self.assertContains(pagina, "Relatório do Financeiro")
        self.assertContains(self.client.get(reverse("despesa_lista")), 'form="form-pdf-despesas"')
