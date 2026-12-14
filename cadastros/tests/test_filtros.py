"""Filtros das listas de Alunos e de Turmas: cada um, as combinações, a URL, as etiquetas e a paginação."""
import csv
import io
from datetime import date

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse

from cadastros import certificados
from cadastros.models import Aluno, Turma
from cadastros.tests.fabrica import criar_aluno, criar_turma
from cadastros.tests.test_certificados import BaseCertificadoTest, pdf_valido
from servicos.models import TipoServico


class BaseFiltroTest(BaseCertificadoTest):
    def setUp(self):
        super().setUp()
        self.curso = TipoServico.objects.create(nome="Curso Veicular", categoria="capacitacao", valor_padrao="900")
        self.t1 = criar_turma("Turma 01", data_inicio=date(2026, 1, 10), data_termino=date(2026, 2, 10),
                              status="concluida", instrutor="Instrutor Alves", curso=self.curso, curso_outro="")
        self.t2 = criar_turma("Turma 02", data_inicio=date(2026, 5, 10), data_termino=date(2026, 6, 10),
                              status="em_andamento", instrutor="Instrutora Lima", curso_outro="Outro curso")
        self.t3 = criar_turma("Turma 03", data_inicio=date(2026, 9, 1), status="planejada", instrutor="Instrutor Alves", curso_outro="Reciclagem")
        self.ana = criar_aluno("Ana Souza", celular="11-1111", email="ana@exemplo.com", turma=self.t1, cidade="Serra", bairro="Centro",
                               data_cadastro=date(2026, 1, 5))
        self.bia = criar_aluno("Bia Lima", celular="22-2222", turma=self.t1, cidade="Serra", bairro="Jardim", data_cadastro=date(2026, 3, 5))
        self.caio = criar_aluno("Caio Reis", celular="33-3333", turma=self.t2, cidade="Vitória", bairro="Centro", data_cadastro=date(2026, 5, 5))
        self.duda = criar_aluno("Duda Melo", celular="44-4444", turma=self.t3, cidade="Vila Velha", bairro="Praia", data_cadastro=date(2026, 9, 5))
        self.outro = TipoServico.objects.create(nome="Reciclagem Teste", categoria="capacitacao", valor_padrao="0")
        for aluno, curso, situacao in ((self.ana, self.curso, "aprovado"), (self.bia, self.curso, "inscrito"),
                                       (self.caio, self.outro, "inscrito"), (self.duda, None, "interessado")):
            Aluno.objects.filter(pk=aluno.pk).update(curso=curso, situacao=situacao)
        certificados.anexar(self.ana, {"conteudo": pdf_valido(), "content_type": "application/pdf", "nome_original": "c.pdf"}, self.admin)
        certificados.anexar(self.caio, {"conteudo": pdf_valido(), "content_type": "application/pdf", "nome_original": "c.pdf"}, self.admin)

    def alunos(self, **filtros):
        return sorted(a.nome for a in self.client.get(reverse("aluno_lista"), filtros).context["object_list"])

    def turmas(self, **filtros):
        return sorted(t.nome for t in self.client.get(reverse("turma_lista"), filtros).context["object_list"])


