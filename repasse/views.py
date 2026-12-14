"""
Aba "Repasse Serviços" (só Administrador: permissão `financeiro.registrar_repasse` + módulo "repasse" na central de acesso).
Lista os pequenos reparos concluídos com a divisão VAP x terceirizada, exporta CSV/PDF (sem dados do cliente) e
edita a configuração (percentual e nome da empresa).
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
import logging

from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.shortcuts import redirect
from django.urls import reverse
from django.views import View
from django.views.generic import ListView, UpdateView

from financeiro import repasse as financeiro_repasse
from financeiro.models import ConfiguracaoRepasse, FormaPagamento, RegistroAuditoria
from regravacoes.models import ConfiguracaoEmpresa
from financeiro.regras import auditar

from . import exportacao, regras
from .forms import ConfiguracaoRepasseForm, FiltroRepasseForm, RepassarPlacasForm

logger = logging.getLogger("vap")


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
        """Uma linha por PLACA (grupos); a paginação é por placa. Os totais do rodapé são os do filtro inteiro."""
        self._qs = self.queryset_filtrado()
        self.ordem_grupo = "placa" if self.request.GET.get("grupos") == "placa" else "recente"
        self.grupos = regras.agrupar_por_placa(self._qs, self.ordem_grupo)
        return self.grupos

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(ordem_grupo=self.ordem_grupo, formas=FormaPagamento.choices, hoje=timezone.localdate(),
                   total_placas=len(self.grupos), limite_placas=regras.LIMITE_PLACAS_PDF)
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


def _periodo_texto(dados, grupos):
    if dados.get("mes"):
        return f"{dados['mes']:%m/%Y}"
    datas = [a.data_atendimento for g in grupos for a in g.servicos]
    return f"{min(datas):%d/%m/%Y} a {max(datas):%d/%m/%Y}" if datas else "—"


def _responder_pdf(request, grupos, dados, filtro_texto=""):
    """PDF "Repasse de serviços" por placa. Fica registrado quem emitiu; nunca é guardado em cache."""
    if not grupos:
        raise Http404("Nenhuma placa para o PDF.")
    if len(grupos) > regras.LIMITE_PLACAS_PDF:
        return None
    cfg = ConfiguracaoEmpresa.obter()
    contato = " · ".join(x for x in (f"Tel.: {cfg.telefones}" if cfg.telefones else "", f"E-mail: {cfg.email}" if cfg.email else "") if x)
    empresa = {"razao_social": cfg.razao_social, "cnpj": cfg.cnpj, "endereco": cfg.endereco, "contato": contato}
    pdf = exportacao.pdf_por_placa(grupos, regras.totais_dos_grupos(grupos), empresa, bytes(cfg.logo) if cfg.logo else None,
                                   _periodo_texto(dados, grupos), timezone.localtime(), filtro_texto)
    auditar(RegistroAuditoria.Entidade.REPASSE, 0, "pdf_emitido",
            f"PDF de repasse emitido: {len(grupos)} placa(s), {sum(g.quantidade for g in grupos)} serviço(s).", request.user)
    logger.info("PDF de repasse emitido por usuário %s: %s placa(s)", request.user.pk, len(grupos))
    resposta = HttpResponse(pdf, content_type="application/pdf")
    resposta["Content-Disposition"] = 'attachment; filename="repasse-de-servicos.pdf"'
    resposta["Cache-Control"] = "no-store"
    return resposta


class ExportarPdf(_Permissao, _Filtrado, View):
    """"Gerar PDF do filtro atual"."""

    def get(self, request):
        qs = self.queryset_filtrado()
        dados = self.filtro.cleaned_data if self.filtro.is_valid() else {}
        grupos = regras.agrupar_por_placa(qs)
        resposta = _responder_pdf(request, grupos, dados, "Filtro atual da tela")
        if resposta is None:
            messages.error(request, f"O filtro tem placas demais para um PDF (máximo {regras.LIMITE_PLACAS_PDF}). Use um mês ou uma busca.")
            return redirect("repasse_lista")
        return resposta


class PdfSelecionados(_Permissao, View):
    """"Gerar PDF dos selecionados": só placas que existem e têm pequenos reparos concluídos (o resto é ignorado)."""
    http_method_names = ["post"]

    def post(self, request):
        ids = [int(x) for x in request.POST.getlist("placas") if x.isdigit()]
        if not ids:
            messages.error(request, "Selecione ao menos uma placa.")
            return redirect("repasse_lista")
        if len(ids) > regras.LIMITE_PLACAS_PDF:
            messages.error(request, f"Selecione no máximo {regras.LIMITE_PLACAS_PDF} placas por PDF.")
            return redirect("repasse_lista")
        grupos = regras.agrupar_por_placa(regras.servicos().filter(veiculo_id__in=ids))
        if not grupos:
            messages.error(request, "Nenhuma das placas selecionadas tem pequenos reparos concluídos.")
            return redirect("repasse_lista")
        return _responder_pdf(request, grupos, {}, "Placas selecionadas")


class RepassarPlacas(_Permissao, View):
    """Marca como "Repassado" tudo que está a repassar nas placas selecionadas (usa a regra única de financeiro.repasse)."""
    http_method_names = ["post"]

    def post(self, request):
        ids = [int(x) for x in request.POST.getlist("placas") if x.isdigit()]
        form = RepassarPlacasForm(request.POST)
        if not ids or not form.is_valid():
            messages.error(request, "Selecione ao menos uma placa e informe a forma de pagamento do repasse.")
            return redirect("repasse_lista")
        pendentes = list(financeiro_repasse.parcelas_validas().filter(
            repassado_em__isnull=True, recebimento__atendimento__veiculo_id__in=ids).values_list("pk", flat=True))
        if not pendentes:
            messages.warning(request, "Não há repasse pendente nas placas selecionadas.")
            return redirect("repasse_lista")
        try:
            financeiro_repasse.repassar(pendentes, form.cleaned_data["data"], form.cleaned_data["forma"], request.user)
        except ValidationError as erro:
            messages.error(request, " ".join(erro.messages))
        else:
            messages.success(request, f"{len(pendentes)} repasse(s) marcado(s) como repassado(s).")
        return redirect("repasse_lista")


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
