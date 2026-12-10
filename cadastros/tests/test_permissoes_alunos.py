"""Acesso aos módulos Alunos/Turmas: o Funcionário não vê (barrado no servidor), o Administrador vê e só ele exporta."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse

from cadastros.tests.fabrica import criar_aluno, criar_turma
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO


class BasePermissaoTest(TestCase):
    def setUp(self):
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.func = usuarios.create_user("func")
        self.func.groups.add(Group.objects.get(name=FUNCIONARIO))
        self.turma = criar_turma("Turma P")
        self.aluno = criar_aluno("Aluno P", turma=self.turma)

    def urls(self):
        return {
            "aluno_lista": reverse("aluno_lista"), "aluno_novo": reverse("aluno_novo"),
            "aluno_detalhe": self.aluno.get_absolute_url(), "aluno_editar": reverse("aluno_editar", args=[self.aluno.pk]),
            "aluno_excluir": reverse("aluno_excluir", args=[self.aluno.pk]), "exportar": reverse("aluno_exportar"),
            "certificado_anexar": reverse("aluno_certificado_anexar", args=[self.aluno.pk]),
            "certificado_baixar": reverse("aluno_certificado_baixar", args=[self.aluno.pk]),
            "documento": reverse("aluno_documento", args=[self.aluno.pk, "foto"]),
            "turma_lista": reverse("turma_lista"), "turma_novo": reverse("turma_novo"),
            "turma_detalhe": self.turma.get_absolute_url(), "turma_editar": reverse("turma_editar", args=[self.turma.pk]),
            "turma_excluir": reverse("turma_excluir", args=[self.turma.pk]),
        }


class FuncionarioNaoAcessaAlunosNemTurmasTest(BasePermissaoTest):
    def test_todas_as_telas_e_downloads_dao_403_no_servidor(self):
        self.client.force_login(self.func)
        for nome, url in self.urls().items():
            self.assertEqual(self.client.get(url).status_code, 403, nome)

    def test_acoes_por_post_tambem_sao_barradas(self):
        self.client.force_login(self.func)
        posts = [reverse("aluno_certificado_remover", args=[self.aluno.pk]),
                 reverse("turma_aluno_adicionar", args=[self.turma.pk]),
                 reverse("turma_aluno_mover", args=[self.turma.pk, self.aluno.pk]),
                 reverse("turma_novo"), reverse("aluno_novo")]
        for url in posts:
            self.assertEqual(self.client.post(url, {}).status_code, 403, url)
        self.turma.refresh_from_db()
        self.assertEqual(self.turma.alunos.count(), 1)

    def test_menu_do_funcionario_nao_mostra_alunos(self):
        self.client.force_login(self.func)
        pagina = self.client.get(reverse("vip_lista"))
        self.assertNotContains(pagina, reverse("aluno_lista"))
        self.assertNotContains(pagina, reverse("turma_lista"))

    def test_sem_login_vai_para_o_login(self):
        for nome in ("aluno_lista", "turma_lista", "aluno_exportar"):
            url = reverse(nome)
            self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_o_nao_acesso_vale_mesmo_com_as_permissoes_do_grupo(self):
        """As permissões finas continuam no banco; quem barra é a central de acesso."""
        self.assertTrue(self.func.has_perm("cadastros.view_turma"))
        self.assertTrue(self.func.has_perm("cadastros.baixar_certificado"))
        self.assertFalse(self.func.has_perm("cadastros.exportar_alunos"))
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(reverse("turma_lista")).status_code, 403)


class AdministradorTest(BasePermissaoTest):
    def test_acessa_alunos_turmas_e_abas(self):
        self.client.force_login(self.admin)
        for nome in ("aluno_lista", "aluno_novo", "aluno_detalhe", "aluno_editar", "turma_lista", "turma_novo",
                     "turma_detalhe", "turma_editar", "exportar", "certificado_anexar"):
            self.assertEqual(self.client.get(self.urls()[nome]).status_code, 200, nome)
        pagina = self.client.get(reverse("aluno_lista"))
        self.assertContains(pagina, f'href="{reverse("turma_lista")}"')            # sub-aba Turmas
        self.assertContains(pagina, 'aria-label="Seções de Cursos"')
        self.assertContains(pagina, "Exportar CSV")

    def test_tem_as_permissoes_novas(self):
        for codigo in ("anexar_certificado", "baixar_certificado", "exportar_alunos"):
            self.assertTrue(self.admin.has_perm(f"cadastros.{codigo}"), codigo)
        for acao in ("view", "add", "change", "delete"):
            self.assertTrue(self.admin.has_perm(f"cadastros.{acao}_turma"), acao)


class FuncionarioComModuloLiberadoTest(BasePermissaoTest):
    """Se um dia o módulo for liberado, as permissões finas continuam valendo (exportar segue só do Administrador)."""
    @override_settings(ACESSO_POR_PERFIL={ADMINISTRADOR: "todos", FUNCIONARIO: ("clientes", "cursos")})
    def test_exportar_continua_so_do_administrador(self):
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(reverse("aluno_lista")).status_code, 200)
        self.assertEqual(self.client.get(reverse("turma_lista")).status_code, 200)
        self.assertEqual(self.client.get(reverse("aluno_exportar")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("aluno_lista")), "Exportar CSV")