class FiltrosDeAlunosTest(BaseFiltroTest):
    def test_sem_filtros_lista_todos(self):
        self.assertEqual(len(self.alunos()), 5)       # os 4 + "Maria da Silva" do setUp base

    def test_busca_por_nome_telefone_email_cidade_e_bairro(self):
        self.assertEqual(self.alunos(q="ana"), ["Ana Souza"])
        self.assertEqual(self.alunos(q="22-2222"), ["Bia Lima"])
        self.assertEqual(self.alunos(q="ana@exemplo"), ["Ana Souza"])
        self.assertEqual(self.alunos(q="vila velha"), ["Duda Melo"])
        self.assertEqual(self.alunos(q="Praia"), ["Duda Melo"])
        self.assertEqual(self.alunos(q="Serra"), ["Ana Souza", "Bia Lima"])

    def test_por_turma(self):
        self.assertEqual(self.alunos(turma=self.t1.pk), ["Ana Souza", "Bia Lima"])

    def test_cidade_e_bairro_deixaram_de_ser_filtros(self):
        self.assertEqual(len(self.alunos(cidade="Serra", bairro="Centro")), 5)     # endereço antigo na URL é ignorado
        pagina = self.client.get(reverse("aluno_lista"))
        self.assertNotContains(pagina, 'name="cidade"')
        self.assertNotContains(pagina, 'name="bairro"')

    def test_por_curso_e_sem_curso(self):
        self.assertEqual(self.alunos(curso=self.curso.pk), ["Ana Souza", "Bia Lima"])
        self.assertEqual(self.alunos(curso="sem"), ["Duda Melo", "Maria da Silva"])

    def test_por_situacao_inclui_interessado(self):
        self.assertEqual(self.alunos(situacao="interessado"), ["Duda Melo"])
        self.assertEqual(self.alunos(situacao="aprovado"), ["Ana Souza"])

    def test_por_periodo_de_cadastro(self):
        self.assertEqual(self.alunos(de="2026-03-01", ate="2026-05-31"), ["Bia Lima", "Caio Reis"])
        self.assertEqual(self.alunos(campo_data="cadastro", de="2026-09-01"), ["Duda Melo", "Maria da Silva"])

    def test_por_periodo_de_inicio_ou_termino_da_turma(self):
        self.assertEqual(self.alunos(campo_data="turma_inicio", de="2026-05-01", ate="2026-05-31"), ["Caio Reis"])
        self.assertEqual(self.alunos(campo_data="turma_termino", de="2026-02-01", ate="2026-02-28"), ["Ana Souza", "Bia Lima"])

    def test_por_status_da_turma(self):
        self.assertEqual(self.alunos(status_turma="em_andamento"), ["Caio Reis"])
        self.assertEqual(self.alunos(status_turma="planejada"), ["Duda Melo", "Maria da Silva"])

    def test_por_certificado(self):
        self.assertEqual(self.alunos(certificado="com"), ["Ana Souza", "Caio Reis"])
        self.assertEqual(self.alunos(certificado="sem"), ["Bia Lima", "Duda Melo", "Maria da Silva"])

    def test_combinacoes(self):
        self.assertEqual(self.alunos(turma=self.t1.pk, certificado="sem"), ["Bia Lima"])
        self.assertEqual(self.alunos(status_turma="concluida", curso=self.curso.pk, certificado="com", q="ana"), ["Ana Souza"])
        self.assertEqual(self.alunos(turma=self.t1.pk, curso=self.outro.pk), [])

    def test_ordenacao(self):
        nomes = lambda ordem: [a.nome for a in self.client.get(reverse("aluno_lista"), {"ordem": ordem}).context["object_list"]]
        self.assertEqual(nomes("nome")[:2], ["Ana Souza", "Bia Lima"])
        self.assertEqual(nomes("-data_cadastro")[0], "Maria da Silva")        # cadastrada hoje
        self.assertEqual(nomes("data_cadastro")[0], "Ana Souza")

    def test_valor_invalido_e_ignorado_sem_quebrar(self):
        resposta = self.client.get(reverse("aluno_lista"), {"turma": "abc", "de": "lixo", "certificado": "talvez", "ordem": "x"})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(len(resposta.context["object_list"]), 5)

    def test_etiquetas_dos_filtros_ativos_contagem_e_limpar(self):
        pagina = self.client.get(reverse("aluno_lista"), {"situacao": "inscrito", "certificado": "sem", "q": "bia"})
        self.assertContains(pagina, "Situação na turma: <strong>Inscrito</strong>")
        self.assertContains(pagina, "Certificado: <strong>Sem certificado</strong>")
        self.assertContains(pagina, "Busca: <strong>bia</strong>")
        self.assertContains(pagina, "1 resultado")
        self.assertContains(pagina, "Limpar filtros")
        self.assertContains(pagina, "3 ativos")
        sem_filtro = self.client.get(reverse("aluno_lista"))
        self.assertNotContains(sem_filtro, "Filtros ativos")
        self.assertContains(sem_filtro, "5 resultados")

    def test_etiqueta_remove_so_o_proprio_filtro(self):
        etiquetas = self.client.get(reverse("aluno_lista"), {"situacao": "inscrito", "certificado": "sem"}).context["etiquetas"]
        remover = {e["rotulo"]: e["remover"] for e in etiquetas}
        self.assertEqual(remover["Situação na turma"], "?certificado=sem")
        self.assertEqual(remover["Certificado"], "?situacao=inscrito")

    def test_painel_de_filtros_recolhivel_abre_quando_ha_filtro(self):
        self.assertNotContains(self.client.get(reverse("aluno_lista")), "data-filtros open")
        self.assertContains(self.client.get(reverse("aluno_lista"), {"situacao": "inscrito"}), "data-filtros open")
        self.assertContains(self.client.get(reverse("aluno_lista")), "<details")


class PaginacaoMantemFiltrosTest(BaseCertificadoTest):
    def test_paginacao_preserva_os_filtros(self):
        turma = criar_turma("Turma Grande")
        for i in range(settings.ITENS_POR_PAGINA + 3):
            criar_aluno(f"Aluno {i:03d}", turma=turma, situacao="reprovado")
        criar_aluno("Fora do Filtro", turma=turma)
        filtros = {"situacao": "reprovado", "turma": turma.pk}
        r = self.client.get(reverse("aluno_lista"), filtros)
        self.assertEqual(r.context["paginator"].count, settings.ITENS_POR_PAGINA + 3)
        self.assertTrue(r.context["is_paginated"])
        self.assertIn("situacao=reprovado", r.context["querystring"])
        self.assertContains(r, "page=2")
        pagina2 = self.client.get(reverse("aluno_lista"), {**filtros, "page": 2})
        self.assertEqual(len(pagina2.context["object_list"]), 3)
        self.assertTrue(all(a.situacao == "reprovado" for a in pagina2.context["object_list"]))


