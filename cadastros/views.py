from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import ListView

from agenda.models import Agendamento
from contas.acesso import pode_acessar
from contas.historico_base import pagina_do_historico
from dashboard.exportacao import resposta_csv, texto_seguro

from financeiro.models import FormaPagamento

from . import certificados, cobranca, comprovantes
from .crud import CriarCrud, DetalheCrud, EditarCrud, ExcluirCrud, ListaCrud, PermissaoCrudMixin
from .filtros import FiltroAluno, alunos_filtrados, so_digitos
from .forms import (
    AlunoForm, CertificadoForm, ClienteForm, ComprovanteForm, PagamentoCursoForm, PagamentoRemoverForm, VeiculoForm)
from .models import Aluno, CertificadoAluno, Cliente, ComprovanteAluno, Turma, Veiculo


class HistoricoServicosMixin:
    """Acrescenta ao detalhe o histórico de atendimentos (related_name="atendimentos") e os totais."""
    limite_historico = 50

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if not pode_acessar(self.request.user, "atendimentos"):   # módulo oculto para o perfil: nem consulta
            ctx["totais"], ctx["atendimentos"] = None, []
            return ctx
        atendimentos = self.object.atendimentos
        ctx["totais"] = atendimentos.totais()
        ctx["atendimentos"] = atendimentos.select_related(
            "tipo_servico", "veiculo", "aluno")[:self.limite_historico]
        return ctx


# ---------- Clientes ----------
class ClienteLista(ListaCrud):
    model = Cliente
    template_name = "cadastros/cliente_lista.html"
    campos_busca = ["nome", "telefone", "whatsapp", "cpf_cnpj", "email"]

    def get_queryset(self):
        return super().get_queryset().annotate(qtd_veiculos=Count("veiculos")).order_by("nome")


class ClienteDetalhe(HistoricoServicosMixin, DetalheCrud):
    model = Cliente
    template_name = "cadastros/cliente_detalhe.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["veiculos"] = self.object.veiculos.all()
        if self.request.user.has_perm("vip_preparacao.view_registrovip") and pode_acessar(self.request.user, "vip"):
            from vip_preparacao.models import RegistroVip
            ctx["registros_vip"] = (RegistroVip.objects.filter(cliente=self.object)
                                    .prefetch_related("itens__servico").order_by("-data_preparacao", "-id")[:20])
        if self.request.user.has_perm("agenda.view_agendamento") and pode_acessar(self.request.user, "agenda"):
            ctx["proximo_agendamento"] = (
                Agendamento.objects.com_detalhes().futuros()
                .filter(atendimento__cliente=self.object).order_by("inicio").first()
            )
        return ctx


class ClienteCriar(CriarCrud):
    model = Cliente
    form_class = ClienteForm
    extra_context = {"titulo": "Novo cliente", "url_voltar": reverse_lazy("cliente_lista")}

    def get_success_url(self):
        """Quem veio de outra tela (ex.: formulário de VIP/Preparação) volta para ela, com o cliente escolhido."""
        destino = self.request.GET.get("next", "")
        if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={self.request.get_host()}):
            return f"{destino.split('?')[0]}?cliente={self.object.pk}"
        return super().get_success_url()


class ClienteEditar(EditarCrud):
    model = Cliente
    form_class = ClienteForm
    extra_context = {"titulo": "Editar cliente"}


class ClienteExcluir(ExcluirCrud):
    model = Cliente
    success_url = reverse_lazy("cliente_lista")


# ---------- Alunos ----------
def aviso_de_vagas(request, turma):
    """Avisa (sem bloquear) quando a turma passou do número de vagas."""
    if turma.vagas:
        total = turma.alunos.count()
        if total > turma.vagas:
            messages.warning(request, f"Atenção: a turma {turma.nome} tem {total} alunos para {turma.vagas} vaga(s).")


def _opcoes_de_endereco():
    cidades = Aluno.objects.exclude(cidade="").values_list("cidade", flat=True).distinct().order_by("cidade")
    bairros = Aluno.objects.exclude(bairro="").values_list("bairro", flat=True).distinct().order_by("bairro")
    return list(cidades), list(bairros)


