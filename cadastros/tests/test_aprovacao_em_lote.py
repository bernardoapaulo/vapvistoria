"""Situação em lote na turma, certificado liberado pelo comprovante e exclusão do serviço do curso."""
from django.contrib.messages import get_messages
from django.urls import reverse

from atendimentos.models import Atendimento
from cadastros import cobranca, comprovantes
from cadastros.models import Aluno, ComprovanteAluno, HistoricoAluno
from cadastros.tests.test_cobranca_curso import BaseCobrancaTest
from financeiro.models import Recebimento
from regravacoes.models import ConfiguracaoEmpresa

S = Aluno.Situacao


def textos(resposta):
    return " ".join(str(m) for m in get_messages(resposta.wsgi_request))


class SituacaoEmLoteTest(BaseCobrancaTest):
    def marcar(self, alunos, situacao, confirmado="1"):
        return self.client.post(reverse("turma_situacao_lote", args=[self.turma.pk]), {
            "acao": situacao, "alunos": [a.pk for a in alunos], "confirmado": confirmado}, follow=True)

    def test_confirma_com_a_quantidade_antes_de_gravar(self):
        alunos = [self.aluno(f"Aluno {i} Teste") for i in range(3)]
        resposta = self.marcar(alunos, "aprovado", confirmado="")
        self.assertContains(resposta, "Confirmar (3)")
        self.assertEqual(Aluno.objects.filter(situacao=S.APROVADO).count(), 0)

    def test_as_quatro_acoes_gravam_com_historico_mesmo_com_a_ficha_incompleta(self):
        a = self.aluno("Ficha Antiga Teste")
        Aluno.objects.filter(pk=a.pk).update(sexo="", celular="", cep="")
        anterior = "Inscrito"
        for situacao, rotulo in (("aprovado", "Aprovado"), ("reprovado", "Reprovado"),
                                 ("cancelado", "Cancelado"), ("inscrito", "Inscrito")):
            resposta = self.marcar([a], situacao)
            self.assertIn(f"1 aluno marcado como {rotulo}", textos(resposta))
            a.refresh_from_db()
            self.assertEqual(a.situacao, situacao)
            h = a.historico.filter(tipo=HistoricoAluno.Tipo.SITUACAO).order_by("-pk").first()
            self.assertIn(f"{anterior} → {rotulo}", str(h.__dict__))
            anterior = rotulo

    def test_funcionario_nao_marca(self):
        a = self.aluno()
        self.client.force_login(self.func)
        self.assertEqual(self.marcar([a], "aprovado").status_code, 403)

    def test_ignora_aluno_de_outra_turma(self):
        from cadastros.tests.fabrica import criar_aluno, criar_turma
        fora = criar_aluno("De Fora Teste", turma=criar_turma("Outra"))
        self.marcar([fora], "aprovado")
        fora.refresh_from_db()
        self.assertEqual(fora.situacao, S.INSCRITO)

    def test_janela_do_oficio_leva_a_selecao(self):
        self.aluno()
        pagina = self.client.get(self.turma.get_absolute_url())
        self.assertContains(pagina, "Marcar alunos como aprovados")
        self.assertContains(pagina, 'id="marcar-alunos"')


class CertificadoPeloComprovanteTest(BaseCobrancaTest):
    def com_comprovante(self, **extra):
        a = self.aluno(**extra)
        ComprovanteAluno.objects.create(aluno=a, arquivo="comprovantes/t.pdf", content_type="application/pdf", tamanho=1)
        return a

    def test_por_padrao_so_o_comprovante_com_alerta(self):
        a = self.com_comprovante()
        self.assertEqual(comprovantes.motivo_bloqueio_certificado(a), "")
        self.assertEqual(comprovantes.aviso_certificado(a), comprovantes.AVISO_NAO_APROVADO)
        self.assertContains(self.client.get(self.turma.get_absolute_url()), "Atenção: aluno não está marcado como Aprovado.")
        self.assertIn("Falta comprovante", comprovantes.motivo_bloqueio_certificado(self.aluno("Sem Teste")))

    def test_com_a_exigencia_ligada_bloqueia_no_servidor_com_o_motivo(self):
        cfg = ConfiguracaoEmpresa.obter()
        cfg.exigir_aprovado_certificado = True
        cfg.save()
        a = self.com_comprovante()
        self.assertContains(self.client.get(self.turma.get_absolute_url()), "Não aprovado (exigência ligada)")
        self.assertEqual(self.client.get(reverse("aluno_certificado_gerar", args=[a.pk])).status_code, 403)

    def test_cancelado_nunca_recebe(self):
        a = self.com_comprovante(situacao=S.CANCELADO)
        self.assertIn("cancelado", comprovantes.motivo_bloqueio_certificado(a))


class ExcluirServicoDoCursoTest(BaseCobrancaTest):
    def excluir(self, **extra):
        a = self.aluno()
        self.pagar(a)
        atendimento = Atendimento.objects.get(aluno=a)
        self.client.post(reverse("atendimento_excluir", args=[atendimento.pk]), {"motivo": "Teste", **extra})
        a.refresh_from_db()
        return a, atendimento

    def test_aluno_volta_a_dever_e_o_comprovante_fica(self):
        a, atendimento = self.excluir()
        self.assertEqual((a.atendimento_curso_id, cobranca.situacao(a)), (None, cobranca.A_RECEBER))
        self.assertTrue(ComprovanteAluno.objects.filter(aluno=a).exists())
        self.assertEqual(Recebimento.objects.count(), 0)
        self.client.post(reverse("restaurar_excluido", args=["servico", atendimento.pk]))
        a.refresh_from_db()
        self.assertEqual(a.atendimento_curso_id, atendimento.pk)

    def test_opcoes_remover_comprovante_e_desligar_cobranca(self):
        a, _ = self.excluir(remover_comprovante="1", desligar_cobranca="1")
        self.assertEqual(cobranca.situacao(a), cobranca.SEM_COBRANCA)
        self.assertFalse(ComprovanteAluno.objects.filter(aluno=a).exists())

    def test_excluir_so_o_pagamento_faz_o_aluno_voltar_a_devedor_e_registra_no_historico(self):
        a = self.aluno()
        self.pagar(a)
        r = Recebimento.objects.get()
        self.client.post(reverse("recebimento_excluir", args=[r.pk]), {"motivo": "Duplicado"})
        a.refresh_from_db()
        self.assertEqual(cobranca.situacao(a), cobranca.A_RECEBER)
        self.assertTrue(a.historico.filter(tipo="pagamento", valor_novo__startswith="Pagamento excluído").exists()
                        if hasattr(a.historico.first(), "valor_novo") else a.historico.filter(tipo="pagamento").count() >= 2)
