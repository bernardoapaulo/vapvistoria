"""
Telas do Financeiro. TUDO exige `financeiro.ver_financeiro` (somente Administrador), além da
permissão da própria ação; a única exceção é o registro de recebimento pela tela do atendimento
(atendimentos.views.AtendimentoReceber, permissão `financeiro.add_recebimento`).
Cálculos ficam em services.py e as regras de gravação em regras.py.
"""
import mimetypes
import os
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import FormView, ListView, TemplateView

from atendimentos import views_ciclo as ciclo_views
from cadastros.crud import CriarCrud, DetalheCrud, EditarCrud, ExcluirCrud, ListaCrud
from cadastros.models import Cliente
from dashboard import inicio, periodos
from dashboard.exportacao import numero_br, resposta_csv, texto_seguro
from dashboard.graficos import por_categoria

from . import filtros, graficos, regras, services
from .forms import (
    CategoriaDespesaForm, CategoriaRapidaForm, DespesaForm, EstornoForm, FiltroPeriodoForm, PagarDespesaForm, RecebimentoEdicaoForm,
    RecebimentoForm,
)
from .models import CategoriaDespesa, Despesa, FechamentoMes, FormaPagamento, Recebimento, RegistroAuditoria

Entidade = RegistroAuditoria.Entidade


# ---------- Base de permissões ----------
class ModuloFinanceiro(PermissionRequiredMixin):
    permission_required = ["financeiro.ver_financeiro"]


class PermissaoFinanceiro:
    """Para as views genéricas de CRUD: exige a permissão da ação E a de acesso ao módulo."""

    def get_permission_required(self):
        return [*super().get_permission_required(), "financeiro.ver_financeiro"]


class GeraRecorrentes:
    """Ao abrir a tela, garante que as despesas dos próximos meses existam (idempotente; ver regras.gerar_recorrentes)."""

    def get(self, request, *args, **kwargs):
        regras.gerar_recorrentes()
        return super().get(request, *args, **kwargs)


def auditoria_de(entidade, objeto_id):
    return RegistroAuditoria.objects.filter(entidade=entidade, objeto_id=objeto_id).select_related("usuario")


# ---------- Finance Dashboard ----------
class FinanceiroDashboard(ModuloFinanceiro, GeraRecorrentes, TemplateView):
    template_name = "financeiro/dashboard.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        form = FiltroPeriodoForm(self.request.GET or None)
        periodo = form.periodo_escolhido()
        p = services.painel(periodo)
        ctx.update({
            "form": form, "periodo": periodo, "p": p,
            "graficos": {
                "entradas_saidas": graficos.entradas_e_saidas(p["serie"]),
                "resultado": graficos.resultado_mensal(p["serie"]),
                "despesas": graficos.despesas_por_categoria(p["despesas_categoria"]),
                "formas": graficos.formas_de_pagamento(p["formas"]),
                "receita": por_categoria(p["receita_categoria"], formato="moeda"),
                "margem": graficos.margem_por_servico(p["margem_servico"]),
            },
            "meses_fechados": sorted(regras.meses_fechados(), reverse=True),
        })
        return ctx


# ---------- Contas a receber ----------
class ContasReceber(ModuloFinanceiro, ListView):
    template_name = "financeiro/contas_receber.html"
    paginate_by = 15
    context_object_name = "atendimentos"

    def get_queryset(self):
        self.hoje = timezone.localdate()
        self.form, self.base, qs = filtros.receber(self.request.GET, self.hoje)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        faixas = services.faixas_a_receber(self.base, self.hoje)
        ctx.update({
            "form": self.form, "hoje": self.hoje, "faixas": faixas,
            "total": sum((f["valor"] for f in faixas), 0), "querystring": parametros.urlencode(),
            "formas": FormaPagamento.choices,
        })
        return ctx