class AlunoLista(PermissaoCrudMixin, ListView):
    acao = "view"
    model = Aluno
    template_name = "cadastros/aluno_lista.html"
    paginate_by = settings.ITENS_POR_PAGINA

    def get_queryset(self):
        self.cpf = _cpf_da_sessao(self.request)
        self.filtro, qs = alunos_filtrados(self.request.GET, self.cpf)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        u = self.request.user
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        ctx.update(
            filtro=self.filtro, f=self.request.GET, termo=self.filtro.valor("q") or "", querystring=parametros.urlencode(),
            etiquetas=self.filtro.etiquetas(), total_filtros=self.filtro.total_ativos,
            turmas=Turma.objects.order_by("-data_inicio", "nome").only("id", "nome", "provisoria"),
            campos_data=FiltroAluno.CAMPOS_DATA, ordens=FiltroAluno.ORDENS,
            cursos=self.filtro.fields["curso"].choices, situacoes=Aluno.Situacao.choices,
            pode_ver_cpf=u.has_perm(PERMISSAO_CPF), filtro_cpf=self.cpf,
            sem_curso=Aluno.objects.filter(curso__isnull=True).count(),
            status_opcoes=Turma.Status.choices,
            sem_turma=Aluno.objects.filter(turma__provisoria=True).count(),
            pode_exportar=u.has_perm("cadastros.exportar_alunos"), pode_comprovante=u.has_perm("cadastros.anexar_comprovante"),
            pode_baixar=u.has_perm("cadastros.baixar_certificado"),
            pode_anexar=u.has_perm("cadastros.anexar_certificado"),
        )
        return ctx


PERMISSAO_CPF = "cadastros.exportar_alunos"      # só o Administrador vê a coluna e filtra por CPF
CHAVE_CPF = "filtro_cpf"


def _cpf_da_sessao(request):
    return request.session.get(CHAVE_CPF, "") if request.user.has_perm(PERMISSAO_CPF) else ""


class AlunoFiltroCpf(PermissionRequiredMixin, View):
    """Guarda (ou limpa) o CPF procurado na sessão: chega por POST, para nunca aparecer na URL nem no log de acesso."""
    permission_required = PERMISSAO_CPF
    http_method_names = ["post"]

    def post(self, request):
        digitos = so_digitos(request.POST.get("cpf", ""))[:11]
        if digitos:
            request.session[CHAVE_CPF] = digitos
        else:
            request.session.pop(CHAVE_CPF, None)
        destino = request.POST.get("voltar", "")
        if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
            return redirect(destino)
        return redirect("aluno_lista")


class AlunoExportar(PermissionRequiredMixin, View):
    """CSV (Excel) da lista JÁ FILTRADA, só para quem tem a permissão. Sem CPF, documentos nem data de nascimento."""
    permission_required = "cadastros.exportar_alunos"

    def get(self, request):
        _, qs = alunos_filtrados(request.GET, _cpf_da_sessao(request))
        resposta, escritor = resposta_csv(f"alunos-{timezone.localdate():%Y-%m-%d}.csv")
        escritor.writerow(["Nome", "Celular", "E-mail", "Cidade", "Bairro", "Turma", "Status da turma", "Curso", "Situação",
                           "Cadastro", "Certificado"])
        for a in qs.iterator():
            escritor.writerow([texto_seguro(x) for x in (
                a.nome, a.celular, a.email, a.cidade, a.bairro, a.turma.nome, a.turma.get_status_display(),
                a.curso.nome if a.curso_id else "", a.get_situacao_display(),
                a.data_cadastro.strftime("%d/%m/%Y"), "Anexado" if hasattr(a, "certificado") else "Ainda não anexado")])
        return resposta


