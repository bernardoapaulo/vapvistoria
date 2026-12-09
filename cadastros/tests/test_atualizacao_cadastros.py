"""
Item 0 (cadastros que "não salvam"), Item 4 (cidade do parceiro) e Item 5 (telefone não obrigatório).
Todo formulário precisa MOSTRAR os erros de validação e dar uma mensagem de sucesso depois de salvar: o usuário nunca
fica sem saber se gravou.
"""
from datetime import date
from decimal import Decimal

from django.contrib.messages import get_messages
from django.urls import reverse

from atendimentos.tests.base import BaseAtendimentoTest
from cadastros.models import Cliente, Veiculo
from cadastros.tests.fabrica import criar_turma
from financeiro.models import CategoriaDespesa, Despesa
from regravacoes.models import Parceiro
from servicos.models import TipoServico


def mensagens(resposta):
    return [m.message for m in get_messages(resposta.wsgi_request)]


class TelefoneOpcionalTest(BaseAtendimentoTest):
    def setUp(self):
        self.client.force_login(self.admin)

    def test_cliente_sem_telefone_salva_e_as_telas_mostram_traco(self):
        r = self.client.post(reverse("cliente_novo"), {"nome": "Cliente Sem Telefone", "data_cadastro": "2026-01-10"})
        self.assertEqual(r.status_code, 302)
        c = Cliente.objects.get(nome="Cliente Sem Telefone")
        self.assertEqual(c.telefone, "")
        detalhe = self.client.get(c.get_absolute_url())
        self.assertContains(detalhe, "<dt>Telefone</dt><dd>—</dd>", html=True)
        self.assertContains(self.client.get(reverse("cliente_lista")), 'data-rotulo="Telefone">—')

    def test_parceiro_sem_telefone_salva(self):
        r = self.client.post(reverse("parceiro_novo"), {"nome": "Parceiro Sem Telefone", "ativo": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Parceiro.objects.get(nome="Parceiro Sem Telefone").telefone, "")
        self.assertContains(self.client.get(reverse("parceiro_lista")), 'data-rotulo="Telefone">—')

    def test_cliente_sem_telefone_aparece_nos_autocompletes_e_atendimentos(self):
        c = Cliente.objects.create(nome="Sem Fone Teste")
        self.assertEqual(str(c), "Sem Fone Teste")
        self.assertContains(self.client.get(reverse("atendimento_novo")), "Sem Fone Teste")
        self.assertContains(self.client.get(reverse("vip_novo")), "Sem Fone Teste")

    def test_migracao_nao_altera_dados_existentes(self):
        antes = Cliente.objects.get(pk=self.cliente.pk)
        self.assertEqual(antes.telefone, "1")


class CidadeDoParceiroTest(BaseAtendimentoTest):
    def setUp(self):
        self.client.force_login(self.admin)

    def salvar(self, nome, cidade):
        return self.client.post(reverse("parceiro_novo"), {"nome": nome, "cidade": cidade, "ativo": "on"})

    def test_cidade_e_padronizada_sem_duplicar_serra_e_serra(self):
        self.salvar("Parceiro A", "  SERRA ")
        self.salvar("Parceiro B", "serra")
        self.salvar("Parceiro C", "vila   velha")
        self.assertEqual(Parceiro.objects.get(nome="Parceiro A").cidade, "Serra")
        self.assertEqual(Parceiro.objects.get(nome="Parceiro B").cidade, "Serra")
        self.assertEqual(Parceiro.objects.get(nome="Parceiro C").cidade, "Vila Velha")
        self.assertEqual(Parceiro.objects.values("cidade").distinct().filter(cidade__istartswith="serra").count(), 1)

    def test_cidade_e_opcional_aparece_na_lista_no_detalhe_e_na_busca(self):
        self.salvar("Parceiro Cidade", "Cariacica")
        self.salvar("Parceiro Sem Cidade", "")
        p = Parceiro.objects.get(nome="Parceiro Cidade")
        self.assertEqual(Parceiro.objects.get(nome="Parceiro Sem Cidade").cidade, "")
        lista = self.client.get(reverse("parceiro_lista"))
        self.assertContains(lista, "Cariacica")
        self.assertContains(self.client.get(p.get_absolute_url()), "Cariacica")
        achados = self.client.get(reverse("parceiro_lista"), {"q": "cariacica"})
        self.assertContains(achados, "Parceiro Cidade")
        self.assertNotContains(achados, "Parceiro Sem Cidade")

    def test_cadastro_rapido_dentro_de_regravacoes_pede_a_cidade(self):
        self.assertContains(self.client.get(reverse("parceiro_novo"), {"next": "/regravacoes/novo/"}), 'name="cidade"')


class FormulariosMostramErrosEConfirmacaoTest(BaseAtendimentoTest):
    """Regressão do relato "os cadastros não salvam": erro visível quando inválido, mensagem quando salva."""

    def setUp(self):
        self.client.force_login(self.admin)

    def invalido(self, url, dados=None):
        r = self.client.post(url, dados or {})
        self.assertEqual(r.status_code, 200, url)                       # volta ao formulário (não redireciona em silêncio)
        self.assertContains(r, "campo__erro", msg_prefix=url)           # erro de campo visível
        self.assertIn("Não foi possível salvar", " ".join(mensagens(r)), url)

    def valido(self, url, dados, texto):
        r = self.client.post(url, dados)
        self.assertEqual(r.status_code, 302, url)
        self.assertIn(texto, " ".join(mensagens(r)), url)

    def test_cliente(self):
        self.invalido(reverse("cliente_novo"))
        self.valido(reverse("cliente_novo"), {"nome": "Novo Cliente", "data_cadastro": "2026-01-10"}, "sucesso")

    def test_veiculo(self):
        self.invalido(reverse("veiculo_novo"))
        self.valido(reverse("veiculo_novo"), {"placa": "AAA1B23", "marca": "Fiat", "modelo": "Uno", "ano": 2012, "cor": "Branco",
                                              "proprietario": self.cliente.pk}, "sucesso")
        self.assertTrue(Veiculo.objects.filter(placa="AAA1B23").exists())

    def test_veiculo_continua_exigindo_marca_modelo_ano_e_cor_no_formulario_normal(self):
        r = self.client.post(reverse("veiculo_novo"), {"placa": "AAA1B23", "proprietario": self.cliente.pk})
        for campo in ("marca", "modelo", "ano", "cor"):
            self.assertIn(campo, r.context["form"].errors)

    def test_servico(self):
        self.invalido(reverse("servico_novo"))
        self.valido(reverse("servico_novo"), {"nome": "Serviço Novo", "categoria": "consulta", "valor_padrao": "55.00", "ativo": "on"}, "sucesso")
        self.assertEqual(TipoServico.objects.get(nome="Serviço Novo").categoria, "consulta")

    def test_turma(self):
        self.invalido(reverse("turma_novo"))
        self.valido(reverse("turma_novo"), {"nome": "Turma Nova", "curso_outro": "Curso X", "data_inicio": "2026-03-01",
                                            "status": "planejada"}, "")

    def test_parceiro(self):
        self.invalido(reverse("parceiro_novo"))
        r = self.client.post(reverse("parceiro_novo"), {"nome": "Parceiro Novo", "ativo": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("Parceiro cadastrado", " ".join(mensagens(r)))

    def test_regravacao(self):
        r = self.client.post(reverse("regravacao_novo"), {"cliente": "", "placa": ""})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "campo__erro")
        self.assertIn("Não foi possível salvar", " ".join(mensagens(r)))

    def test_despesa(self):
        self.invalido(reverse("despesa_novo"))
        cat = CategoriaDespesa.objects.create(nome="Categoria de Teste")
        self.valido(reverse("despesa_novo"), {"descricao": "Despesa", "categoria": cat.pk, "valor": "10.00",
                                              "vencimento": date.today().isoformat()}, "Despesa registrada")
        self.assertEqual(Despesa.objects.get().valor, Decimal("10.00"))