# ---------- Devedores (cliente a cliente; o cálculo é de dashboard/inicio.py) ----------
class Devedores(ModuloFinanceiro, ListView):
    template_name = "financeiro/devedores.html"
    paginate_by = 20
    context_object_name = "devedores"

    def get_queryset(self):
        self.hoje = timezone.localdate()
        self.form, self.linhas = filtros.devedores(self.request.GET, self.hoje)
        return self.linhas

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        ctx.update({
            "form": self.form, "devedores": inicio.preparar(ctx["devedores"], self.hoje),
            "total_geral": inicio.total_devido(self.linhas), "querystring": parametros.urlencode(),
            "pode_receber": self.request.user.has_perm("financeiro.add_recebimento"),
            "formas": FormaPagamento.choices, "hoje": self.hoje,
        })
        u = self.request.user
        if u.has_perm("cadastros.view_aluno") and u.has_perm("cadastros.anexar_comprovante"):
            from cadastros import cobranca
            linhas = cobranca.linhas_de_devedores(self.hoje)
            ctx.update(pode_ver_cursos=True, cursos_linhas=linhas, cursos_quantidade=len(linhas), cursos_total=cobranca.total_devido(linhas))
        return ctx


class DevedorPagar(ciclo_views.Pagar):
    """"Marcar como pago" de um serviço concluído e não pago, direto da lista de devedores (mesmo código dos módulos)."""
    permission_required = ["financeiro.ver_financeiro", "financeiro.add_recebimento"]

    def atendimentos_do_registro(self, request, pk):
        return [get_object_or_404(inicio.base_devedores(), pk=pk)]

    def url_padrao(self, pk):
        return reverse("devedores")


class DevedorReceberTudo(DevedorPagar):
    """"Receber tudo deste cliente": quita todos os serviços concluídos e não pagos dele, com a mesma forma e data."""

    def atendimentos_do_registro(self, request, pk):
        return list(inicio.base_devedores(cliente=get_object_or_404(Cliente, pk=pk)))


# ---------- Contas a pagar ----------
class ContasPagar(ModuloFinanceiro, GeraRecorrentes, ListView):
    template_name = "financeiro/contas_pagar.html"
    paginate_by = 15
    context_object_name = "despesas"

    def get_queryset(self):
        self.hoje = timezone.localdate()
        self.form, self.base, qs = filtros.pagar(self.request.GET, self.hoje)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        faixas = services.faixas_a_pagar(self.base, self.hoje)
        ctx.update({
            "form": self.form, "hoje": self.hoje, "faixas": faixas,
            "total": sum((f["valor"] for f in faixas), 0), "querystring": parametros.urlencode(),
            "formas": FormaPagamento.choices,
        })
        return ctx


# ---------- Fluxo de caixa ----------
class FluxoCaixa(ModuloFinanceiro, TemplateView):
    template_name = "financeiro/fluxo_caixa.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        form = FiltroPeriodoForm(self.request.GET or None)
        periodo = form.periodo_escolhido()
        agrupar = "mes" if self.request.GET.get("agrupar") == "mes" else "dia"
        ctx.update({
            "form": form, "periodo": periodo, "agrupar": agrupar,
            "fluxo": services.fluxo_de_caixa(periodo, agrupar),
            "projecao": services.projecao_30_dias(),
        })
        return ctx


# ---------- Recebimentos ----------
class RecebimentoLista(PermissaoFinanceiro, ListaCrud):
    model = Recebimento
    template_name = "financeiro/recebimento_lista.html"
    campos_busca = filtros.CAMPOS_BUSCA_RECEBIMENTO

    def get_queryset(self):
        qs = super().get_queryset().select_related("atendimento__cliente", "atendimento__aluno", "atendimento__tipo_servico", "criado_por")
        self.form, qs = filtros.recebimentos(qs, self.request.GET)
        self.filtrado = qs
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({
            "form": self.form,
            "total": self.filtrado.validos().aggregate(t=Sum("valor"))["t"] or 0,
        })
        return ctx


class RecebimentoDetalhe(PermissaoFinanceiro, DetalheCrud):
    model = Recebimento
    template_name = "financeiro/recebimento_detalhe.html"

    def get_queryset(self):
        return super().get_queryset().select_related(
            "atendimento__cliente", "atendimento__aluno", "atendimento__tipo_servico", "criado_por", "alterado_por", "estornado_por")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["auditoria"] = auditoria_de(Entidade.RECEBIMENTO, self.object.pk)
        ctx["pode_estornar"] = self.request.user.has_perm("financeiro.estornar_recebimento") and not self.object.estornado
        ctx["pode_editar"] = self.request.user.has_perm("financeiro.change_recebimento") and not self.object.estornado
        ctx["pode_excluir"] = self.request.user.has_perm("financeiro.estornar_recebimento")
        return ctx