class AlunoDetalhe(HistoricoServicosMixin, DetalheCrud):
    model = Aluno
    template_name = "cadastros/aluno_detalhe.html"

    def get_queryset(self):
        return Aluno.objects.select_related("turma", "curso", "certificado", "atendimento_curso")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        u = self.request.user
        ctx["pode_baixar"] = u.has_perm("cadastros.baixar_certificado")
        ctx["pode_anexar"] = u.has_perm("cadastros.anexar_certificado")
        ctx["pode_comprovante"] = u.has_perm("cadastros.anexar_comprovante")
        ctx["bloqueio_certificado"] = comprovantes.motivo_bloqueio_certificado(self.object)
        ctx["aviso_certificado"] = comprovantes.aviso_certificado(self.object, ctx["bloqueio_certificado"])
        ctx.update(
            pagamento_chave=self.object.pagamento_curso, pagamento_texto=self.object.pagamento_curso_texto,
            pagamento_formas=FormaPagamento.choices, hoje=timezone.localdate(),
            pode_estornar=u.has_perm("financeiro.estornar_recebimento"))
        if u.has_perm("cadastros.ver_historico_aluno"):
            ctx["historico"] = pagina_do_historico(self.object.historico.select_related("usuario"), self.request)
        if ctx["pode_anexar"] or ctx["pode_baixar"]:
            ctx["historico_certificado"] = self.object.historico_certificado.select_related("usuario")[:20]
        if ctx["pode_comprovante"]:
            ctx["historico_comprovante"] = self.object.historico_comprovante.select_related("usuario")[:20]
        return ctx


class AlunoDocumento(PermissionRequiredMixin, View):
    """
    Entrega um documento do aluno somente para usuários logados com permissão
    de consulta. Os arquivos ficam fora de qualquer pasta pública (MEDIA_ROOT).
    """
    permission_required = "cadastros.view_aluno"

    def get(self, request, pk, campo):
        if campo not in dict(Aluno.DOCUMENTOS):
            raise Http404
        arquivo = getattr(get_object_or_404(Aluno, pk=pk), campo)
        if not arquivo:
            raise Http404("Documento não enviado.")
        try:
            resposta = FileResponse(arquivo.open("rb"))
        except FileNotFoundError:
            raise Http404("Arquivo não encontrado.")
        resposta["Cache-Control"] = "private, no-store"
        return resposta


class _FormularioAluno:
    template_name = "cadastros/aluno_form.html"
    model = Aluno
    form_class = AlunoForm

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "usuario": self.request.user}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["cidades"], ctx["bairros"] = _opcoes_de_endereco()
        ctx["pode_cadastrar_turma"] = self.request.user.has_perm("cadastros.add_turma")
        return ctx

    def form_valid(self, form):
        resposta = super().form_valid(form)
        aviso_de_vagas(self.request, self.object.turma)
        return resposta


class AlunoCriar(_FormularioAluno, CriarCrud):
    extra_context = {"titulo": "Novo aluno", "url_voltar": reverse_lazy("aluno_lista")}

    def get_initial(self):
        inicial = super().get_initial()
        turma = self.request.GET.get("turma", "")
        if turma.isdigit():
            inicial["turma"] = int(turma)
        return inicial


class AlunoEditar(_FormularioAluno, EditarCrud):
    extra_context = {"titulo": "Editar aluno"}


class AlunoExcluir(ExcluirCrud):
    model = Aluno
    success_url = reverse_lazy("aluno_lista")


# ---------- Certificado do aluno ----------
class CertificadoAnexar(PermissionRequiredMixin, View):
    permission_required = "cadastros.anexar_certificado"

    def get(self, request, pk):
        aluno = get_object_or_404(Aluno.objects.select_related("turma", "certificado"), pk=pk)
        return render(request, "cadastros/certificado_form.html", {"aluno": aluno, "form": CertificadoForm()})

    def post(self, request, pk):
        aluno = get_object_or_404(Aluno.objects.select_related("turma", "certificado"), pk=pk)
        form = CertificadoForm(request.POST, request.FILES)
        if not form.is_valid():
            messages.error(request, "Não foi possível anexar o certificado. Corrija o que está indicado.")
            return render(request, "cadastros/certificado_form.html", {"aluno": aluno, "form": form})
        acao = certificados.anexar(aluno, form.dados, request.user)
        messages.success(request, "Certificado trocado." if acao == certificados.ACOES.TROCADO else "Certificado anexado.")
        return redirect(aluno)


