"""Status "Pendente" em Regravações: aguardando documento, pagamento ou confirmação. Não é finalizada nem vai ao Financeiro."""
from django.core.exceptions import ValidationError
from django.urls import reverse

from atendimentos.models import Atendimento
from regravacoes import regras
from regravacoes.documentos import emissao
from regravacoes.models import RegistroRegravacao
from regravacoes.tests.base import BaseRegravacaoTest

Status = RegistroRegravacao.Status


class StatusPendenteTest(BaseRegravacaoTest):
    def test_pendente_vem_antes_de_agendada_e_solicitada(self):
        self.assertEqual(self.registro().status, Status.SOLICITADA)
        self.assertEqual(self.registro(pendente=True).status, Status.PENDENTE)
        self.assertEqual(self.registro(pendente=True, data_agendada=self.dias(2)).status, Status.PENDENTE)
        self.assertEqual(self.registro(data_agendada=self.dias(2)).status, Status.AGENDADA)
        self.assertEqual(self.registro(pendente=True, cancelada=True).status, Status.CANCELADA)

    def test_status_existentes_nao_mudam(self):
        self.assertEqual(self.completa().status, Status.CONCLUIDA)
        self.assertEqual([v for v, _ in Status.choices], ["solicitada", "pendente", "agendada", "concluida", "cancelada"])

    def test_pendente_nao_pode_ser_concluida(self):
        r = self.registro(pendente=True)
        with self.assertRaises(ValidationError) as erro:
            regras.registrar_andamento(r, self.admin, data_concluida=self.dias(-1), tecnico=self.tecnico, situacao="recebido",
                                       forma="pix", data_recebimento=self.dias(-1))
        self.assertIn("Pendente", " ".join(erro.exception.messages))
        r.refresh_from_db()
        self.assertIsNone(r.data_concluida)
        self.assertFalse(Atendimento.objects.exists())          # nada foi lançado no Financeiro
        self.assertEqual(r.status, Status.PENDENTE)

    def test_desmarcar_pendente_permite_concluir_e_lancar(self):
        r = self.registro(pendente=True)
        RegistroRegravacao.objects.filter(pk=r.pk).update(pendente=False)
        r.refresh_from_db()
        regras.registrar_andamento(r, self.admin, data_concluida=self.dias(-1), tecnico=self.tecnico, situacao="pendente")
        self.assertEqual(Atendimento.objects.count(), 1)

    def test_lancar_ignora_pendente_mesmo_com_data_e_tecnico_gravados(self):
        r = self.registro(pendente=True, data_concluida=self.dias(-1), tecnico=self.tecnico)       # estado inconsistente forçado
        self.assertFalse(regras.lancar(r, self.admin))
        self.assertFalse(Atendimento.objects.exists())

    def test_sem_pdf_de_conclusao_enquanto_pendente(self):
        r = self.completa()
        RegistroRegravacao.objects.filter(pk=r.pk).update(pendente=True)
        r.refresh_from_db()
        self.assertIn("concluída", " ".join(emissao.exigencias(r, emissao.Tipo.DECLARACAO)))

    def test_formulario_marca_e_desmarca_e_o_historico_registra(self):
        resposta = self.criar_pelo_form(pendente="on")
        self.assertEqual(resposta.status_code, 302)
        r = RegistroRegravacao.objects.get()
        self.assertTrue(r.pendente)
        self.assertEqual(r.status_texto, "Pendente")
        self.client.force_login(self.admin)
        dados = self.dados_form(pendente=None, data_agendada=self.dias(3).isoformat())
        self.client.post(reverse("regravacao_editar", args=[r.pk]), dados)
        r.refresh_from_db()
        self.assertEqual(r.status, Status.AGENDADA)
        self.assertTrue(r.historico.filter(tipo="status", valor_novo__contains="Agendada").exists())

    def test_formulario_bloqueia_pendente_junto_com_conclusao(self):
        resposta = self.criar_pelo_form(pendente="on", data_concluida=self.dias(-1).isoformat(), tecnico=self.tecnico.pk)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "Uma regravação Pendente não pode ser concluída")
        self.assertFalse(RegistroRegravacao.objects.exists())


class PendenteNaTelaTest(BaseRegravacaoTest):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.pend = self.registro(pendente=True, placa="PEN1A23")
        self.outra = self.registro(placa="SOL1A23")

    def test_badge_com_texto_filtro_e_busca(self):
        pagina = self.client.get(reverse("regravacao_lista"))
        self.assertContains(pagina, "etiqueta--reg-pendente")
        self.assertContains(pagina, ">Pendente<")
        self.assertContains(pagina, '<option value="pendente"')
        filtrada = self.client.get(reverse("regravacao_lista"), {"status": "pendente"})
        self.assertEqual([r.pk for r in filtrada.context["object_list"]], [self.pend.pk])
        solicitadas = self.client.get(reverse("regravacao_lista"), {"status": "solicitada"})
        self.assertEqual([r.pk for r in solicitadas.context["object_list"]], [self.outra.pk])     # pendente saiu de Solicitada
        achada = self.client.get(reverse("regravacao_lista"), {"q": "PEN1A23"})
        self.assertEqual([r.pk for r in achada.context["object_list"]], [self.pend.pk])

    def test_caixa_da_pagina_inicial_conta_as_pendentes(self):
        pagina = self.client.get(reverse("inicio"))
        self.assertContains(pagina, "Regravações pendentes")
        self.assertEqual(pagina.context["caixas"]["regravacoes_pendentes"]["total"], 1)

    def test_funcionario_sem_regravacoes_nao_ve_a_caixa(self):
        self.client.force_login(self.func)
        self.assertNotContains(self.client.get(reverse("inicio")), "Regravações pendentes")

    def test_detalhe_mostra_o_status(self):
        self.assertContains(self.client.get(reverse("regravacao_detalhe", args=[self.pend.pk])), "Pendente")
