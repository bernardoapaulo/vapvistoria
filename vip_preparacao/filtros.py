"""O filtro da lista de Vip/Preparação: a tela e o relatório em PDF usam esta mesma consulta."""
from django.db.models import Exists, OuterRef, Q

from cadastros.validators import normalizar_placa

from .forms import FiltroVipForm
from .models import ItemServicoVip, RegistroVip

Etapa = RegistroVip.Etapa
Status = RegistroVip.Status
CAMPOS_BUSCA = ["placa", "marca", "modelo", "versao", "cliente__nome", "nota_fiscal"]   # + nomes dos serviços (itens)


def filtro_da_etapa(etapa, hoje):
    """Mesma regra de RegistroVip.etapa, escrita como consulta (a etapa é calculada, não gravada)."""
    andamento = Q(status=Status.EM_ANDAMENTO)
    devolve_ate_hoje = Q(data_devolucao__lte=hoje)
    vip_ate_hoje = Q(data_vip__lte=hoje)
    if etapa == Etapa.ATRASADA:
        return andamento & Q(data_devolucao__lt=hoje)
    if etapa == Etapa.PRONTO:
        return andamento & Q(data_devolucao=hoje)
    if etapa == Etapa.VIP:
        return andamento & ~devolve_ate_hoje & vip_ate_hoje
    if etapa == Etapa.PREPARACAO:
        return andamento & ~devolve_ate_hoje & ~vip_ate_hoje & Q(data_preparacao__lte=hoje)
    if etapa == Etapa.AGUARDANDO:
        return andamento & ~devolve_ate_hoje & ~vip_ate_hoje & Q(data_preparacao__gt=hoje)
    if etapa == Etapa.CONCLUIDO:
        return Q(status=Status.CONCLUIDO)
    return Q()


def filtrar(g, hoje):
    """(formulário, registros filtrados e ordenados, termo, status, etapa). `g` = os parâmetros da tela (GET)."""
    qs = RegistroVip.objects.select_related("cliente").prefetch_related("itens__servico", "itens__atendimento")
    termo = g.get("q", "").strip()
    if termo:
        busca = Q()
        placa = normalizar_placa(termo)
        for campo in CAMPOS_BUSCA:
            busca |= Q(**{f"{campo}__icontains": termo})
        if placa:
            busca |= Q(placa__icontains=placa)   # "abc-1234" acha ABC1234
        busca |= Q(pk__in=ItemServicoVip.objects.filter(servico__nome__icontains=termo).values("registro_id"))
        qs = qs.filter(busca)

    # Por padrão só "Em andamento"; ?status=todos mostra tudo
    status = g.get("status", Status.EM_ANDAMENTO)
    if status in Status.values:
        qs = qs.filter(status=status)
    sem_pagar = Exists(ItemServicoVip.objects.filter(registro=OuterRef("pk")).exclude(
        atendimento__situacao_pagamento="pago"))
    pagamento = g.get("pagamento", "")
    if pagamento == "pago":
        qs = qs.filter(status=Status.CONCLUIDO).filter(~sem_pagar)
    elif pagamento == "a_receber":
        qs = qs.exclude(Q(status=Status.CONCLUIDO) & ~sem_pagar)
    etapa = g.get("etapa", "")
    if etapa in Etapa.values:
        qs = qs.filter(filtro_da_etapa(etapa, hoje))

    filtro = FiltroVipForm(g)
    if filtro.is_valid():
        c = filtro.cleaned_data
        if c["cliente"]:
            qs = qs.filter(cliente=c["cliente"])
        if c["servico"]:
            qs = qs.filter(Exists(ItemServicoVip.objects.filter(registro=OuterRef("pk"), servico=c["servico"])))
        campo = c["campo_data"] or "data_preparacao"
        if c["de"]:
            qs = qs.filter(**{f"{campo}__gte": c["de"]})
        if c["ate"]:
            qs = qs.filter(**{f"{campo}__lte": c["ate"]})
        ordem = c["ordem"] or "-data_preparacao"
    else:
        ordem = "-data_preparacao"
    return filtro, qs.order_by(ordem, "-id"), termo, status, etapa
