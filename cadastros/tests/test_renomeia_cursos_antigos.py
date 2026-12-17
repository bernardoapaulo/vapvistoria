"""
Migração 0014: os cursos cadastrados com os nomes antigos viram os três oficiais no MESMO registro. Só dados FICTÍCIOS.
"""
import importlib
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from cadastros import catalogo_cursos as catalogo
from cadastros.models import Aluno
from cadastros.tests.fabrica import criar_aluno
from contas.permissoes import ADMINISTRADOR
from servicos.models import TipoServico

migracao = importlib.import_module("cadastros.migrations.0014_renomeia_cursos_antigos")
CAP = TipoServico.Categoria.CAPACITACAO
ANTIGOS = ("Curso de Vistoria - Formação/ECV", "Curso de Vistoria - Reciclagem/ECV", "Curso de vistoria- Cautelar")


def curso(nome, **campos):
    campos.setdefault("valor_padrao", "0")
    return TipoServico.objects.create(nome=nome, categoria=CAP, **campos)


def nomes():
    return sorted(TipoServico.objects.filter(categoria=CAP).values_list("nome", flat=True))


def rodar():
    saida = StringIO()
    with redirect_stdout(saida):
        migracao.renomear(apps, None)
    return saida.getvalue()


class Base(TestCase):
    def setUp(self):
        TipoServico.objects.filter(categoria=CAP).delete()      # a 0013 criou o Cautelar no banco de teste


class RenomeiaTest(Base):
    def setUp(self):
        super().setUp()
        self.formacao = curso(ANTIGOS[0], valor_padrao="300", carga_horaria=20)
        self.reciclagem = curso(ANTIGOS[1], valor_padrao="200")
        self.cautelar = curso(ANTIGOS[2], valor_padrao="500")
        self.nova = curso(catalogo.CAUTELAR, sigla_curso="CFVC")        # o que a 0013 criou em produção
        self.aluno = criar_aluno("Aluna Teste", curso=self.cautelar, valor_curso="500")

    def test_mesmo_id_sem_duplicata_e_aluno_continua_ligado(self):
        rodar()
        for registro, nome in zip((self.formacao, self.reciclagem, self.cautelar), catalogo.NOMES_OFICIAIS):
            registro.refresh_from_db()
            self.assertEqual(registro.nome, nome)
        self.assertEqual(nomes(), sorted(catalogo.NOMES_OFICIAIS))
        self.assertFalse(TipoServico.objects.filter(pk=self.nova.pk).exists())
        aluno = Aluno.objects.get(pk=self.aluno.pk)
        self.assertEqual((aluno.curso_id, str(aluno.valor_curso)), (self.cautelar.pk, "500.00"))
        self.assertEqual((self.cautelar.valor_padrao, self.cautelar.sigla_curso), (500, "CFVC"))

    def test_rodar_duas_vezes_da_o_mesmo_resultado(self):
        rodar()
        antes = list(TipoServico.objects.values().order_by("pk"))
        rodar()
        self.assertEqual(list(TipoServico.objects.values().order_by("pk")), antes)

    def test_o_que_foi_preenchido_no_curso_repetido_passa_para_o_antigo(self):
        TipoServico.objects.filter(pk=self.nova.pk).update(carga_horaria=16, valor_padrao=999, conteudo_programatico="I - Teste")
        rodar()
        self.cautelar.refresh_from_db()
        self.assertEqual((self.cautelar.carga_horaria, self.cautelar.conteudo_programatico, self.cautelar.valor_padrao),
                         (16, "I - Teste", 500))                                  # nunca sobrescreve

    def test_curso_repetido_em_uso_nao_e_apagado(self):
        criar_aluno("Aluno no novo", curso=self.nova)
        log = rodar()
        self.assertIn("Precisa decidir", log)
        self.assertEqual(nomes(), sorted([*catalogo.NOMES_OFICIAIS, ANTIGOS[2]]))

    def test_log_lista_quantidades_sem_nome_de_aluno(self):
        log = rodar()
        self.assertIn("1 aluno(s)", log)
        self.assertNotIn("Aluna Teste", log)


class VariacoesEInativosTest(Base):
    def test_nome_com_espacos_tracos_e_caixa_diferentes(self):
        curso("CURSO DE VISTORIA – FORMAÇÃO / ECV")
        curso("curso de vistoria-reciclagem/ecv")
        curso("Curso  de Vistoria - Cautelar ")
        rodar()
        self.assertEqual(nomes(), sorted(catalogo.NOMES_OFICIAIS))

    def test_outros_cursos_ficam_como_estao(self):
        outro = curso("Curso de Vistoria - Outro", valor_padrao="100")
        rodar()
        self.assertEqual(nomes(), ["Curso de Vistoria - Outro"])
        outro.refresh_from_db()
        self.assertTrue(outro.ativo)

    def test_campo_curso_mostra_so_os_ativos_com_os_nomes_novos(self):
        for antigo in ANTIGOS:
            curso(antigo)
        inativo = curso("Curso desativado", ativo=False)
        antigo_aluno = criar_aluno("Aluno antigo", curso=inativo)
        rodar()
        admin = get_user_model().objects.create_user("adm")
        admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.client.force_login(admin)
        novo = self.client.get(reverse("aluno_novo"))
        opcoes = sorted(o.nome for o in novo.context["form"].fields["curso"].queryset)
        self.assertEqual(opcoes, sorted(catalogo.NOMES_OFICIAIS))
        self.assertNotContains(novo, "ECV")
        self.assertContains(self.client.get(reverse("aluno_editar", args=[antigo_aluno.pk])), "Curso desativado")


class DeployTest(TestCase):
    def test_o_deploy_do_render_roda_as_migracoes(self):
        raiz = Path(settings.BASE_DIR)
        self.assertIn("buildCommand: bash build_render.sh", (raiz / "render.yaml").read_text(encoding="utf-8"))
        self.assertIn("python build.py", (raiz / "build_render.sh").read_text(encoding="utf-8"))
        self.assertIn('call_command("migrate"', (raiz / "build.py").read_text(encoding="utf-8"))
