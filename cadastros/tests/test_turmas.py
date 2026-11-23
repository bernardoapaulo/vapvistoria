"""Turmas, endereço padronizado do aluno e a regra "todo aluno tem turma"."""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cadastros.models import Aluno, Turma
from cadastros.tests.fabrica import criar_aluno, criar_turma
from cadastros.tests.test_alunos import dados_aluno
from cadastros.textos import canonico, padronizar_nome_proprio
from contas.permissoes import ADMINISTRADOR
from servicos.models import TipoServico


def dados_turma(**extra):
    dados = {"nome": "Turma 10/2026", "curso_outro": "Curso X", "data_inicio": "2026-02-01", "data_termino": "2026-03-01",
             "status": "planejada", "vagas": "", "carga_horaria": "", "instrutor": "", "local": "", "dias_horario": ""}
    dados.update(extra)
    return dados


class BaseTurmaTest(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.client.force_login(self.admin)


class TurmaCadastroTest(BaseTurmaTest):
    def test_cria_turma_e_guarda_quem_criou(self):
        self.client.post(reverse("turma_novo"), dados_turma())
        turma = Turma.objects.get()
        self.assertEqual((turma.nome, turma.criado_por, turma.origem), ("Turma 10/2026", self.admin, "manual"))
        self.assertIsNotNone(turma.criado_em)
        self.assertIsNotNone(turma.atualizado_em)

    def test_nome_unico(self):
        criar_turma("Turma 10/2026")
        resposta = self.client.post(reverse("turma_novo"), dados_turma())
        self.assertContains(resposta, "Já existe uma turma com este nome")
        self.assertEqual(Turma.objects.count(), 1)

    def test_termino_nao_pode_ser_anterior_ao_inicio(self):
        resposta = self.client.post(reverse("turma_novo"), dados_turma(data_inicio="2026-03-10", data_termino="2026-03-01"))
        self.assertContains(resposta, "não pode ser anterior à data de início")
        self.assertEqual(Turma.objects.count(), 0)
        with self.assertRaises(ValidationError):
            Turma(nome="X", data_inicio=date(2026, 3, 10), data_termino=date(2026, 3, 1)).full_clean()

    def test_termino_igual_ou_vazio_vale(self):
        self.client.post(reverse("turma_novo"), dados_turma(nome="Mesmo dia", data_inicio="2026-03-01", data_termino="2026-03-01"))
        self.client.post(reverse("turma_novo"), dados_turma(nome="Sem término", data_termino=""))
        self.assertEqual(Turma.objects.count(), 2)

    def test_exige_curso_do_servico_ou_texto(self):
        resposta = self.client.post(reverse("turma_novo"), dados_turma(curso_outro=""))
        self.assertContains(resposta, "Informe o curso")
        curso = TipoServico.objects.create(nome="Curso Veicular", categoria="capacitacao", valor_padrao="900")
        self.client.post(reverse("turma_novo"), dados_turma(curso_outro="", curso=curso.pk))
        self.assertEqual(Turma.objects.get().curso_nome, "Curso Veicular")

    def test_so_oferece_servicos_de_capacitacao_como_curso(self):
        TipoServico.objects.create(nome="Vistoria", categoria="vistoria_cautelar", valor_padrao="250")
        capacitacao = TipoServico.objects.create(nome="Curso Veicular", categoria="capacitacao", valor_padrao="900")
        opcoes = list(self.client.get(reverse("turma_novo")).context["form"].fields["curso"].queryset)
        self.assertEqual(opcoes, [capacitacao])

    def test_aviso_de_datas_incompativeis_com_o_status_nao_bloqueia(self):
        futura = Turma(nome="F", data_inicio=timezone.localdate() + timedelta(days=5), status="em_andamento")
        self.assertIn("ainda não chegou", futura.aviso_datas)
        passada = Turma(nome="P", data_inicio=timezone.localdate() - timedelta(days=5), status="planejada")
        self.assertIn("já passou", passada.aviso_datas)
        self.assertEqual(Turma(nome="O", data_inicio=timezone.localdate(), status="em_andamento").aviso_datas, "")
        self.client.post(reverse("turma_novo"), dados_turma(status="em_andamento", data_inicio="2099-01-01", data_termino="2099-02-01"))
        self.assertEqual(Turma.objects.count(), 1)

    def test_turma_antiga_com_datas_aproximadas(self):
        self.client.post(reverse("turma_novo"), dados_turma(nome="Turma 2019", data_inicio="2019-03-01", data_termino="",
                                                          datas_aproximadas="on", status="concluida"))
        self.assertTrue(Turma.objects.get().datas_aproximadas)

    def test_nova_turma_volta_para_o_formulario_do_aluno_com_a_turma_escolhida(self):
        destino = reverse("aluno_novo")
        resposta = self.client.post(f"{reverse('turma_novo')}?next={destino}", dados_turma())
        turma = Turma.objects.get()
        self.assertRedirects(resposta, f"{destino}?turma={turma.pk}")
        pagina = self.client.get(f"{destino}?turma={turma.pk}")
        self.assertEqual(pagina.context["form"].initial["turma"], turma.pk)

    def test_retorno_so_aceita_enderecos_do_proprio_site(self):
        resposta = self.client.post(f"{reverse('turma_novo')}?next=https://exemplo.com/x", dados_turma())
        self.assertNotIn("exemplo.com", resposta["Location"])


class AlunoExigeTurmaTest(BaseTurmaTest):
    def test_cadastro_sem_turma_e_recusado(self):
        resposta = self.client.post(reverse("aluno_novo"), dados_aluno(turma=""))
        self.assertContains(resposta, "Selecione a turma do aluno")
        self.assertEqual(Aluno.objects.count(), 0)

    def test_cadastro_com_turma_funciona_e_o_banco_tambem_exige(self):
        self.client.post(reverse("aluno_novo"), dados_aluno())
        self.assertEqual(Aluno.objects.get().turma.nome, "Turma de Teste")
        with self.assertRaises(Exception):
            Aluno.objects.create(nome="Sem Turma", celular="1", turma=None)

    def test_turma_provisoria_so_aparece_para_quem_ja_esta_nela(self):
        provisoria = Turma.objects.create(nome="Sem turma (migração)", data_inicio=date(2026, 1, 1), provisoria=True)
        aluno = criar_aluno(turma=provisoria)
        normal = criar_turma("Turma Normal")
        novo = self.client.get(reverse("aluno_novo")).context["form"].fields["turma"].queryset
        self.assertIn(normal, novo)
        self.assertNotIn(provisoria, novo)
        editar = self.client.get(reverse("aluno_editar", args=[aluno.pk])).context["form"].fields["turma"].queryset
        self.assertIn(provisoria, editar)

    def test_aviso_na_lista_para_regularizar_os_alunos_da_turma_provisoria(self):
        provisoria = Turma.objects.create(nome="Sem turma (migração)", data_inicio=date(2026, 1, 1), provisoria=True)
        criar_aluno("Aluno Antigo", turma=provisoria)
        criar_aluno("Aluno Novo", turma=criar_turma("Turma Normal"))
        pagina = self.client.get(reverse("aluno_lista"))
        self.assertContains(pagina, "1 aluno sem turma definida")
        nomes = [a.nome for a in self.client.get(reverse("aluno_lista"), {"provisoria": "1"}).context["object_list"]]
        self.assertEqual(nomes, ["Aluno Antigo"])


class TurmaComAlunosTest(BaseTurmaTest):
    def setUp(self):
        super().setUp()
        self.turma = criar_turma("Turma A", vagas=1)
        self.outra = criar_turma("Turma B")
        self.a1 = criar_aluno("Ana", turma=self.turma)

    def test_turma_com_alunos_nao_pode_ser_excluida(self):
        pagina = self.client.get(reverse("turma_excluir", args=[self.turma.pk]))
        self.assertContains(pagina, "não pode ser excluída")
        resposta = self.client.post(reverse("turma_excluir", args=[self.turma.pk]), follow=True)
        self.assertContains(resposta, "tem 1 aluno(s) e não pode ser excluída")
        self.assertTrue(Turma.objects.filter(pk=self.turma.pk).exists())
        with self.assertRaises(ProtectedError):
            self.turma.delete()                                   # o banco também protege

    def test_turma_vazia_pode_ser_excluida(self):
        self.client.post(reverse("turma_excluir", args=[self.outra.pk]))
        self.assertFalse(Turma.objects.filter(pk=self.outra.pk).exists())

    def test_aluno_com_atendimento_nao_pode_ser_excluido(self):
        from atendimentos.models import Atendimento
        curso = TipoServico.objects.create(nome="Curso", categoria="capacitacao", valor_padrao="900")
        Atendimento.objects.create(tipo_servico=curso, aluno=self.a1, valor_cobrado="900")
        resposta = self.client.post(reverse("aluno_excluir", args=[self.a1.pk]), follow=True)
        self.assertContains(resposta, "não pode ser excluído")
        self.assertTrue(Aluno.objects.filter(pk=self.a1.pk).exists())

    def test_detalhe_lista_alunos_e_contagem(self):
        criar_aluno("Bia", turma=self.turma)
        ctx = self.client.get(self.turma.get_absolute_url()).context
        self.assertEqual((ctx["total_alunos"], ctx["pendentes"], ctx["vagas_excedidas"]), (2, 2, 1))
        self.assertContains(self.client.get(self.turma.get_absolute_url()), "Alunos da turma (2)")

    def test_aviso_de_vagas_ao_cadastrar_aluno_nao_bloqueia(self):
        resposta = self.client.post(reverse("aluno_novo"), dados_aluno(turma=self.turma.pk), follow=True)
        self.assertContains(resposta, "tem 2 alunos para 1 vaga(s)")
        self.assertEqual(self.turma.alunos.count(), 2)

    def test_sem_excesso_nao_ha_aviso(self):
        resposta = self.client.post(reverse("aluno_novo"), dados_aluno(turma=self.outra.pk), follow=True)
        self.assertNotContains(resposta, "vaga(s)")

    def test_mover_aluno_para_outra_turma(self):
        resposta = self.client.post(reverse("turma_aluno_mover", args=[self.turma.pk, self.a1.pk]), {"destino": self.outra.pk}, follow=True)
        self.assertContains(resposta, "foi movido para a turma Turma B")
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.turma, self.outra)

    def test_mover_exige_destino_valido_e_nunca_para_a_provisoria(self):
        provisoria = Turma.objects.create(nome="Sem turma (migração)", data_inicio=date(2026, 1, 1), provisoria=True)
        for destino in ("", "9999", provisoria.pk, self.turma.pk):
            self.client.post(reverse("turma_aluno_mover", args=[self.turma.pk, self.a1.pk]), {"destino": destino})
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.turma, self.turma)

    def test_nao_move_aluno_de_outra_turma_por_esta_rota(self):
        resposta = self.client.post(reverse("turma_aluno_mover", args=[self.outra.pk, self.a1.pk]), {"destino": self.turma.pk})
        self.assertEqual(resposta.status_code, 404)

    def test_adicionar_aluno_existente_a_turma(self):
        b = criar_aluno("Bia", turma=self.outra)
        self.client.post(reverse("turma_aluno_adicionar", args=[self.turma.pk]), {"aluno": b.pk})
        b.refresh_from_db()
        self.assertEqual(b.turma, self.turma)
        self.assertContains(self.client.post(reverse("turma_aluno_adicionar", args=[self.turma.pk]), {"aluno": ""}, follow=True), "Escolha o aluno")

    def test_acoes_de_mover_e_adicionar_so_aceitam_post(self):
        self.assertEqual(self.client.get(reverse("turma_aluno_mover", args=[self.turma.pk, self.a1.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse("turma_aluno_adicionar", args=[self.turma.pk])).status_code, 405)


class EnderecoDoAlunoTest(BaseTurmaTest):
    def test_padroniza_texto(self):
        self.assertEqual(padronizar_nome_proprio("  são   josé  DOS pinhais "), "São José dos Pinhais")
        self.assertEqual(padronizar_nome_proprio("SERRA"), "Serra")
        self.assertEqual(padronizar_nome_proprio(""), "")

    def test_nao_duplica_serra_e_serra(self):
        self.client.post(reverse("aluno_novo"), dados_aluno(cidade="Serra", bairro="Centro"))
        self.client.post(reverse("aluno_novo"), dados_aluno(cpf="111.444.777-35", nome="Outro", cidade="  serra ", bairro="CENTRO"))
        self.assertEqual(set(Aluno.objects.values_list("cidade", flat=True)), {"Serra"})
        self.assertEqual(set(Aluno.objects.values_list("bairro", flat=True)), {"Centro"})

    def test_ignora_acento_e_caixa_ao_reaproveitar_a_grafia_existente(self):
        criar_aluno("A", cidade="São José")
        self.assertEqual(canonico(Aluno, "cidade", "sao   JOSE"), "São José")
        self.assertEqual(canonico(Aluno, "cidade", "Vitória"), "Vitória")

    def test_campos_novos_sao_opcionais_e_aparecem_no_detalhe_e_na_lista(self):
        aluno = criar_aluno("Sem Endereço")                      # sem cidade, bairro nem número
        self.assertEqual((aluno.cidade, aluno.bairro, aluno.numero), ("", "", ""))
        self.client.post(reverse("aluno_novo"), dados_aluno(numero="120", bairro="Jardim Modelo", cidade="Cidade Modelo"))
        novo = Aluno.objects.get(nome="Aluna Teste")
        detalhe = self.client.get(novo.get_absolute_url())
        for texto in ("Rua/logradouro", "120", "Jardim Modelo", "Cidade Modelo"):
            self.assertContains(detalhe, texto)
        self.assertContains(self.client.get(reverse("aluno_lista")), "Cidade Modelo / Jardim Modelo")

    def test_formulario_sugere_cidades_e_bairros_ja_usados(self):
        criar_aluno("A", cidade="Serra", bairro="Centro")
        pagina = self.client.get(reverse("aluno_novo"))
        self.assertContains(pagina, '<option value="Serra">')
        self.assertContains(pagina, '<option value="Centro">')
        self.assertContains(pagina, 'list="lista-cidades"')

    def test_nada_de_cliente_vinculado_nas_telas(self):
        aluno = criar_aluno("A")
        for url in (reverse("aluno_novo"), aluno.get_absolute_url(), reverse("aluno_lista")):
            self.assertNotContains(self.client.get(url), "Cliente vinculado")
        self.assertNotIn("cliente", self.client.get(reverse("aluno_novo")).context["form"].fields)
