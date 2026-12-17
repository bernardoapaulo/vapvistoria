"""
Nomes oficiais dos cursos (Formação em Vistoria Veicular, Reciclagem em Vistoria Veicular, Formação em Vistoria Cautelar):
a migração só renomeia o mesmo registro, não duplica, não mescla e é repetível; os documentos usam o nome do cadastro.
Só dados FICTÍCIOS.
"""
import importlib
from io import BytesIO
from datetime import date

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from pypdf import PdfReader

from cadastros import catalogo_cursos as catalogo, cursos
from cadastros.models import Aluno
from cadastros.tests.fabrica import criar_aluno, criar_turma, liberar_certificado
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO
from regravacoes.models import ConfiguracaoEmpresa
from servicos.models import TipoServico

migracao = importlib.import_module("cadastros.migrations.0013_nomes_oficiais_dos_cursos")
CAP = TipoServico.Categoria.CAPACITACAO


def curso(nome, carga=None, sigla="", conteudo="", valor="0"):
    return TipoServico.objects.create(nome=nome, categoria=CAP, valor_padrao=valor, carga_horaria=carga, sigla_curso=sigla,
                                      conteudo_programatico=conteudo)


def estado():
    return sorted(TipoServico.objects.filter(categoria=CAP).values_list("pk", "nome", "sigla_curso", "carga_horaria", "valor_padrao"))


class MigracaoDosNomesTest(TestCase):
    def setUp(self):
        # a migração já rodou no banco de teste (criou o Cautelar); partimos de um cadastro "antigo"
        TipoServico.objects.filter(categoria=CAP).delete()
        self.antigo_f = curso("FORMACAO EM VISTORIA VEICULAR", 20, valor="300")
        self.antigo_r = curso("reciclagem  em vistoria veicular", 10, conteudo="I - Intro\n- Item", valor="200")
        self.generico = curso("Curso de capacitação veicular", valor="900")
        self.aluno_f = criar_aluno("Aluno F", curso=self.antigo_f, valor_curso="300")
        self.aluno_r = criar_aluno("Aluno R", curso=self.antigo_r)
        self.aluno_g = criar_aluno("Aluno G", curso=self.generico)

    def rodar(self):
        migracao.padronizar(apps, None)

    def test_renomeia_o_mesmo_registro_sem_desligar_nem_alterar_alunos(self):
        self.rodar()
        for registro, nome in ((self.antigo_f, "Formação em Vistoria Veicular"), (self.antigo_r, "Reciclagem em Vistoria Veicular")):
            registro.refresh_from_db()
            self.assertEqual(registro.nome, nome)                                # mesmo id, nome novo
        self.assertEqual(Aluno.objects.get(pk=self.aluno_f.pk).curso_id, self.antigo_f.pk)
        self.assertEqual(Aluno.objects.get(pk=self.aluno_r.pk).curso_id, self.antigo_r.pk)
        self.assertEqual(str(Aluno.objects.get(pk=self.aluno_f.pk).valor_curso), "300.00")
        self.assertEqual((self.antigo_f.valor_padrao, self.antigo_f.carga_horaria), (300, 20))   # valor e carga intactos
        self.antigo_r.refresh_from_db()
        self.assertEqual(self.antigo_r.conteudo_programatico, "I - Intro\n- Item")               # conteúdo continua no curso
        self.assertEqual((self.antigo_f.sigla_curso, self.antigo_r.sigla_curso), ("CFVV", "CRVV"))

    def test_sem_duplicatas_cria_so_o_cautelar_e_nao_mexe_no_curso_generico(self):
        self.rodar()
        nomes = list(TipoServico.objects.filter(categoria=CAP).order_by("nome").values_list("nome", flat=True))
        self.assertEqual(nomes, ["Curso de capacitação veicular", "Formação em Vistoria Cautelar",
                                 "Formação em Vistoria Veicular", "Reciclagem em Vistoria Veicular"])
        self.generico.refresh_from_db()
        self.assertEqual((self.generico.nome, self.generico.valor_padrao, self.generico.sigla_curso), ("Curso de capacitação veicular", 900, ""))
        self.assertEqual(Aluno.objects.get(pk=self.aluno_g.pk).curso_id, self.generico.pk)
        cautelar = TipoServico.objects.get(nome="Formação em Vistoria Cautelar")
        self.assertEqual((cautelar.valor_padrao, cautelar.carga_horaria, cautelar.conteudo_programatico, cautelar.sigla_curso),
                         (0, None, "", "CFVC"))                                                  # nada inventado

    def test_rodar_duas_vezes_da_o_mesmo_resultado(self):
        self.rodar()
        primeiro = estado()
        self.rodar()
        self.assertEqual(estado(), primeiro)

    def test_nao_preenche_sigla_ja_escolhida_nem_mescla_nomes_repetidos(self):
        self.antigo_f.sigla_curso = "XYZ"
        self.antigo_f.save()
        repetido = curso("Formação em Vistoria Veicular", 5)
        self.rodar()
        self.antigo_f.refresh_from_db()
        self.assertEqual(self.antigo_f.sigla_curso, "XYZ")
        self.assertTrue(TipoServico.objects.filter(pk=repetido.pk).exists())          # nada foi mesclado nem apagado

    def test_cadastro_sem_nenhum_curso_so_ganha_o_cautelar(self):
        Aluno.objects.all().delete()
        TipoServico.objects.filter(categoria=CAP).delete()
        self.rodar()
        self.assertEqual(list(TipoServico.objects.filter(categoria=CAP).values_list("nome", flat=True)), ["Formação em Vistoria Cautelar"])