class RecebimentoCriar(ModuloFinanceiro, FormView):
    """Registro pela área financeira: escolhe o atendimento (a regra é a mesma da tela do atendimento)."""
    permission_required = ["financeiro.ver_financeiro", "financeiro.add_recebimento"]
    template_name = "form_generico.html"
    form_class = RecebimentoForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["usuario"] = self.request.user
        return kwargs

    def get_initial(self):
        inicial = super().get_initial()
        if self.request.GET.get("atendimento", "").isdigit():
            inicial["atendimento"] = self.request.GET["atendimento"]
        return inicial

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({"titulo": "Novo recebimento", "url_voltar": reverse("recebimento_lista")})
        return ctx

    def form_valid(self, form):
        recebimento = form.salvar()
        if recebimento is None:
            return self.form_invalid(form)
        messages.success(self.request, "Recebimento registrado.")
        return redirect(recebimento)

    def form_invalid(self, form):
        messages.error(self.request, "Não foi possível salvar. Corrija os campos destacados.")
        return super().form_invalid(form)


class RecebimentoEditar(ModuloFinanceiro, FormView):
    permission_required = ["financeiro.ver_financeiro", "financeiro.change_recebimento"]
    template_name = "form_generico.html"
    form_class = RecebimentoEdicaoForm

    @cached_property
    def object(self):
        return get_object_or_404(Recebimento.objects.select_related("atendimento__cliente", "atendimento__aluno"), pk=self.kwargs["pk"])

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(recebimento=self.object, usuario=self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({"titulo": f"Editar recebimento #{self.object.pk}", "object": self.object})
        return ctx

    def form_valid(self, form):
        if form.salvar() is None:
            return self.form_invalid(form)
        messages.success(self.request, "Recebimento atualizado.")
        return redirect(self.object)

    def form_invalid(self, form):
        messages.error(self.request, "Não foi possível salvar. Corrija os campos destacados.")
        return super().form_invalid(form)


class RecebimentoEstornar(ModuloFinanceiro, FormView):
    """Estorno com motivo obrigatório. O recebimento continua registrado e some do caixa."""
    permission_required = ["financeiro.ver_financeiro", "financeiro.estornar_recebimento"]
    template_name = "financeiro/estornar.html"
    form_class = EstornoForm

    @cached_property
    def object(self):
        return get_object_or_404(Recebimento.objects.select_related("atendimento__cliente", "atendimento__aluno"), pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["object"] = self.object
        return ctx

    def form_valid(self, form):
        try:
            regras.estornar_recebimento(self.object, form.cleaned_data["motivo"], self.request.user)
        except ValidationError as erro:
            form.add_error(None, erro)
            return self.form_invalid(form)
        messages.success(self.request, "Recebimento estornado.")
        return redirect(self.object)

    def form_invalid(self, form):
        messages.error(self.request, "Não foi possível salvar. Corrija os campos destacados.")
        return super().form_invalid(form)


# ---------- Despesas ----------
class DespesaLista(PermissaoFinanceiro, GeraRecorrentes, ListaCrud):
    model = Despesa
    template_name = "financeiro/despesa_lista.html"
    campos_busca = filtros.CAMPOS_BUSCA_DESPESA

    def get_queryset(self):
        qs = super().get_queryset().select_related("categoria", "tipo_servico")
        self.form, qs = filtros.despesas(qs, self.request.GET)
        self.filtrado = qs
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({"form": self.form, "total": self.filtrado.aggregate(t=Sum("valor"))["t"] or 0,
                    "formas": FormaPagamento.choices})
        return ctx


class DespesaDetalhe(PermissaoFinanceiro, DetalheCrud):
    model = Despesa
    template_name = "financeiro/despesa_detalhe.html"

    def get_queryset(self):
        return super().get_queryset().select_related("categoria", "tipo_servico", "criado_por", "alterado_por", "origem")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({"auditoria": auditoria_de(Entidade.DESPESA, self.object.pk), "formas": FormaPagamento.choices})
        return ctx


class _FormularioDespesa:
    form_class = DespesaForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["usuario"] = self.request.user
        return kwargs


class _CategoriaNoFormulario:
    """Para o "+ Nova categoria" do formulário: só o Administrador vê o botão (e o servidor confere de novo)."""
    template_name = "financeiro/despesa_form.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["pode_criar_categoria"] = self.request.user.has_perm("financeiro.add_categoriadespesa")
        return ctx


class DespesaCriar(PermissaoFinanceiro, _CategoriaNoFormulario, _FormularioDespesa, CriarCrud):
    model = Despesa
    extra_context = {"titulo": "Nova despesa", "url_voltar": reverse_lazy("despesa_lista")}
    mensagem_sucesso = "Despesa registrada."


class DespesaEditar(PermissaoFinanceiro, _CategoriaNoFormulario, _FormularioDespesa, EditarCrud):
    model = Despesa
    extra_context = {"titulo": "Editar despesa"}


class DespesaExcluir(PermissaoFinanceiro, ExcluirCrud):
    model = Despesa
    success_url = reverse_lazy("despesa_lista")

    def form_valid(self, form):
        try:
            regras.excluir_despesa(self.object, self.request.user)
        except ValidationError as erro:
            messages.error(self.request, "; ".join(erro.messages))
            return self.render_to_response(self.get_context_data(form=form))
        messages.success(self.request, "Despesa excluída.")
        return redirect(self.success_url)


class DespesaPagar(ModuloFinanceiro, View):
    """Botão "Marcar como paga" (só POST)."""
    permission_required = ["financeiro.ver_financeiro", "financeiro.change_despesa"]
    http_method_names = ["post"]

    def post(self, request, pk):
        despesa = get_object_or_404(Despesa, pk=pk)
        form = PagarDespesaForm(request.POST)
        if form.is_valid():
            try:
                regras.pagar_despesa(despesa, form.cleaned_data["data"], form.cleaned_data["forma"], request.user)
                messages.success(request, "Despesa marcada como paga.")
            except ValidationError as erro:
                messages.error(request, "; ".join(erro.messages))
        else:
            for erros in form.errors.values():
                messages.error(request, erros[0])
        return redirect(request.POST.get("voltar") if (request.POST.get("voltar") or "").startswith("/financeiro/") else despesa)


class DespesaComprovante(ModuloFinanceiro, View):
    """Entrega o comprovante só a quem pode ver o Financeiro; o arquivo fica fora de pastas públicas."""
    permission_required = ["financeiro.ver_financeiro", "financeiro.view_despesa"]

    def get(self, request, pk):
        despesa = get_object_or_404(Despesa, pk=pk)
        if not despesa.comprovante:
            raise Http404("Esta despesa não tem comprovante.")
        try:
            arquivo = despesa.comprovante.open("rb")
        except FileNotFoundError:
            raise Http404("Arquivo não encontrado.")
        tipo = mimetypes.guess_type(despesa.comprovante.name)[0] or "application/octet-stream"
        resposta = FileResponse(arquivo, content_type=tipo, as_attachment=False,
                                filename=os.path.basename(despesa.comprovante.name))
        resposta["X-Content-Type-Options"] = "nosniff"
        resposta["Cache-Control"] = "private, no-store"
        return resposta


# ---------- Categorias de despesa ----------
class CategoriaLista(PermissaoFinanceiro, ListaCrud):
    model = CategoriaDespesa
    template_name = "financeiro/categoria_lista.html"
    campos_busca = ["nome"]


class CategoriaCriar(PermissaoFinanceiro, CriarCrud):
    model = CategoriaDespesa
    form_class = CategoriaDespesaForm
    extra_context = {"titulo": "Nova categoria de despesa", "url_voltar": reverse_lazy("categoria_despesa_lista")}


class CategoriaCriarRapida(ModuloFinanceiro, View):
    """Cria a categoria na hora (sem sair do formulário de despesa). Só POST; devolve JSON para o formulário."""
    permission_required = ["financeiro.ver_financeiro", "financeiro.add_categoriadespesa"]
    http_method_names = ["post"]

    def post(self, request):
        form = CategoriaRapidaForm(request.POST)
        if not form.is_valid():
            return JsonResponse({"erro": " ".join(form.errors["nome"])}, status=400)
        categoria = form.save()
        return JsonResponse({"id": categoria.pk, "nome": categoria.nome}, status=201)


class CategoriaEditar(PermissaoFinanceiro, EditarCrud):
    model = CategoriaDespesa
    form_class = CategoriaDespesaForm
    extra_context = {"titulo": "Editar categoria de despesa"}


class CategoriaExcluir(PermissaoFinanceiro, ExcluirCrud):
    model = CategoriaDespesa
    success_url = reverse_lazy("categoria_despesa_lista")


# ---------- Relatório mensal ----------
def _mes_do_pedido(request):
    """?mes=AAAA-MM (campo "month" do navegador); inválido ou ausente = mês atual."""
    try:
        d = datetime.strptime(request.GET.get("mes", ""), "%Y-%m").date()
        if 2000 <= d.year <= 2100:
            return d
    except ValueError:
        pass
    return timezone.localdate().replace(day=1)


class RelatorioMensal(ModuloFinanceiro, TemplateView):
    template_name = "financeiro/relatorio.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        mes = _mes_do_pedido(self.request)
        ctx.update({
            "mes": mes, "r": services.relatorio_mensal(mes.year, mes.month),
            "fechado": regras.mes_fechado(mes), "gerado_em": timezone.localtime(),
        })
        return ctx


class RelatorioCsv(ModuloFinanceiro, View):
    def get(self, request):
        mes = _mes_do_pedido(request)
        r = services.relatorio_mensal(mes.year, mes.month)
        resposta, w = resposta_csv(f"resultado_{mes:%Y-%m}.csv")
        w.writerow(["Resultado do mês", f"{mes:%m/%Y}", "Regime de caixa"])
        w.writerow([])
        w.writerow(["Receitas por categoria de serviço", "Valor"])
        for rotulo, valor in r["receitas"]:
            w.writerow([rotulo, numero_br(valor)])
        w.writerow(["Total da receita (VAP)", numero_br(r["recebido"])])
        w.writerow(["  Parte de terceiros (repasse), fora da receita", numero_br(r["terceiros"])])
        w.writerow([])
        w.writerow(["Despesas pagas por categoria", "Valor"])
        for nome, valor in r["despesas"]:
            w.writerow([texto_seguro(nome), numero_br(valor)])
        w.writerow(["Total de despesas pagas", numero_br(r["pago"])])
        w.writerow(["  das quais diretas (de serviços)", numero_br(r["despesas_diretas"])])
        w.writerow(["  das quais gerais", numero_br(r["despesas_gerais_pagas"])])
        w.writerow([])
        w.writerow(["Resultado (receita - despesas pagas)", numero_br(r["resultado"])])
        w.writerow(["Margem (%)", "" if r["margem"] is None else f"{r['margem']:.1f}".replace(".", ",")])
        w.writerow([])
        w.writerow(["Lucro por serviço (competência)", "Receita", "Despesas diretas", "Lucro", "Margem (%)"])
        for l in r["margem_servico"]:
            w.writerow([texto_seguro(l["nome"]), numero_br(l["receita"]), numero_br(l["despesas"]), numero_br(l["lucro"]),
                        "" if l["margem"] is None else f"{l['margem']:.1f}".replace(".", ",")])
        return resposta


# ---------- Fechamento de mês ----------
class Meses(ModuloFinanceiro, TemplateView):
    template_name = "financeiro/meses.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        atual = timezone.localdate().replace(day=1)
        registros = {f.mes: f for f in FechamentoMes.objects.select_related("fechado_por", "reaberto_por")}
        linhas = []
        for i in range(24):
            mes = periodos.primeiro_dia_meses_atras(atual, i)
            f = registros.get(mes)
            linhas.append({
                "mes": mes, "registro": f, "fechado": bool(f and f.fechado), "reaberto": bool(f and not f.fechado),
                "pode_fechar": mes < atual,
            })
        ctx.update({
            "linhas": linhas, "pode_fechar": self.request.user.has_perm("financeiro.fechar_mes"),
            "historico": RegistroAuditoria.objects.filter(entidade=Entidade.MES).select_related("usuario").order_by("-data_hora")[:15],
        })
        return ctx


class MesAlterar(ModuloFinanceiro, View):
    """Fecha ou reabre um mês (POST com mes=AAAA-MM)."""
    permission_required = ["financeiro.ver_financeiro", "financeiro.fechar_mes"]
    http_method_names = ["post"]
    acao = "fechar"

    def post(self, request):
        try:
            mes = datetime.strptime(request.POST.get("mes", ""), "%Y-%m").date()
        except ValueError:
            messages.error(request, "Mês inválido.")
            return redirect("meses")
        try:
            if self.acao == "fechar":
                regras.fechar_mes(mes, request.user)
                messages.success(request, f"Mês {mes:%m/%Y} fechado.")
            else:
                regras.reabrir_mes(mes, request.user)
                messages.success(request, f"Mês {mes:%m/%Y} reaberto.")
        except ValidationError as erro:
            messages.error(request, "; ".join(erro.messages))
        return redirect("meses")