class FiltrosDeTurmasTest(BaseFiltroTest):
    def test_sem_filtros(self):
        self.assertEqual(len(self.turmas()), 4)       # inclui "Turma 05/2026" do setUp base

    def test_busca_por_nome(self):
        self.assertEqual(self.turmas(q="Turma 02"), ["Turma 02"])

    def test_por_status(self):
        self.assertEqual(self.turmas(status="concluida"), ["Turma 01"])

    def test_por_data_exata_de_inicio_e_de_termino(self):
        self.assertEqual(self.turmas(inicio="2026-05-10"), ["Turma 02"])
        self.assertEqual(self.turmas(termino="2026-02-10"), ["Turma 01"])
        self.assertEqual(self.turmas(inicio="2026-05-10", termino="2026-02-10"), [])
        pagina = self.client.get(reverse("turma_lista"))
        for antigo in ("inicio_de", "inicio_ate", "termino_de", "termino_ate", "instrutor"):
            self.assertNotContains(pagina, f'name="{antigo}"')
        self.assertContains(self.client.get(reverse("turma_lista"), {"inicio": "2026-05-10"}), "Limpar data")

    def test_por_curso_dos_alunos(self):
        self.assertEqual(self.turmas(curso=self.curso.pk), ["Turma 01"])
        self.assertEqual(self.turmas(curso=self.outro.pk), ["Turma 02"])

    def test_por_quantidade_de_alunos(self):
        self.assertEqual(self.turmas(alunos_min=2), ["Turma 01"])
        self.assertEqual(self.turmas(alunos_max=0), [])
        self.assertEqual(self.turmas(alunos_min=1, alunos_max=1), ["Turma 02", "Turma 03", "Turma 05/2026"])

    def test_com_certificados_pendentes(self):
        # Turma 01: 2 alunos, 1 certificado (pendente); Turma 02: 1 aluno com certificado (nada pendente)
        self.assertEqual(self.turmas(pendentes="1"), ["Turma 01", "Turma 03", "Turma 05/2026"])

    def test_combinacoes(self):
        self.assertEqual(self.turmas(inicio="2026-09-01", status="planejada"), ["Turma 03"])
        self.assertEqual(self.turmas(pendentes="1", alunos_min=2), ["Turma 01"])

    def test_contagens_por_agregacao_em_poucas_consultas(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as consultas:      # sessão, usuário, permissões, total e página
            self.client.get(reverse("turma_lista"))
        for i in range(10):
            criar_turma(f"Mais {i}")
        with CaptureQueriesContext(connection) as depois:
            self.client.get(reverse("turma_lista"))
        self.assertEqual(len(depois), len(consultas))             # mais turmas não geram mais consultas

    def test_contagens_na_lista(self):
        turma = {t.nome: t for t in self.client.get(reverse("turma_lista")).context["object_list"]}["Turma 01"]
        self.assertEqual((turma.total_alunos, turma.com_certificado, turma.pendentes), (2, 1, 1))

    def test_etiquetas_e_paginacao_de_turmas(self):
        pagina = self.client.get(reverse("turma_lista"), {"status": "concluida", "pendentes": "1"})
        self.assertContains(pagina, "Status: <strong>Concluída</strong>")
        self.assertContains(pagina, "Com certificados pendentes: <strong>Sim</strong>")
        for i in range(settings.ITENS_POR_PAGINA + 2):
            criar_turma(f"Extra {i:03d}", status="concluida")
        r = self.client.get(reverse("turma_lista"), {"status": "concluida"})
        self.assertIn("status=concluida", r.context["querystring"])
        self.assertEqual(len(self.client.get(reverse("turma_lista"), {"status": "concluida", "page": 2}).context["object_list"]), 3)


class ExportarAlunosTest(BaseFiltroTest):
    def baixar(self, **filtros):
        resposta = self.client.get(reverse("aluno_exportar"), filtros)
        texto = resposta.content.decode("utf-8-sig")
        return resposta, list(csv.reader(io.StringIO(texto), delimiter=";"))

    def test_exporta_a_lista_filtrada_para_o_excel_sem_dados_sensiveis(self):
        resposta, linhas = self.baixar(curso=self.curso.pk)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("text/csv", resposta["Content-Type"])
        self.assertEqual(linhas[0][:3], ["Nome", "Celular", "E-mail"])
        self.assertEqual(sorted(l[0] for l in linhas[1:]), ["Ana Souza", "Bia Lima"])
        self.assertNotIn("CPF", linhas[0])
        self.assertNotIn("529.982", resposta.content.decode("utf-8-sig"))
        self.assertEqual({l[0]: l[-1] for l in linhas[1:]}, {"Ana Souza": "Anexado", "Bia Lima": "Ainda não anexado"})

    def test_texto_que_parece_formula_e_neutralizado(self):
        criar_aluno("=SOMA(1;1)", turma=self.t1)
        _, linhas = self.baixar(q="SOMA")
        self.assertEqual(linhas[1][0], "'=SOMA(1;1)")

    def test_so_quem_tem_permissao_exporta(self):
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(reverse("aluno_exportar")).status_code, 403)
