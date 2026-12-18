"""O filtro da lista de Regravações: a tela e o relatório em PDF usam esta mesma consulta."""
from django.db.models import Q

from cadastros.validators import normalizar_placa

from .forms import FiltroRegravacaoForm
from .models import RegistroRegravacao

Status = RegistroRegravacao.Status
Situacao = RegistroRegravacao.Situacao


def _concluida_q():
    return Q(cancelada=False, data_concluida__isnull=False, tecnico__isnull=False)


def filtro_status(status):
    """Mesma regra de RegistroRegravacao.status, escrita como consulta (o status é calculado, não gravado)."""
    if status == Status.CANCELADA:
        return Q(cancelada=True)
    if status == Status.PENDENTE:
        return Q(cancelada=False, pendente=True)
    if status == Status.CONCLUIDA:
        return _concluida_q() & Q(pendente=False)
    nao_cancelada_nem_concluida = Q(cancelada=False, pendente=False) & ~_concluida_q()
    if status == Status.AGENDADA:
        return nao_cancelada_nem_concluida & Q(data_agendada__isnull=False)
    if status == Status.SOLICITADA:
        return nao_cancelada_nem_concluida & Q(data_agendada__isnull=True)
    return Q()


def filtrar(g):
    """(formulário, regravações filtradas e ordenadas, termo). `g` = os parâmetros da tela (GET)."""
    qs = RegistroRegravacao.objects.select_related("parceiro", "cliente", "tecnico").prefetch_related("anexos")
    termo = g.get("q", "").strip()
    if termo:
        placa = normalizar_placa(termo)
        busca = (Q(cliente__nome__icontains=termo) | Q(chassi__icontains=termo.upper())
                 | Q(proprietario__icontains=termo) | Q(parceiro__nome__icontains=termo)
                 | Q(marca__icontains=termo) | Q(modelo__icontains=termo))
        if placa:
            busca |= Q(placa__icontains=placa)
        qs = qs.filter(busca)
    if g.get("status") in Status.values:
        qs = qs.filter(filtro_status(g["status"]))
    servico = g.get("servico")
    if servico == "motor":
        qs = qs.filter(servico_motor=True, servico_chassi=False)
    elif servico == "chassi":
        qs = qs.filter(servico_chassi=True, servico_motor=False)
    elif servico == "ambos":
        qs = qs.filter(servico_motor=True, servico_chassi=True)
    if g.get("recebimento") in Situacao.values:
        qs = qs.filter(recebimento_situacao=g["recebimento"])
    filtro = FiltroRegravacaoForm(g)
    ordem = "-criado_em"
    if filtro.is_valid():
        c = filtro.cleaned_data
        if c["parceiro"]:
            qs = qs.filter(parceiro=c["parceiro"])
        if c["tecnico"]:
            qs = qs.filter(tecnico=c["tecnico"])
        campo = c["campo_data"] or "criado_em"
        sufixo = "__date" if campo == "criado_em" else ""
        if c["de"]:
            qs = qs.filter(**{f"{campo}{sufixo}__gte": c["de"]})
        if c["ate"]:
            qs = qs.filter(**{f"{campo}{sufixo}__lte": c["ate"]})
        ordem = c["ordem"] or ordem
    return filtro, qs.order_by(ordem, "-id"), termo