class CatalogoEImportacaoTest(TestCase):
    def test_obter_curso_reconhece_variacoes_e_nao_duplica(self):
        existente = curso("RECICLAGEM EM VISTORIA VEICULAR")
        achado = catalogo.obter_curso(catalogo.RECICLAGEM)
        self.assertEqual(achado.pk, existente.pk)
        self.assertEqual(achado.nome, "Reciclagem em Vistoria Veicular")
        self.assertEqual(TipoServico.objects.filter(categoria=CAP, nome__iexact=catalogo.RECICLAGEM).count(), 1)

    def test_nomes_antigos_das_pastas_mapeiam_para_os_tres_cursos(self):
        mapa = {"Formação": catalogo.FORMACAO, "FORMAÇÃO": catalogo.FORMACAO, "FORMACAO EM VISTORIA VEICULAR": catalogo.FORMACAO,
                "Reciclagem": catalogo.RECICLAGEM, "RECICLAGEM": catalogo.RECICLAGEM, "reciclagem em vistoria veicular": catalogo.RECICLAGEM,
                "Formação em Vistoria Cautelar": catalogo.CAUTELAR, "(não informada)": None, "": None}
        for entrada, esperado in mapa.items():
            self.assertEqual(catalogo.curso_da_modalidade(entrada), esperado, entrada)

    def test_curso_de_cautelar_criado_pelo_catalogo_vem_em_branco(self):
        TipoServico.objects.filter(categoria=CAP).delete()
        c = catalogo.obter_curso(catalogo.CAUTELAR)
        self.assertEqual((c.nome, c.sigla_curso, c.carga_horaria, c.conteudo_programatico, c.valor_padrao), (catalogo.CAUTELAR, "CFVC", None, "", 0))