class CertificadoRemover(PermissionRequiredMixin, View):
    permission_required = "cadastros.anexar_certificado"
    http_method_names = ["post"]

    def post(self, request, pk):
        aluno = get_object_or_404(Aluno, pk=pk)
        if certificados.remover(aluno, request.user):
            messages.success(request, "Certificado removido.")
        return redirect(aluno)


class CertificadoBaixar(PermissionRequiredMixin, View):
    """Só com login e a permissão de baixar. Cada download fica no histórico (quem e quando).

    O certificado só sai com o comprovante de pagamento anexado e o aluno Aprovado: a regra vale aqui, no servidor
    (a tela só desativa o botão). Sem isso, a URL direta devolve 403."""
    permission_required = "cadastros.baixar_certificado"

    def get(self, request, pk):
        certificado = get_object_or_404(CertificadoAluno.objects.select_related("aluno", "aluno__turma"), aluno_id=pk)
        bloqueio = comprovantes.motivo_bloqueio_certificado(certificado.aluno)
        if bloqueio:
            return HttpResponseForbidden(bloqueio, content_type="text/plain; charset=utf-8")
        try:
            resposta = FileResponse(certificado.arquivo.open("rb"), as_attachment=True,
                                    filename=certificados.nome_do_download(certificado), content_type=certificado.content_type)
        except FileNotFoundError:
            raise Http404("O arquivo do certificado não foi encontrado. Anexe-o novamente.")
        certificados.registrar(certificado.aluno, certificados.ACOES.BAIXADO, request.user)
        resposta["Cache-Control"] = "private, no-store"
        resposta["X-Content-Type-Options"] = "nosniff"
        return resposta


# ---------- Comprovante de pagamento do curso ----------
class ComprovanteAnexar(PermissionRequiredMixin, View):
    """
    Aluno que ainda deve o curso: a janelinha pede forma, data, confirmação do valor e o arquivo (ou o motivo) e grava arquivo +
    recebimento na MESMA transação. Nos demais casos (histórico, cortesia, já pago) só o arquivo, sem novo recebimento.
    """
    permission_required = "cadastros.anexar_comprovante"
    template_name = "cadastros/comprovante_form.html"

    def _aluno(self, pk):
        return get_object_or_404(Aluno.objects.select_related("turma", "comprovante", "curso", "atendimento_curso"), pk=pk)

    def _cobra(self, request, aluno):
        return cobranca.situacao(aluno) == cobranca.A_RECEBER and request.user.has_perm("financeiro.add_recebimento")

    def _tela(self, request, aluno, form, status=200):
        return render(request, self.template_name, {"aluno": aluno, "form": form, "cobra": isinstance(form, PagamentoCursoForm)}, status=status)

    def get(self, request, pk):
        aluno = self._aluno(pk)
        form = PagamentoCursoForm(aluno=aluno) if self._cobra(request, aluno) else ComprovanteForm()
        return self._tela(request, aluno, form)

    def post(self, request, pk):
        aluno = self._aluno(pk)
        if not self._cobra(request, aluno):
            form = ComprovanteForm(request.POST, request.FILES)
            if not form.is_valid():
                messages.error(request, "Não foi possível anexar o comprovante. Corrija o que está indicado.")
                return self._tela(request, aluno, form)
            acao = comprovantes.anexar(aluno, form.dados, request.user)
            messages.success(request, "Comprovante trocado." if acao == comprovantes.ACOES.TROCADO else "Comprovante anexado.")
            return redirect(aluno)
        form = PagamentoCursoForm(request.POST, request.FILES, aluno=aluno)
        if form.is_valid():
            c = form.cleaned_data
            try:
                resultado = cobranca.registrar_pagamento(
                    aluno, request.user, forma=c["forma"], data=c["data"], valor=aluno.valor_curso, dados_arquivo=form.dados,
                    motivo=c["motivo"])
            except ValidationError as erro:
                form.add_error(None, " ".join(erro.messages))
            else:
                messages.success(request, "Pagamento registrado no Financeiro." + (" Comprovante anexado." if form.dados else " Sem comprovante."))
                return redirect(aluno)
        messages.error(request, "Não foi possível registrar o pagamento. Corrija o que está indicado.")
        return self._tela(request, aluno, form)


