"""
Lista "Repasse Serviços": uma linha por atendimento CONCLUÍDO de pequenos reparos (de qualquer módulo: Atendimentos,
Vip/Preparação...), sem tabela duplicada. Os números da divisão saem de `financeiro.repasse`.

- Valor VAP e Total a repassar são calculados sobre o VALOR COBRADO (com o percentual vigente), para mostrar o combinado
  mesmo quando o cliente ainda não pagou. Só entram na receita / no repasse a pagar quando o cliente paga
  (o snapshot é gravado em cada recebimento).
- Os demais serviços de um mesmo Vip/atendimento múltiplo são atendimentos separados: ficam 100% VAP e não aparecem aqui.
"""
from decimal import Decimal

from django.db.models import Case, CharField, DecimalField, F, Q, Sum, Value, When
from django.db.models.functions import Coalesce

from atendimentos.models import Atendimento
from dashboard.services import SALDO, VALOR_FINAL
from financeiro import repasse
from financeiro.dinheiro import ZERO

AGUARDANDO, SEM_DIVISAO, A_REPASSAR, PARCIAL, REPASSADO = "aguardando", "sem_divisao", "a_repassar", "parcial", "repassado"
SITUACOES_REPASSE = [
    (AGUARDANDO, "Aguardando pagamento do cliente"), (A_REPASSAR, "A repassar"), (PARCIAL, "Repassado em parte"),
    (REPASSADO, "Repassado"), (SEM_DIVISAO, "Pagamento anterior à regra (sem divisão)"),
]
DECIMAL = DecimalField(max_digits=12, decimal_places=2)
ORDENS = {
    "data_desc": ("-data_atendimento", "-id"), "data_asc": ("data_atendimento", "id"),
    "valor_desc": ("-valor_total", "-id"), "valor_asc": ("valor_total", "id"),
}


def servicos():
    valido = Q(recebimentos__estornado_em__isnull=True)
    zero = Value(ZERO, output_field=DECIMAL)
    return (
        Atendimento.objects.filter(status=Atendimento.Status.CONCLUIDO, tipo_servico__categoria=repasse.CATEGORIA_REPASSE)
        .select_related("veiculo", "cliente", "aluno", "tipo_servico")
        .annotate(
            saldo=SALDO, valor_total=VALOR_FINAL,
            valor_vap=repasse.expressao_receita(VALOR_FINAL),
            rep_recebido=Coalesce(Sum("recebimentos__repasse__valor_repasse", filter=valido), zero, output_field=DECIMAL),
            rep_pago=Coalesce(Sum("recebimentos__repasse__valor_repasse",
                                  filter=valido & Q(recebimentos__repasse__repassado_em__isnull=False)), zero, output_field=DECIMAL),
        )
        .annotate(
            a_repassar_total=F("valor_total") - F("valor_vap"),
            situacao_repasse=Case(
                When(valor_pago=0, then=Value(AGUARDANDO)),
                When(rep_recebido=0, then=Value(SEM_DIVISAO)),
                When(rep_pago=0, then=Value(A_REPASSAR)),
                When(rep_pago__gte=F("rep_recebido"), then=Value(REPASSADO)),
                default=Value(PARCIAL), output_field=CharField()),
        )
    )


def filtrar(qs, dados):
    termo = (dados.get("q") or "").strip()
    if termo:
        qs = qs.filter(Q(veiculo__placa__icontains=termo.replace("-", "").replace(" ", "").upper())
                       | Q(veiculo__marca__icontains=termo) | Q(veiculo__modelo__icontains=termo)
                       | Q(cliente__nome__icontains=termo))
    mes = dados.get("mes")
    if mes:
        qs = qs.filter(data_atendimento__year=mes.year, data_atendimento__month=mes.month)
    pagamento = dados.get("pagamento")
    if pagamento == "pago":
        qs = qs.filter(saldo__lte=0)
    elif pagamento == "parcial":
        qs = qs.filter(situacao_pagamento=Atendimento.SituacaoPagamento.PARCIAL)
    elif pagamento == "a_receber":
        qs = qs.filter(saldo__gt=0)
    if dados.get("repasse"):
        qs = qs.filter(situacao_repasse=dados["repasse"])
    return qs.order_by(*ORDENS.get(dados.get("ordem") or "data_desc", ORDENS["data_desc"]))


def totais(qs):
    """Totais do filtro aplicado (todas as páginas): recebido, VAP e a repassar."""
    recebido = vap = repassar = ZERO
    for pago, v, r in qs.order_by().values_list("valor_pago", "valor_vap", "a_repassar_total"):
        recebido, vap, repassar = recebido + pago, vap + v, repassar + r
    return {"recebido": recebido, "vap": vap, "a_repassar": repassar}


def rotulo_situacao_repasse(chave):
    return dict(SITUACOES_REPASSE)[chave]
