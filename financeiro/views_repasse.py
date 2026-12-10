"""
Repasses a pagar (parte dos pequenos reparos que é da empresa terceirizada). Não é despesa nem receita: lista própria
no Financeiro, com "A repassar" / "Repassado", repasse em lote e estorno. Regras em `repasse.py`.
Permissão: módulo Financeiro + `financeiro.registrar_repasse` (só Administrador).
"""
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views import View
from django.views.generic import ListView

from . import repasse
from .dinheiro import ZERO, reais
from .models import ConfiguracaoRepasse, FormaPagamento, RepasseRecebimento


class ModuloRepasse(PermissionRequiredMixin):
    permission_required = ["financeiro.ver_financeiro", "financeiro.registrar_repasse"]


class FiltroRepasseAPagar(forms.Form):
    q = forms.CharField(required=False, max_length=80)
    situacao = forms.ChoiceField(required=False, choices=[("a_repassar", "A repassar"), ("repassado", "Repassado"), ("todos", "Todos")])


class RepassesAPagar(ModuloRepasse, ListView):
    template_name = "financeiro/repasses.html"
    paginate_by = settings.ITENS_POR_PAGINA

    def get_queryset(self):
        qs = (repasse.parcelas_validas()
              .select_related("recebimento__atendimento__veiculo", "recebimento__atendimento__tipo_servico", "repassado_por")
              .order_by("repassado_em", "recebimento__data", "id"))
        self.filtro = FiltroRepasseAPagar(self.request.GET)
        dados = self.filtro.cleaned_data if self.filtro.is_valid() else {}
        situacao = dados.get("situacao") or "a_repassar"
        self.situacao = situacao
        if situacao == "a_repassar":
            qs = qs.filter(repassado_em__isnull=True)
        elif situacao == "repassado":
            qs = qs.filter(repassado_em__isnull=False).order_by("-repassado_em", "-id")
        termo = (dados.get("q") or "").strip()
        if termo:
            qs = qs.filter(Q(recebimento__atendimento__veiculo__placa__icontains=termo.replace("-", "").replace(" ", "").upper())
                           | Q(recebimento__atendimento__cliente__nome__icontains=termo))
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        hoje = timezone.localdate()
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        ctx.update(
            filtro=self.filtro, situacao=self.situacao, config=ConfiguracaoRepasse.obter(), hoje=hoje,
            total_a_repassar=repasse.total_a_repassar(),
            total_repassado_mes=repasse.parcelas_validas().filter(
                repassado_em__year=hoje.year, repassado_em__month=hoje.month).aggregate(t=Sum("valor_repasse"))["t"] or ZERO,
            formas=FormaPagamento.choices, querystring=parametros.urlencode(),
            aba="repasses")
        return ctx


class Repassar(ModuloRepasse, View):
    """Marca vários repasses como pagos de uma vez (POST: `ids`, `data`, `forma`)."""
    http_method_names = ["post"]

    def post(self, request):
        ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
        try:
            data = forms.DateField().clean(request.POST.get("data") or timezone.localdate().isoformat())
        except ValidationError:
            messages.error(request, "Data do repasse inválida.")
            return redirect("repasses_a_pagar")
        if not ids:
            messages.error(request, "Marque ao menos um repasse.")
            return redirect("repasses_a_pagar")
        try:
            quantidade, total = repasse.repassar(ids, data, request.POST.get("forma", ""), request.user)
        except ValidationError as erro:
            messages.error(request, " ".join(erro.messages))
        else:
            messages.success(request, f"{quantidade} repasse(s) registrado(s): {reais(total)} pagos em {data:%d/%m/%Y}.")
        return redirect("repasses_a_pagar")


class EstornarRepasse(ModuloRepasse, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        parcela = get_object_or_404(RepasseRecebimento, pk=pk)
        try:
            repasse.estornar_repasse(parcela, request.POST.get("motivo", ""), request.user)
        except ValidationError as erro:
            messages.error(request, " ".join(erro.messages))
        else:
            messages.success(request, "Repasse estornado: voltou para \"A repassar\".")
        return redirect("repasses_a_pagar")