class ComprovanteRemover(PermissionRequiredMixin, View):
    """O arquivo sai e o certificado volta a ficar bloqueado. O recebimento NÃO é apagado: só estorna quem pedir (e puder)."""
    permission_required = "cadastros.anexar_comprovante"
    template_name = "cadastros/comprovante_remover.html"

    def _aluno(self, pk):
        return get_object_or_404(Aluno.objects.select_related("turma", "comprovante", "atendimento_curso"), pk=pk)

    def get(self, request, pk):
        aluno = self._aluno(pk)
        if not aluno.tem_comprovante:
            return redirect(aluno)
        return render(request, self.template_name, {
            "aluno": aluno, "form": PagamentoRemoverForm(), "pago": aluno.pagamento_curso == cobranca.PAGO,
            "pode_estornar": request.user.has_perm("financeiro.estornar_recebimento")})

    def post(self, request, pk):
        aluno = self._aluno(pk)
        pago = aluno.pagamento_curso == cobranca.PAGO
        form = PagamentoRemoverForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {
                "aluno": aluno, "form": form, "pago": pago, "pode_estornar": request.user.has_perm("financeiro.estornar_recebimento")},
                status=400)
        estornar = pago and form.cleaned_data["estornar"] == "sim"
        if estornar and not request.user.has_perm("financeiro.estornar_recebimento"):
            return HttpResponseForbidden("Sem permissão para estornar recebimentos.", content_type="text/plain; charset=utf-8")
        try:
            removido = comprovantes.remover(aluno, request.user, estornar=estornar, motivo=form.cleaned_data["motivo"])
        except ValidationError as erro:
            messages.error(request, " ".join(erro.messages) + " Nada foi alterado.")
            return redirect("aluno_comprovante_remover", pk=aluno.pk)
        if removido:
            messages.success(request, "Comprovante removido. O certificado volta a ficar bloqueado."
                             + (" O recebimento foi estornado." if estornar else " O recebimento continua no Financeiro." if pago else ""))
        return redirect(aluno)


class ComprovanteBaixar(PermissionRequiredMixin, View):
    """Nunca por URL pública: só com login e permissão. Cada download fica no histórico."""
    permission_required = "cadastros.anexar_comprovante"

    def get(self, request, pk):
        comprovante = get_object_or_404(ComprovanteAluno.objects.select_related("aluno"), aluno_id=pk)
        try:
            resposta = FileResponse(comprovante.arquivo.open("rb"), as_attachment=True,
                                    filename=f"Comprovante-{comprovante.aluno_id}.{comprovante.extensao}",
                                    content_type=comprovante.content_type)
        except FileNotFoundError:
            raise Http404("O arquivo do comprovante não foi encontrado. Anexe-o novamente.")
        comprovantes.registrar(comprovante.aluno, comprovantes.ACOES.BAIXADO, request.user)
        resposta["Cache-Control"] = "private, no-store"
        resposta["X-Content-Type-Options"] = "nosniff"
        return resposta


# ---------- Veículos ----------
class VeiculoLista(ListaCrud):
    model = Veiculo
    template_name = "cadastros/veiculo_lista.html"
    campos_busca = ["placa", "marca", "modelo", "proprietario__nome"]

    def get_queryset(self):
        return super().get_queryset().select_related("proprietario")


class VeiculoDetalhe(HistoricoServicosMixin, DetalheCrud):
    model = Veiculo
    template_name = "cadastros/veiculo_detalhe.html"


class VeiculoCriar(CriarCrud):
    model = Veiculo
    form_class = VeiculoForm
    extra_context = {"titulo": "Novo veículo", "url_voltar": reverse_lazy("veiculo_lista")}

    def get_initial(self):
        # Vindo da tela do cliente: /veiculos/novo/?cliente=ID
        inicial = super().get_initial()
        cliente_id = self.request.GET.get("cliente")
        if cliente_id and cliente_id.isdigit():
            inicial["proprietario"] = cliente_id
        return inicial


class VeiculoEditar(EditarCrud):
    model = Veiculo
    form_class = VeiculoForm
    extra_context = {"titulo": "Editar veículo"}


class VeiculoExcluir(ExcluirCrud):
    model = Veiculo
    success_url = reverse_lazy("veiculo_lista")
