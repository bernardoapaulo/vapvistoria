"""
Curso e carga horária no aluno (com a cópia do histórico), filtro de CPF, situação "Interessado", certificado em PDF,
dados da empresa nos cabeçalhos e listas com turma de cursos misturados. Só dados FICTÍCIOS.
"""
from datetime import date
from io import BytesIO, StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader

from cadastros import catalogo_cursos, certificado_pdf, cursos
from cadastros.models import Aluno, CertificadoEmitido, Turma
from cadastros.tests.fabrica import criar_aluno, criar_turma, curso_de_teste, liberar_certificado
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO
from regravacoes.models import ConfiguracaoEmpresa


def paginas(conteudo):
    return [p.extract_text() for p in PdfReader(BytesIO(conteudo)).pages]


class Base(TestCase):
    def setUp(self):
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.func = usuarios.create_user("func")
        self.func.groups.add(Group.objects.get(name=FUNCIONARIO))
        cfg = ConfiguracaoEmpresa.obter()
        cfg.razao_social, cfg.cnpj, cfg.cidade = "Empresa de Teste Ltda", "11.222.333/0001-81", "Cidade Teste - UF"
        cfg.endereco, cfg.telefones, cfg.email = "Rua de Teste, 1", "(11) 3000-0000", "contato@exemplo.com"
        cfg.nome_centro, cfg.instrutor_nome, cfg.instrutor_qualificacao = "Centro de Teste Ltda", "Instrutor de Teste", "Esp. Teste"
        cfg.save()
        self.formacao = curso_de_teste("Formação em Vistoria Veicular", 20, "CFVV")
        self.reciclagem = curso_de_teste("Reciclagem em Vistoria Veicular", 10, "CRVV", "I - Introdução\n- Item de teste")
        self.turma = criar_turma("Turma de Teste", data_inicio=date(2026, 11, 28), data_termino=date(2026, 11, 29))
        self.client.force_login(self.admin)

    def aluno(self, nome="Aluna Fictícia de Teste", curso=None, **extra):
        curso = curso or self.reciclagem
        dados = {"cpf": "111.444.777-35", "identidade": "1234567", "curso": curso, "carga_horaria": curso.carga_horaria}
        dados.update(extra)
        return criar_aluno(nome, turma=self.turma, **dados)


class CopiaDoCursoDaTurmaTest(TestCase):
    """A cópia do curso e da carga horária da turma para cada aluno: simulação e gravação."""

    def setUp(self):
        antiga = criar_turma("Turma Antiga", curso_outro="Reciclagem em Vistoria Veicular", carga_horaria=12)
        mista = criar_turma("Turma Mista", curso_outro="", tipo_curso="ambos")
        self.a = criar_aluno("Aluno Antigo", turma=antiga)
        self.sem = criar_aluno("Aluno Da Turma Mista", turma=mista)
        self.ja = criar_aluno("Aluno Já Preenchido", turma=antiga, carga_horaria=30)

    def rodar(self, *args):
        saida = StringIO()
        call_command("copiar_curso_para_alunos", *args, stdout=saida)
        return saida.getvalue()

    def test_simulacao_nao_grava_nada(self):
        texto = self.rodar()
        self.assertIn("Simulação", texto)
        self.assertNotIn("Aluno Antigo", texto)                        # só contagens, sem nomes
        self.assertFalse(Aluno.objects.filter(curso__isnull=False).exists())

    def test_gravacao_so_preenche_o_vazio_e_nao_apaga_a_turma(self):
        self.rodar("--gravar")
        self.a.refresh_from_db(), self.sem.refresh_from_db(), self.ja.refresh_from_db()
        self.assertEqual((self.a.curso.nome, self.a.carga_horaria), (catalogo_cursos.RECICLAGEM, 12))
        self.assertIsNone(self.sem.curso)
        self.assertEqual(self.ja.carga_horaria, 30)
        self.assertEqual(Turma.objects.get(nome="Turma Antiga").carga_horaria, 12)
        self.assertIn("0 aluno(s) atualizados", self.rodar("--gravar"))      # rodar de novo não muda nada


class CargaPorAlunoTest(Base):
    def test_a_carga_vem_do_curso_e_pode_ser_diferente_por_aluno(self):
        dados = {"turma": self.turma.pk, "curso": self.formacao.pk, "nome": "Aluno Novo", "cpf": "529.982.247-25",
                 "data_nascimento": "2000-01-01", "sexo": "F", "celular": "1", "endereco": "Rua A", "cep": "29000-000",
                 "data_cadastro": "2026-01-01"}
        self.client.post(reverse("aluno_novo"), dados)
        self.client.post(reverse("aluno_novo"), {**dados, "nome": "Outro", "cpf": "111.444.777-35", "carga_horaria": "24"})
        self.assertEqual(sorted(Aluno.objects.values_list("carga_horaria", flat=True)), [20, 24])


