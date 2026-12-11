"""Regressão do cadastro de Regravações: salva em todos os caminhos, mostra erro claro e não deixa nada pela metade."""
from unittest import mock

from django.conf import settings
from django.contrib.messages import get_messages
from django.urls import reverse

from regravacoes.models import AnexoRegravacao, Parceiro, RegistroRegravacao
from regravacoes.tests.base import BaseRegravacaoTest, arquivo_jpeg, arquivo_pdf


class CadastroRegravacaoTest(BaseRegravacaoTest):
    def enviar(self, **extra):
        self.client.force_login(self.admin)
        return self.client.post(reverse("regravacao_novo"), self.dados_form(**extra), follow=True)

    def textos(self, resposta):
        return " ".join(m.message for m in get_messages(resposta.wsgi_request))

    def test_sem_anexos_salva_mostra_sucesso_e_aparece_na_lista(self):
        r = self.enviar()
        self.assertContains(r, "Regravação cadastrada com sucesso")
        lista = self.client.get(reverse("regravacao_lista"))
        self.assertContains(lista, "REG1A23")
        self.assertNotContains(lista, "Nenhuma regravação encontrada")

    def test_com_anexos_salva_registro_e_anexos(self):
        r = self.enviar(anexo_autorizacao_chassi=arquivo_pdf(), anexo_documento_veiculo=arquivo_jpeg(), anexo_laudo_ecv=arquivo_pdf())
        self.assertContains(r, "Regravação cadastrada com sucesso")
        self.assertEqual((RegistroRegravacao.objects.count(), AnexoRegravacao.objects.count()), (1, 3))

    def test_varios_servicos_tecnico_e_parceiro_existente(self):
        self.enviar(servico_motor="on", numero_motor="MTR1", tecnico=self.tecnico.pk, parceiro=self.parceiro.pk, valor="800.00")
        reg = RegistroRegravacao.objects.get()
        self.assertTrue(reg.servico_motor and reg.servico_chassi)
        self.assertEqual((reg.tecnico, reg.parceiro), (self.tecnico, self.parceiro))

    def test_parceiro_novo_volta_ao_formulario_e_depois_salva(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("parceiro_novo") + "?next=/regravacoes/nova/", {"nome": "Parceiro Novo", "ativo": "on"})
        novo = Parceiro.objects.get(nome="Parceiro Novo")
        self.assertEqual(r["Location"], f"/regravacoes/nova/?parceiro={novo.pk}")
        self.assertContains(self.client.get(r["Location"]), f'<option value="{novo.pk}" selected>')
        self.enviar(parceiro=novo.pk)
        self.assertEqual(RegistroRegravacao.objects.get().parceiro, novo)

    def test_erros_aparecem_no_resumo_e_no_campo(self):
        r = self.enviar(cliente="", placa="", servico_chassi=None, servico_motor=None)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Corrija o que está indicado")
        self.assertContains(r, "Selecione o cliente indicado.")
        self.assertContains(r, "Informe a placa do veículo.")
        self.assertContains(r, "Marque pelo menos um serviço")
        self.assertFalse(RegistroRegravacao.objects.exists())

    def test_erro_de_recebimento_e_mostrado(self):
        r = self.enviar(recebimento_situacao="recebido", forma_pagamento="", data_recebimento="")
        self.assertContains(r, "Informe a forma de pagamento do recebimento.")
        self.assertContains(r, "Informe a data do recebimento.")

    def test_falha_ao_gravar_anexos_nao_salva_nada_avisa_e_registra_no_log(self):
        self.client.force_login(self.admin)
        with mock.patch("regravacoes.regras.salvar_anexos", side_effect=OSError("armazenamento fora do ar")), \
                self.assertLogs("vap", level="ERROR") as log:
            r = self.client.post(reverse("regravacao_novo"), self.dados_form(anexo_laudo_ecv=arquivo_pdf()))
        self.assertEqual(r.status_code, 200)                      # o formulário volta (não é erro 500)
        self.assertIn("Nada foi salvo", self.textos(r))
        self.assertIn("anexos", self.textos(r))
        self.assertEqual((RegistroRegravacao.objects.count(), AnexoRegravacao.objects.count()), (0, 0))
        self.assertTrue(any("Falha ao salvar regravação" in linha for linha in log.output))
        self.assertNotIn("REG1A23", " ".join(log.output))           # nada de dados do cadastro no log

    def test_funcionario_sem_permissao_nao_cadastra(self):
        self.client.force_login(self.func)
        r = self.client.post(reverse("regravacao_novo"), self.dados_form())
        self.assertIn(r.status_code, (302, 403))
        self.assertFalse(RegistroRegravacao.objects.exists())


class LogsDeProducaoTest(BaseRegravacaoTest):
    def test_erros_500_vao_para_a_saida_padrao(self):
        logs = settings.LOGGING
        self.assertIn("console", logs["handlers"])
        self.assertEqual(logs["loggers"]["django.request"]["handlers"], ["console"])
        self.assertEqual(logs["loggers"]["django.request"]["level"], "ERROR")
