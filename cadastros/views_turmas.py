"""Turmas: lista com filtros, detalhe (alunos, mover, certificados), cadastro e exclusão protegida."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import ListView

from .crud import CriarCrud, DetalheCrud, EditarCrud, ExcluirCrud, PermissaoCrudMixin
from .filtros import FiltroTurma, turmas_com_contagens, turmas_filtradas
from .forms import TurmaForm
from .models import Aluno, Turma
from .views import aviso_de_vagas
from servicos.models import TipoServico


class TurmaLista(PermissaoCrudMixin, ListView):
    acao = "view"
    model = Turma
    template_name = "cadastros/turma_lista.html"
    paginate_by = settings.ITENS_POR_PAGINA

    def get_queryset(self):
        self.filtro, qs = turmas_filtradas(self.request.GET)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        ctx.update(
            filtro=self.filtro, f=self.request.GET, termo=self.filtro.valor("q") or "", querystring=parametros.urlencode(),
            etiquetas=self.filtro.etiquetas(), total_filtros=self.filtro.total_ativos,
            status_opcoes=Turma.Status.choices, ordens=FiltroTurma.ORDENS,
            cursos=TipoServico.objects.filter(categoria="capacitacao").order_by("nome").only("id", "nome"),
            instrutores=list(Turma.objects.exclude(instrutor="").values_list("instrutor", flat=True).distinct().order_by("instrutor")),
        )
        return ctx


class TurmaDetalhe(DetalheCrud):
    model = Turma
    template_name = "cadastros/turma_detalhe.html"

    def get_queryset(self):
        return Turma.objects.select_related("curso", "criado_por")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        u = self.request.user
        alunos = list(self.object.alunos.select_related("certificado").order_by("nome"))
        com_certificado = sum(1 for a in alunos if hasattr(a, "certificado"))
        vagas = self.object.vagas
        ctx.update(
            alunos=alunos, total_alunos=len(alunos), com_certificado=com_certificado,
            pendentes=len(alunos) - com_certificado,
            vagas_excedidas=max(len(alunos) - vagas, 0) if vagas else 0,
            vagas_livres=max(vagas - len(alunos), 0) if vagas else None,
            outras_turmas=Turma.objects.filter(provisoria=False).exclude(pk=self.object.pk).order_by("-data_inicio", "nome"),
            alunos_de_fora=Aluno.objects.exclude(turma=self.object).select_related("turma").order_by("nome"),
            pode_mover=u.has_perm("cadastros.change_aluno"),
            pode_baixar=u.has_perm("cadastros.baixar_certificado"),
            pode_anexar=u.has_perm("cadastros.anexar_certificado"),
        )
        return ctx


class _CamposTurma:
    model = Turma
    form_class = TurmaForm
    template_name = "cadastros/turma_form.html"


class TurmaCriar(_CamposTurma, CriarCrud):
    extra_context = {"titulo": "Nova turma", "url_voltar": reverse_lazy("turma_lista")}

    def form_valid(self, form):
        form.instance.criado_por = self.request.user
        return super().form_valid(form)

    def get_success_url(self):
        """Quem veio do cadastro de aluno volta para ele, com a turma recém-criada já escolhida."""
        destino = self.request.GET.get("next", "")
        if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={self.request.get_host()}):
            return f"{destino.split('?')[0]}?turma={self.object.pk}"
        return super().get_success_url()


class TurmaEditar(_CamposTurma, EditarCrud):
    extra_context = {"titulo": "Editar turma"}


class TurmaExcluir(ExcluirCrud):
    """Turma com alunos nunca é excluída (a tela explica); só turmas vazias saem."""
    model = Turma
    success_url = reverse_lazy("turma_lista")
    template_name = "cadastros/turma_confirmar_exclusao.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["total_alunos"] = self.object.alunos.count()
        return ctx

    def form_valid(self, form):
        total = self.object.alunos.count()
        if total:
            messages.error(
                self.request,
                f"A turma {self.object.nome} tem {total} aluno(s) e não pode ser excluída. "
                "Mova os alunos para outra turma antes.")
            return redirect(self.object)
        return super().form_valid(form)


class _AcaoNaTurma(PermissionRequiredMixin, View):
    permission_required = "cadastros.change_aluno"
    http_method_names = ["post"]


class TurmaAlunoAdicionar(_AcaoNaTurma):
    """Traz um aluno para esta turma (como cada aluno só tem uma turma, ele sai da anterior)."""

    def post(self, request, pk):
        turma = get_object_or_404(Turma, pk=pk)
        aluno = Aluno.objects.filter(pk=request.POST.get("aluno", "").strip() or 0).first()
        if not aluno:
            messages.error(request, "Escolha o aluno que será adicionado à turma.")
        elif aluno.turma_id == turma.pk:
            messages.info(request, f"{aluno.nome} já está nesta turma.")
        else:
            aluno.turma = turma
            aluno.save(update_fields=["turma"])
            messages.success(request, f"{aluno.nome} foi adicionado à turma.")
            aviso_de_vagas(request, turma)
        return redirect(turma)


class TurmaAlunoMover(_AcaoNaTurma):
    """Move o aluno para outra turma (não existe aluno sem turma)."""

    def post(self, request, pk, aluno_pk):
        turma = get_object_or_404(Turma, pk=pk)
        aluno = get_object_or_404(Aluno, pk=aluno_pk, turma=turma)
        destino = Turma.objects.filter(pk=request.POST.get("destino", "").strip() or 0, provisoria=False).exclude(pk=turma.pk).first()
        if not destino:
            messages.error(request, "Escolha a turma para onde o aluno vai.")
        else:
            aluno.turma = destino
            aluno.save(update_fields=["turma"])
            messages.success(request, f"{aluno.nome} foi movido para a turma {destino.nome}.")
            aviso_de_vagas(request, destino)
        return redirect(turma)