class FiltroCpfTest(Base):
    def setUp(self):
        super().setUp()
        self.aluno("Ana Teste")
        self.aluno("Bia Teste", cpf="529.982.247-25")

    def nomes(self):
        return [a.nome for a in self.client.get(reverse("aluno_lista")).context["object_list"]]

    def test_com_e_sem_pontuacao_e_por_pedaco_sem_cpf_na_url(self):
        for digitado in ("529.982.247-25", "52998224725", "982.247"):
            resposta = self.client.post(reverse("aluno_filtro_cpf"), {"cpf": digitado, "voltar": reverse("aluno_lista")})
            self.assertEqual(resposta["Location"], reverse("aluno_lista"))       # o CPF não vai para o endereço
            self.assertEqual(self.nomes(), ["Bia Teste"], digitado)
        self.client.post(reverse("aluno_filtro_cpf"), {"cpf": ""})
        self.assertEqual(self.nomes(), ["Ana Teste", "Bia Teste"])

    def test_cpf_na_url_e_ignorado(self):
        r = self.client.get(reverse("aluno_lista"), {"cpf": "529", "q": "529.982.247-25"})
        self.assertEqual(list(r.context["object_list"]), [])                     # a busca geral não procura CPF

    def test_funcionario_nao_usa_o_filtro_nem_ve_a_coluna(self):
        self.client.force_login(self.func)
        self.assertEqual(self.client.post(reverse("aluno_filtro_cpf"), {"cpf": "529"}).status_code, 403)

    def test_nao_volta_para_outro_site(self):
        r = self.client.post(reverse("aluno_filtro_cpf"), {"cpf": "1", "voltar": "https://exemplo.invalid/x"})
        self.assertEqual(r["Location"], reverse("aluno_lista"))


class InteressadoTest(Base):
    def test_fica_fora_das_listas_e_do_certificado(self):
        aprovado = self.aluno("Ana Teste", situacao="aprovado")
        interessado = self.aluno("Igor Interessado Teste", situacao="interessado", cpf="529.982.247-25")
        self.assertEqual(cursos.alunos_ativos(self.turma), [aprovado])
        self.assertEqual(cursos.alunos_aprovados(self.turma), [aprovado])
        liberar_certificado(interessado)                                       # só o comprovante...
        Aluno.objects.filter(pk=interessado.pk).update(situacao="interessado")  # ...sem estar aprovado
        self.assertEqual(self.client.get(reverse("aluno_certificado_gerar", args=[interessado.pk])).status_code, 403)


