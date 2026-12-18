"""
Filtros das abas do Financeiro, num só lugar: a TELA e o PDF usam as mesmas funções, para os números nunca divergirem.
Cada função recebe os parâmetros do GET (ou o texto equivalente enviado pelo formulário do PDF). Campo inválido é
ignorado, como na tela.
"""
from django import forms
from django.db.models import Q
from django.utils import timezone

from cadastros.models import Cliente
from dashboard import inicio

from . import repasse, services
from .models import CategoriaDespesa, FormaPagamento

CAMPOS_BUSCA_RECEBIMENTO = ["atendimento__cliente__nome", "atendimento__aluno__nome", "atendimento__tipo_servico__nome", "observacao"]
CAMPOS_BUSCA_DESPESA = ["descricao", "fornecedor", "categoria__nome"]


def validar(form_class, params):
    """(formulário, dados válidos)."""
    form = form_class(params or None)
    form.is_valid()
    return form, getattr(form, "cleaned_data", {})


def buscar(qs, termo, campos):
    """A busca "?q=" das listas."""
    termo = (termo or "").strip()
    if not termo:
        return qs
    filtro = Q()
    for campo in campos:
        filtro |= Q(**{f"{campo}__icontains": termo})
    return qs.filter(filtro)


class _Data(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


def _clientes():
    return Cliente.objects.only("id", "nome").order_by("nome")


class FiltroReceberForm(forms.Form):
    cliente = forms.ModelChoiceField(queryset=_clientes(), required=False, empty_label="Todos")
    de = forms.DateField(required=False, widget=_Data())
    ate = forms.DateField(required=False, widget=_Data())
    faixa = forms.ChoiceField(required=False, choices=[("", "Todas")] + [
        ("a_vencer", "A vencer"), ("1_30", "1 a 30 dias"), ("31_60", "31 a 60 dias"), ("mais_60", "Mais de 60 dias")])


class FiltroPagarForm(forms.Form):
    categoria = forms.ModelChoiceField(queryset=CategoriaDespesa.objects.all(), required=False, empty_label="Todas")
    faixa = forms.ChoiceField(required=False, choices=[("", "Todas")] + [
        ("vencidas", "Vencidas"), ("hoje", "Vencem hoje"), ("7_dias", "Próximos 7 dias"),
        ("30_dias", "8 a 30 dias"), ("depois", "Mais adiante")])


class FiltroRecebimentoForm(forms.Form):
    forma = forms.ChoiceField(required=False, choices=[("", "Todas")] + FormaPagamento.choices)
    situacao = forms.ChoiceField(required=False, choices=[("", "Válidos"), ("estornados", "Estornados"), ("todos", "Todos")])
    cliente = forms.ModelChoiceField(queryset=_clientes(), required=False, empty_label="Todos")
    de = forms.DateField(required=False, widget=_Data())
    ate = forms.DateField(required=False, widget=_Data())


class FiltroDespesaForm(forms.Form):
    situacao = forms.ChoiceField(required=False, choices=[
        ("", "Todas"), ("em_aberto", "Em aberto"), ("vencidas", "Vencidas"), ("pagas", "Pagas")])
    categoria = forms.ModelChoiceField(queryset=CategoriaDespesa.objects.all(), required=False, empty_label="Todas")
    de = forms.DateField(required=False, widget=_Data())
    ate = forms.DateField(required=False, widget=_Data())


class FiltroDevedoresForm(forms.Form):
    q = forms.CharField(required=False)
    cliente = forms.ModelChoiceField(queryset=_clientes(), required=False, empty_label="Todos")
    de = forms.DateField(required=False, widget=_Data())
    ate = forms.DateField(required=False, widget=_Data())
    atrasados = forms.BooleanField(required=False)
    ordem = forms.ChoiceField(required=False, choices=[
        ("maior_valor", "Maior valor devido"), ("mais_antigo", "Serviço mais antigo"),
        ("mais_atrasado", "Mais atrasados primeiro"), ("nome", "Nome do cliente")])


class FiltroRepasseAPagar(forms.Form):
    q = forms.CharField(required=False, max_length=80)
    situacao = forms.ChoiceField(required=False, choices=[("a_repassar", "A repassar"), ("repassado", "Repassado"), ("todos", "Todos")])


def receber(params, hoje):
    """(form, base sem a faixa — é a dos totais —, lista com a faixa aplicada)."""
    form, d = validar(FiltroReceberForm, params)
    base = services.a_receber_base(d.get("cliente") and d["cliente"].pk, d.get("de"), d.get("ate"))
    base = base.select_related("cliente", "aluno", "tipo_servico")
    return form, base, services.filtrar_faixa_receber(base, d.get("faixa"), hoje).order_by("data_atendimento", "id")


def devedores(params, hoje):
    """(form, uma linha por cliente devedor)."""
    form, d = validar(FiltroDevedoresForm, params)
    linhas = inicio.devedores(
        hoje, termo=(d.get("q") or "").strip(), cliente=d.get("cliente"), de=d.get("de"), ate=d.get("ate"),
        so_atrasados=bool(d.get("atrasados")), ordem=d.get("ordem") or inicio.ORDEM_PADRAO)
    return form, linhas


def pagar(params, hoje):
    form, d = validar(FiltroPagarForm, params)
    base = services.a_pagar_base(d.get("categoria") and d["categoria"].pk)
    return form, base, services.filtrar_faixa_pagar(base, d.get("faixa"), hoje).order_by("vencimento", "id")


def recebimentos(qs, params):
    form, d = validar(FiltroRecebimentoForm, params)
    situacao = d.get("situacao")
    if situacao == "estornados":
        qs = qs.estornados()
    elif situacao != "todos":
        qs = qs.validos()
    if d.get("forma"):
        qs = qs.filter(forma=d["forma"])
    if d.get("cliente"):
        qs = qs.filter(atendimento__cliente=d["cliente"])
    if d.get("de"):
        qs = qs.filter(data__gte=d["de"])
    if d.get("ate"):
        qs = qs.filter(data__lte=d["ate"])
    return form, qs


def despesas(qs, params, hoje=None):
    form, d = validar(FiltroDespesaForm, params)
    hoje = hoje or timezone.localdate()
    situacao = d.get("situacao")
    if situacao == "em_aberto":
        qs = qs.em_aberto()
    elif situacao == "vencidas":
        qs = qs.em_aberto().filter(vencimento__lt=hoje)
    elif situacao == "pagas":
        qs = qs.pagas()
    if d.get("categoria"):
        qs = qs.filter(categoria=d["categoria"])
    if d.get("de"):
        qs = qs.filter(vencimento__gte=d["de"])
    if d.get("ate"):
        qs = qs.filter(vencimento__lte=d["ate"])
    return form, qs


def repasses(params):
    """(form, situação, parcelas)."""
    qs = (repasse.parcelas_validas()
          .select_related("recebimento__atendimento__veiculo", "recebimento__atendimento__tipo_servico", "repassado_por")
          .order_by("repassado_em", "recebimento__data", "id"))
    form = FiltroRepasseAPagar(params)
    dados = form.cleaned_data if form.is_valid() else {}
    situacao = dados.get("situacao") or "a_repassar"
    if situacao == "a_repassar":
        qs = qs.filter(repassado_em__isnull=True)
    elif situacao == "repassado":
        qs = qs.filter(repassado_em__isnull=False).order_by("-repassado_em", "-id")
    termo = (dados.get("q") or "").strip()
    if termo:
        qs = qs.filter(Q(recebimento__atendimento__veiculo__placa__icontains=termo.replace("-", "").replace(" ", "").upper())
                       | Q(recebimento__atendimento__cliente__nome__icontains=termo))
    return form, situacao, qs
