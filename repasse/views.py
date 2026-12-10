"""
Aba "Repasse Serviços" (só Administrador: permissão `financeiro.registrar_repasse` + módulo "repasse" na central de acesso).
Lista os pequenos reparos concluídos com a divisão VAP x terceirizada, exporta CSV/PDF (sem dados do cliente) e
edita a configuração (percentual e nome da empresa).
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views import View
from django.views.generic import ListView, UpdateView

from financeiro.models import ConfiguracaoRepasse, RegistroAuditoria
from financeiro.regras import auditar

from . import exportacao, regras
from .forms import ConfiguracaoRepasseForm, FiltroRepasseForm


class _Permissao(PermissionRequiredMixin):
    permission_required = "financeiro.registrar_repasse"


class _Filtrado:
    def queryset_filtrado(self):
        self.filtro = FiltroRepasseForm(self.request.GET)
        dados = self.filtro.cleaned_data if self.filtro.is_valid() else {}
        return regras.filtrar(regras.servicos(), dados)


class Lista(_Permissao, _Filtrado, ListView):
    template_name = "repasse/lista.html"
    paginate_by = settings.ITENS_POR_PAGINA

    def get_queryset(self):
        self._qs = self.queryset_filtrado()
        return self._qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        config = ConfiguracaoRepasse.obter()
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        ctx.update(filtro=self.filtro, totais=regras.totais(self._qs), config=config,
                   querystring=parametros.urlencode(),
                   pode_configurar=self.request.user.has_perm("financeiro.change_configuracaorepasse"))
        return ctx


class _Exportar(_Permissao, _Filtrado, View):
    def get(self, request):
        qs = self.queryset_filtrado()
        return self.responder(qs, regras.totais(qs), ConfiguracaoRepasse.obter())


class ExportarCsv(_Exportar):
    def responder(self, qs, totais, config):
        return exportacao.csv_repasse(qs, totais)


class ExportarPdf(_Exportar):
    def responder(self, qs, totais, config):
        pdf = exportacao.pdf_repasse(qs, totais, config.empresa_nome, config.percentual_repasse)
        resposta = HttpResponse(pdf, content_type="application/pdf")
        resposta["Content-Disposition"] = 'attachment; filename="repasse-servicos.pdf"'
        return resposta


class Configuracao(PermissionRequiredMixin, UpdateView):
    permission_required = ["financeiro.registrar_repasse", "financeiro.change_configuracaorepasse"]
    form_class = ConfiguracaoRepasseForm
    template_name = "repasse/configuracao.html"

    def get_object(self, queryset=None):
        return ConfiguracaoRepasse.obter()

    def form_valid(self, form):
        antes = ConfiguracaoRepasse.objects.get(pk=1)
        resposta = super().form_valid(form)
        if form.has_changed():
            auditar(RegistroAuditoria.Entidade.REPASSE, 0, "configuracao",
                    f"Configuração do repasse: VAP {antes.percentual_vap}% -> {self.object.percentual_vap}%; "
                    f"empresa '{antes.empresa_nome}' -> '{self.object.empresa_nome}'. Vale só para os próximos pagamentos.",
                    self.request.user)
        messages.success(self.request, "Configuração salva. O novo percentual vale só para os próximos pagamentos; o histórico não muda.")
        return resposta

    def form_invalid(self, form):
        messages.error(self.request, "Não foi possível salvar. Corrija os campos destacados.")
        return super().form_invalid(form)

    def get_success_url(self):
        return reverse("repasse_lista")
