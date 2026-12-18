"""O filtro da lista de Consultas e Vistoria Cautelar: a tela e o relatório em PDF usam esta mesma consulta."""
from django.db.models import Q

from atendimentos.models import Atendimento

from . import regras
from .forms import A_RECEBER, PAGO, FiltroForm


def filtrar(modulo, params):
    """(formulário, atendimentos do módulo já filtrados e ordenados, com `saldo`)."""
    qs = regras.com_saldo(regras.atendimentos_do_modulo(modulo))
    filtro = FiltroForm(params)
    if filtro.is_valid():
        c = filtro.cleaned_data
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
    return filtro, qs.order_by("-data_atendimento", "-id")