class CertificadoTest(Base):
    def url(self, aluno):
        return reverse("aluno_certificado_gerar", args=[aluno.pk])

    def gerar(self, aluno, **dados):
        resposta = self.client.post(self.url(aluno), {"data": "2026-11-29", "com_numero": "on", "com_verso": "on", **dados})
        self.assertEqual(resposta.status_code, 200, resposta.content[:300])
        return resposta

    def test_sem_comprovante_bloqueia_botao_e_url_direta(self):
        aluno = self.aluno(situacao="aprovado")
        pagina = self.client.get(aluno.get_absolute_url())
        self.assertContains(pagina, "disabled")
        self.assertNotContains(pagina, self.url(aluno))
        self.assertEqual(self.client.get(self.url(aluno)).status_code, 403)
        self.assertEqual(self.client.post(self.url(aluno), {"data": "2026-11-29"}).status_code, 403)
        self.assertEqual(CertificadoEmitido.objects.count(), 0)

    def test_so_o_administrador_emite(self):
        aluno = self.aluno()
        liberar_certificado(aluno)
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(self.url(aluno)).status_code, 403)
        with override_settings(ACESSO_POR_PERFIL={ADMINISTRADOR: "todos", FUNCIONARIO: ("clientes", "cursos")}):
            self.assertEqual(self.client.get(self.url(aluno)).status_code, 403)

    def test_frente_e_verso_sem_cache_com_numero_que_se_mantem_na_reemissao(self):
        aluno = self.aluno()
        liberar_certificado(aluno)
        self.assertContains(self.client.get(self.url(aluno)), "2026-11-29")          # data padrão: término da turma
        resposta = self.gerar(aluno)
        self.assertEqual((resposta["Content-Type"], resposta["Cache-Control"]), ("application/pdf", "no-store"))
        frente, verso = (" ".join(t.split()) for t in paginas(resposta.content))
        for trecho in ("CERTIFICADO", "Centro de Teste Ltda", "11.222.333/0001-81", "Aluna Fictícia de Teste", "111.444.777-35",
                       "RG: 1234567", "RECICLAGEM EM VISTORIA VEICULAR", "no período de 28 e 29 de novembro de 2026",
                       "com carga horária de 10h", "Cidade Teste - UF, 29 de novembro de 2026", "Instrutor de Teste",
                       "Esp. Teste", "curso de identificação veicular"):
            self.assertIn(trecho, frente)
        self.assertNotIn("Candidato", frente)          # o aluno não assina o certificado
        self.assertIn("CONTEÚDO PROGRAMÁTICO", verso)
        self.assertIn("Item de teste", verso)
        self.gerar(aluno)
        self.assertEqual(len({(c.ano, c.sequencia) for c in CertificadoEmitido.objects.all()}), 1)
        self.assertEqual(CertificadoEmitido.objects.count(), 2)

    def test_sem_conteudo_nao_tem_verso_e_rg_vazio_e_omitido(self):
        aluno = self.aluno(curso=self.formacao, identidade="")
        liberar_certificado(aluno)
        resposta = self.gerar(aluno)
        lido = paginas(resposta.content)
        self.assertEqual(len(lido), 1)
        self.assertNotIn("RG:", lido[0])

    def test_sem_curso_avisa_e_nao_gera(self):
        aluno = self.aluno()
        Aluno.objects.filter(pk=aluno.pk).update(curso=None)
        liberar_certificado(aluno)
        self.assertEqual(self.client.get(self.url(aluno)).status_code, 302)
        self.assertEqual(CertificadoEmitido.objects.count(), 0)

    def test_nome_muito_longo_cabe_na_folha(self):
        nome = "Maria Antonieta Fictícia de Albuquerque Cavalcanti dos Santos Pereira Modelo de Oliveira Junqueira Teste"
        certificado_pdf._registrar_fonte()
        largura = certificado_pdf.LARGURA - 50 * certificado_pdf.mm
        tamanho, linhas = certificado_pdf.ajustar(nome, certificado_pdf.FONTE_NOME, largura, 50, 22)
        self.assertEqual(" ".join(linhas), nome)
        self.assertLessEqual(len(linhas), 2)
        for linha in linhas:
            self.assertLessEqual(certificado_pdf.pdfmetrics.stringWidth(linha, certificado_pdf.FONTE_NOME, tamanho), largura)

    def test_periodos(self):
        casos = [((2026, 11, 28), None, "28 de novembro de 2026"),
                 ((2026, 11, 28), (2026, 11, 29), "28 e 29 de novembro de 2026"),
                 ((2026, 11, 28), (2026, 11, 30), "28 a 30 de novembro de 2026"),
                 ((2026, 11, 30), (2026, 12, 1), "30 de novembro e 1 de dezembro de 2026"),
                 ((2026, 12, 30), (2027, 1, 2), "30 de dezembro de 2026 a 2 de janeiro de 2027")]
        for inicio, fim, esperado in casos:
            self.assertEqual(cursos.periodo_do_certificado(date(*inicio), date(*fim) if fim else None), esperado)


class TurmaMisturadaECabecalhosTest(Base):
    def setUp(self):
        super().setUp()
        self.aluno("Ana Teste", curso=self.formacao, situacao="aprovado")
        self.aluno("Bia Teste", situacao="aprovado", cpf="529.982.247-25")

    def texto(self, rota, **dados):
        r = self.client.get(reverse(rota, args=[self.turma.pk]), dados)
        self.assertEqual(r.status_code, 200)
        return " ".join(" ".join(paginas(r.content)).split())

    def test_presenca_mostra_os_cursos_e_a_coluna(self):
        texto = self.texto("turma_lista_presenca")
        for trecho in ("Turma de Teste", "FORMAÇÃO EM VISTORIA VEICULAR", "RECICLAGEM EM VISTORIA VEICULAR", "Curso",
                       "Tel.: (11) 3000-0000", "E-mail: contato@exemplo.com"):
            self.assertIn(trecho, texto)

    def test_oficio_agrupa_por_curso_e_traz_o_contato(self):
        texto = self.texto("turma_oficio_aprovados")
        for trecho in ("Formação em Vistoria Veicular", "Reciclagem em Vistoria Veicular", "CFVV", "CRVV",
                       "contato@exemplo.com"):
            self.assertIn(trecho, texto)
        self.assertNotIn("provas", texto)                   # sem horários preenchidos, a frase não sai