class DocumentosComNomeNovoTest(TestCase):
    def setUp(self):
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.func = usuarios.create_user("func")
        self.func.groups.add(Group.objects.get(name=FUNCIONARIO))
        cfg = ConfiguracaoEmpresa.obter()
        cfg.razao_social, cfg.cnpj, cfg.cidade, cfg.nome_centro = "Empresa de Teste Ltda", "11.222.333/0001-81", "Cidade Teste - UF", "Centro de Teste Ltda"
        cfg.endereco, cfg.telefones, cfg.email = "Rua de Teste, 1", "(11) 3000-0000", "contato@exemplo.com"
        cfg.instrutor_nome, cfg.instrutor_qualificacao = "Instrutor de Teste", "Esp. Teste"
        cfg.save()
        self.reciclagem = curso(catalogo.RECICLAGEM, 10, "CRVV", "I - Introdução\n- Item de teste")
        self.cautelar = TipoServico.objects.get(nome=catalogo.CAUTELAR)
        self.turma = criar_turma("Turma de Teste", data_inicio=date(2026, 11, 28), data_termino=date(2026, 11, 29))
        self.client.force_login(self.admin)

    def aluno(self, nome, curso_, **extra):
        dados = {"cpf": "111.444.777-35", "identidade": "1234567", "curso": curso_, "carga_horaria": curso_.carga_horaria,
                 "situacao": "aprovado"}
        dados.update(extra)
        return criar_aluno(nome, turma=self.turma, **dados)

    def paginas(self, resposta):
        return [" ".join(p.extract_text().split()) for p in PdfReader(BytesIO(bytes(resposta.content))).pages]

    def test_certificado_oficio_e_lista_de_presenca_mostram_o_nome_novo(self):
        a = self.aluno("Aluna Teste", self.reciclagem)
        liberar_certificado(a)
        cert = self.client.post(reverse("aluno_certificado_gerar", args=[a.pk]), {"data": "2026-11-29", "com_numero": "on", "com_verso": "on"})
        self.assertEqual(cert.status_code, 200)
        self.assertIn("RECICLAGEM EM VISTORIA VEICULAR", self.paginas(cert)[0])
        oficio = " ".join(self.paginas(self.client.get(reverse("turma_oficio_aprovados", args=[self.turma.pk]), {"data": "2026-11-27"})))
        self.assertIn("RECICLAGEM EM VISTORIA VEICULAR", oficio)
        self.assertIn("CRVV", oficio)
        self.assertNotIn("VISTORIADOR", oficio)
        presenca = " ".join(self.paginas(self.client.get(reverse("turma_lista_presenca", args=[self.turma.pk]))))
        self.assertIn("RECICLAGEM EM VISTORIA VEICULAR", presenca)

    def test_curso_novo_sem_valor_e_sem_conteudo_nao_quebra_telas_nem_o_certificado(self):
        a = self.aluno("Aluno Cautelar Teste", self.cautelar, carga_horaria=16)
        self.assertEqual(self.client.get(a.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(reverse("aluno_lista")).status_code, 200)
        self.assertEqual(self.client.get(reverse("turma_detalhe", args=[self.turma.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("servico_detalhe", args=[self.cautelar.pk])).status_code, 200)
        liberar_certificado(a)
        resposta = self.client.post(reverse("aluno_certificado_gerar", args=[a.pk]), {"data": "2026-11-29", "com_numero": "on", "com_verso": "on"})
        self.assertEqual(resposta.status_code, 200)
        paginas = self.paginas(resposta)
        self.assertIn("FORMAÇÃO EM VISTORIA CAUTELAR", paginas[0])
        self.assertEqual(len(paginas), 1)                                           # sem conteúdo programático, sem verso
        oficio = self.client.get(reverse("turma_oficio_aprovados", args=[self.turma.pk]), {"data": "2026-11-27"})
        self.assertEqual(oficio.status_code, 200)
        self.assertIn("FORMAÇÃO EM VISTORIA CAUTELAR", " ".join(self.paginas(oficio)))
        self.assertEqual(self.client.get(reverse("devedores")).status_code, 200)

    def test_cautelar_sem_carga_horaria_pede_para_preencher_em_vez_de_quebrar(self):
        a = self.aluno("Aluno Sem Carga", self.cautelar)                             # carga em branco (o curso não tem)
        liberar_certificado(a)
        resposta = self.client.get(reverse("aluno_certificado_gerar", args=[a.pk]), follow=True)
        self.assertNotEqual(resposta.status_code, 500)
        self.assertContains(resposta, "carga horária")

    def test_permissoes_inalteradas_funcionario_sem_cursos(self):
        a = self.aluno("Aluno Perm", self.reciclagem)
        self.client.force_login(self.func)
        for rota, args in (("aluno_lista", []), ("turma_oficio_aprovados", [self.turma.pk]), ("aluno_certificado_gerar", [a.pk])):
            self.assertEqual(self.client.get(reverse(rota, args=args)).status_code, 403, rota)
