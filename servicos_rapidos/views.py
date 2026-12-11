"""
Telas de Consultas e Vistoria Cautelar (as mesmas para os dois: o módulo vem de `as_view(modulo=...)`).

Permissões (além de o módulo estar liberado na central de acesso, que o middleware confere): ver a lista = ver
atendimentos; "Novo" = criar atendimento; "Registrar recebimento" = receber no Financeiro; valor = alterar valor.
"""
import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import FormView, ListView

from atendimentos import views_ciclo as ciclo_views
from atendimentos.models import Atendimento
from cadastros.models import Cliente, Veiculo
from cadastros.validators import normalizar_placa
from django.http import JsonResponse
from financeiro.forms import RecebimentoForm
from financeiro.models import FormaPagamento

from . import regras
from .forms import A_RECEBER, PAGO, FiltroForm, ReceberTudoForm, ServicoRapidoForm
from .modulos import Modulo

CHAVE_TOKENS = "servicos_rapidos_tokens"


def _texto_erro(erro):
    return " ".join(erro.messages)


class _ModuloView:
    modulo: Modulo = None

    def url(self, nome, *args):
        return reverse(f"{self.modulo.slug}_{nome}", args=args)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(modulo=self.modulo, url_lista=self.url("lista"), url_novo=self.url("novo"))
        return ctx


class Lista(_ModuloView, PermissionRequiredMixin, ListView):
    permission_required = "atendimentos.view_atendimento"
    template_name = "servicos_rapidos/lista.html"
    paginate_by = settings.ITENS_POR_PAGINA

    def get_queryset(self):
        qs = regras.com_saldo(regras.atendimentos_do_modulo(self.modulo))
        self.filtro = FiltroForm(self.request.GET)
        if self.filtro.is_valid():
            c = self.filtro.cleaned_data
            if c["q"]:
                qs = qs.filter(Q(veiculo__placa__icontains=c["q"].replace("-", "").replace(" ", ""))
                               | Q(cliente__nome__icontains=c["q"]) | Q(veiculo__marca__icontains=c["q"])
                               | Q(veiculo__modelo__icontains=c["q"]))
            if c["de"]:
                qs = qs.filter(data_atendimento__gte=c["de"])
            if c["ate"]:
                qs = qs.filter(data_atendimento__lte=c["ate"])
            if c["cliente"]:
                qs = qs.filter(cliente=c["cliente"])
            if c["situacao"] == "concluido":
                qs = qs.filter(status=Atendimento.Status.CONCLUIDO)
            elif c["situacao"] == "andamento":
                qs = qs.exclude(status=Atendimento.Status.CONCLUIDO)
            if c["pagamento"] == PAGO:
                qs = qs.filter(saldo__lte=0)
            elif c["pagamento"] == A_RECEBER:
                qs = qs.filter(saldo__gt=0)
        return qs.order_by("-data_atendimento", "-id")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        g, u = self.request.GET, self.request.user
        parametros = g.copy()
        parametros.pop("page", None)
        ctx.update(
            f={k: g.get(k, "") for k in ("q", "de", "ate", "cliente", "pagamento", "situacao")},
            clientes=Cliente.objects.filter(atendimentos__tipo_servico__categoria=self.modulo.categoria)
            .only("id", "nome").order_by("nome").distinct(),
            querystring=parametros.urlencode(),
            pode_criar=u.has_perm("atendimentos.add_atendimento"),
            pode_receber=u.has_perm("financeiro.add_recebimento"),
            formas=FormaPagamento.choices, hoje=timezone.localdate(),
        )
        return ctx


