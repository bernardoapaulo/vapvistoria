"""Turmas: lista com filtros, detalhe (alunos, mover, certificados), cadastro e exclusão protegida."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.http import HttpResponse
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import ListView

from .crud import CriarCrud, DetalheCrud, EditarCrud, ExcluirCrud, PermissaoCrudMixin
from . import cobranca, comprovantes, cursos, historico_aluno
from .filtros import FiltroTurma, turmas_com_contagens, turmas_filtradas
from .forms import TurmaForm
from .models import Aluno, HistoricoAluno, Turma
from .views import aviso_de_vagas
from financeiro.models import FormaPagamento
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
        )
        return ctx


class TurmaDetalhe(DetalheCrud):
    model = Turma
    template_name = "cadastros/turma_detalhe.html"

    def get_queryset(self):
        return Turma.objects.select_related("criado_por")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        u = self.request.user
        todos = list(self.object.alunos.select_related("certificado", "comprovante", "curso", "atendimento_curso").order_by("nome"))
        com_certificado = sum(1 for a in todos if hasattr(a, "certificado"))
        # Filtros da lista da turma (situação e comprovante); os totais continuam sendo da turma inteira.
        situacao = self.request.GET.get("situacao", "")
        comprovante = self.request.GET.get("comprovante", "")
        pagamento = self.request.GET.get("pagamento", "")
        for a in todos:
            a.pagamento_chave = cobranca.situacao(a)
        alunos = [a for a in todos
                  if (not situacao or a.situacao == situacao)
                  and (comprovante not in ("anexado", "pendente") or a.tem_comprovante == (comprovante == "anexado"))
                  and (pagamento not in cobranca.TEXTOS or a.pagamento_chave == pagamento)]
        exigir = comprovantes.exige_aprovado()
        for a in alunos:
            a.bloqueio_certificado = comprovantes.motivo_bloqueio_certificado(a, exigir)
            a.aviso_certificado = comprovantes.aviso_certificado(a, a.bloqueio_certificado)
            a.pagamento_texto = cobranca.TEXTOS[a.pagamento_chave]
        dias = cursos.datas_da_turma(self.object)
        vagas = self.object.vagas
        ctx.update(
            alunos=alunos, total_alunos=len(todos), total_filtrado=len(alunos), com_certificado=com_certificado,
            pendentes=len(todos) - com_certificado,
            situacoes=Aluno.Situacao.choices, f_situacao=situacao, f_comprovante=comprovante, f_pagamento=pagamento,
            pagamento_opcoes=list(cobranca.TEXTOS.items()), pagamento_formas=FormaPagamento.choices,
            pode_pagar=u.has_perm("financeiro.add_recebimento"),
            sem_comprovante=sum(1 for a in todos if not a.tem_comprovante),
            dias_do_curso=[(d.isoformat(), f"{d:%d/%m/%Y}") for d in dias],
            cursos_da_turma=cursos.cursos_dos_alunos(todos),
            sem_curso=sum(1 for a in todos if not a.curso_id),
            interessados=sum(1 for a in todos if a.situacao == Aluno.Situacao.INTERESSADO),
            pode_emitir=u.has_perm("cadastros.emitir_documento_turma"),
            pode_comprovante=u.has_perm("cadastros.anexar_comprovante"),
            hoje=timezone.localdate().isoformat(),
            aprovados=sum(1 for a in todos if a.situacao == Aluno.Situacao.APROVADO),
            vagas_excedidas=max(len(todos) - vagas, 0) if vagas else 0,
            vagas_livres=max(vagas - len(todos), 0) if vagas else None,
            outras_turmas=Turma.objects.filter(provisoria=False).exclude(pk=self.object.pk).order_by("-data_inicio", "nome"),
            alunos_de_fora=Aluno.objects.exclude(turma=self.object).select_related("turma").order_by("nome"),
            pode_mover=u.has_perm("cadastros.change_aluno"),
            pode_marcar=all(u.has_perm(p) for p in TurmaSituacaoEmLote.permission_required),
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


class TurmaSituacaoEmLote(PermissionRequiredMixin, View):
    """Marca a situação de vários alunos de uma vez (só o Administrador). Primeiro POST confirma, o segundo grava.

    Grava só a situação: não valida a ficha inteira, que em cadastros antigos está incompleta."""
    permission_required = ("cadastros.change_aluno", "cadastros.emitir_documento_turma")
    http_method_names = ["post"]
    ACOES = (Aluno.Situacao.APROVADO, Aluno.Situacao.REPROVADO, Aluno.Situacao.CANCELADO, Aluno.Situacao.INSCRITO)

    def post(self, request, pk):
        turma = get_object_or_404(Turma, pk=pk)
        situacao = request.POST.get("acao", "")
        ids = [i for i in request.POST.getlist("alunos") if i.isdigit()]
        if situacao not in self.ACOES or not ids:
            messages.error(request, "Marque ao menos um aluno e escolha a ação.")
            return redirect(turma)
        rotulo = Aluno.Situacao(situacao).label
        with transaction.atomic():
            alunos = list(turma.alunos.select_for_update().filter(pk__in=ids).order_by("nome"))
            mudam = [a for a in alunos if a.situacao != situacao]
            if not mudam:
                messages.info(request, f"Os alunos marcados já estão como {rotulo}. Nada foi alterado.")
                return redirect(turma)
            if request.POST.get("confirmado") != "1":
                return render(request, "cadastros/turma_situacao_confirmar.html", {
                    "turma": turma, "alunos": mudam, "acao": situacao, "rotulo": rotulo,
                    "ja_estavam": len(alunos) - len(mudam)})
            for aluno in mudam:
                aluno.situacao = situacao
                aluno.save(update_fields=["situacao"])       # o sinal do histórico registra quem, quando, antes e depois
        total = len(mudam)
        messages.success(request, f"{total} aluno{'s' if total > 1 else ''} marcado{'s' if total > 1 else ''} como {rotulo}.")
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


# ---------- Documentos em PDF da turma (só o Administrador; CPF e identidade nunca vão para pasta pública) ----------
class _DocumentoDaTurma(PermissionRequiredMixin, View):
    """Gera o PDF na hora, sem gravar arquivo, com no-store, e registra quem emitiu (sem CPF, RG nem nomes)."""
    permission_required = "cadastros.emitir_documento_turma"
    http_method_names = ["get"]
    tipo = None

    def get(self, request, pk):
        from regravacoes.models import ConfiguracaoEmpresa
        turma = get_object_or_404(Turma, pk=pk)
        cfg = ConfiguracaoEmpresa.obter()
        faltam = cfg.faltando_para_cursos()
        if faltam:
            messages.error(request, f"Preencha na aba Empresa antes de emitir: {', '.join(faltam)}.")
            return redirect(turma)
        resposta = self.montar(request, turma, cfg)
        if resposta is None:
            return redirect(turma)
        return resposta

    def entregar(self, request, turma, conteudo, nome_arquivo, detalhe, total):
        from .models import EmissaoDocumento
        EmissaoDocumento.objects.create(turma=turma, tipo=self.tipo, detalhe=detalhe[:120], total_alunos=total, usuario=request.user)
        resposta = HttpResponse(conteudo, content_type="application/pdf")
        resposta["Content-Disposition"] = f'inline; filename="{nome_arquivo}"'
        resposta["Cache-Control"] = "private, no-store"
        resposta["X-Content-Type-Options"] = "nosniff"
        return resposta


class TurmaListaPresenca(_DocumentoDaTurma):
    tipo = "presenca"

    def montar(self, request, turma, cfg):
        from . import cursos, pdfs_turma
        dias = cursos.datas_da_turma(turma)
        pedido = cursos.ler_datas(request.GET.get("dia", ""))
        dia = pedido[0] if pedido else None          # sem dia escolhido: o período inteiro no cabeçalho
        alunos = cursos.alunos_ativos(turma)
        agora = timezone.localtime()
        historico_aluno.registrar_varios(
            alunos, HistoricoAluno.Tipo.LISTA, f"Entrou na lista de presença da turma {turma.nome}", request.user)
        pdf = pdfs_turma.gerar_lista_presenca(turma, alunos, dia, cfg, agora)
        referencia = dia or (dias[0] if dias else turma.data_inicio)
        detalhe = f"dia {dia:%d/%m/%Y}" if dia else "período inteiro"
        return self.entregar(request, turma, pdf, f"lista-de-presenca-turma-{turma.pk}-{referencia:%Y%m%d}.pdf", detalhe, len(alunos))


class TurmaOficioAprovados(_DocumentoDaTurma):
    tipo = "aprovados"

    def montar(self, request, turma, cfg):
        from . import cursos, pdfs_turma
        pedido = cursos.ler_datas(request.GET.get("data", ""))
        data = pedido[0] if pedido else timezone.localdate()
        alunos = cursos.alunos_aprovados(turma)
        if not alunos:
            messages.error(request, "Nenhum aluno com a situação Aprovado nesta turma. Use \"Marcar alunos como aprovados\" na lista de alunos.")
            return None
        agora = timezone.localtime()
        historico_aluno.registrar_varios(
            alunos, HistoricoAluno.Tipo.LISTA, f"Entrou na lista de aprovados da turma {turma.nome}", request.user)
        pdf = pdfs_turma.gerar_oficio_aprovados(
            turma, alunos, data, cfg, agora,
            horario_aulas=request.GET.get("horario_aulas", "")[:40], horario_provas=request.GET.get("horario_provas", "")[:40])
        return self.entregar(request, turma, pdf, f"oficio-aprovados-turma-{turma.pk}.pdf", f"data do ofício {data:%d/%m/%Y}", len(alunos))