class Novo(_ModuloView, PermissionRequiredMixin, FormView):
    permission_required = "atendimentos.add_atendimento"
    template_name = "servicos_rapidos/form.html"
    form_class = ServicoRapidoForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(modulo=self.modulo, usuario=self.request.user)
        if self.request.method == "GET":
            cliente = self.request.GET.get("cliente", "")      # volta do "cadastrar novo cliente"
            if cliente.isdigit() and Cliente.objects.filter(pk=cliente).exists():
                kwargs["initial"] = {**kwargs.get("initial", {}), "cliente": int(cliente)}
        return kwargs

    def get(self, request, *args, **kwargs):
        # Uma "senha" de uso único por formulário aberto: o segundo envio (duplo clique) não grava de novo.
        self.token = uuid.uuid4().hex
        request.session[CHAVE_TOKENS] = (request.session.get(CHAVE_TOKENS, []) + [self.token])[-30:]
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["token"] = getattr(self, "token", None) or self.request.POST.get("token", "")
        ctx["pode_cadastrar_cliente"] = self.request.user.has_perm("cadastros.add_cliente")
        ctx["marcas"] = list(Veiculo.objects.exclude(marca="").values_list("marca", flat=True).distinct().order_by("marca"))
        ctx["url_veiculo"] = self.url("veiculo")
        ctx["titulo"] = f"Nova {self.modulo.singular.lower()}"     # os dois nomes são femininos
        return ctx

    def form_valid(self, form):
        tokens = self.request.session.get(CHAVE_TOKENS, [])
        token = form.cleaned_data.get("token", "")
        if token not in tokens:
            messages.warning(self.request, "Este formulário já foi enviado. Confira a lista abaixo antes de registrar de novo.")
            return redirect(self.url("lista"))
        c = form.cleaned_data
        try:
            a = regras.registrar(
                self.modulo, cliente=c["cliente"], placa=c["placa"], data=c["data"], servico=c["servico"],
                valor=c["valor"], pago=c["pagamento"] == PAGO, forma=c["forma"], data_recebimento=c["data_recebimento"],
                previsao=c["previsao_pagamento"], observacoes=c["observacoes"], usuario=self.request.user,
                marca=c["marca"], modelo=c["modelo"])
        except ValidationError as erro:
            form.add_error(None, erro)
            return self.form_invalid(form)
        tokens.remove(token)
        self.request.session[CHAVE_TOKENS] = tokens
        quando = "pago e lançado no Financeiro" if c["pagamento"] == PAGO else "a receber (aparece entre os devedores)"
        messages.success(self.request, f"{self.modulo.singular} da placa {a.veiculo.placa} registrada: {quando}.")
        return redirect(self.url("lista"))

    def form_invalid(self, form):
        messages.error(self.request, "Não foi possível salvar. Corrija os campos destacados.")
        return super().form_invalid(form)


class VeiculoPorPlaca(_ModuloView, PermissionRequiredMixin, View):
    """Marca e modelo já cadastrados para a placa (preenchimento do formulário). Só o necessário."""
    permission_required = "atendimentos.add_atendimento"

    def get(self, request):
        placa = normalizar_placa(request.GET.get("placa", ""))
        v = Veiculo.objects.filter(placa=placa).first() if placa else None
        if not v:
            return JsonResponse({"encontrado": False})
        return JsonResponse({"encontrado": True, "marca": v.marca, "modelo": v.modelo})


def _voltar(request, padrao):
    destino = request.POST.get("voltar", "")
    return destino if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}) else padrao


class Receber(_ModuloView, PermissionRequiredMixin, View):
    """Botão "Registrar recebimento" de um serviço a receber deste módulo. Só POST; a regra é do Financeiro."""
    permission_required = "financeiro.add_recebimento"
    http_method_names = ["post"]

    def post(self, request, pk):
        a = get_object_or_404(regras.atendimentos_do_modulo(self.modulo), pk=pk)     # só do próprio módulo
        form = RecebimentoForm(request.POST, usuario=request.user, atendimento=a)
        if form.is_valid() and form.salvar():
            messages.success(request, "Recebimento registrado.")
        else:
            for erros in form.errors.values():
                messages.error(request, erros[0])
        return redirect(_voltar(request, self.url("lista")))


class ReceberTudo(_ModuloView, PermissionRequiredMixin, View):
    """"Receber tudo deste cliente": quita de uma vez tudo que ele deve neste módulo."""
    permission_required = "financeiro.add_recebimento"
    http_method_names = ["post"]

    def post(self, request, cliente_pk):
        cliente = get_object_or_404(Cliente, pk=cliente_pk)
        form = ReceberTudoForm(request.POST)
        if not form.is_valid():
            for erros in form.errors.values():
                messages.error(request, erros[0])
        else:
            try:
                qtd, total = regras.receber_tudo(self.modulo, cliente, form.cleaned_data["forma"], form.cleaned_data["data"], request.user)
            except ValidationError as erro:
                messages.error(request, _texto_erro(erro))
            else:
                messages.success(request, regras.resumo_de_recebimento(qtd, total))
        return redirect(_voltar(request, self.url("lista")))


# ---------- Concluir / pagar / desfazer (código único em atendimentos/views_ciclo.py) ----------
class _DoModulo(_ModuloView):
    def atendimentos_do_registro(self, request, pk):
        return [get_object_or_404(regras.atendimentos_do_modulo(self.modulo), pk=pk)]     # só do próprio módulo

    def url_padrao(self, pk):
        return self.url("lista")


class Concluir(_DoModulo, ciclo_views.Concluir):
    pass


class Pagar(_DoModulo, ciclo_views.Pagar):
    pass


class DesfazerPagamento(_DoModulo, ciclo_views.DesfazerPagamento):
    pass


class ReabrirServico(_DoModulo, ciclo_views.Reabrir):
    pass
