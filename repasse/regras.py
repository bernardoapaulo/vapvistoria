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


# ---------- Agrupamento por PLACA (tela e PDF) ----------
LIMITE_PLACAS_PDF = 150          # um PDF com mais placas que isto é recusado (evita pedido gigante)


class GrupoPlaca:
    """Os serviços de pequenos reparos de uma mesma placa, com os totais. Os números são os da lista (valor cobrado x %)."""

    def __init__(self, veiculo_id, placa, veiculo_texto):
        self.veiculo_id, self.placa, self.veiculo_texto = veiculo_id, placa, veiculo_texto
        self.servicos = []
        self.recebido = self.vap = self.a_repassar = ZERO
        self.ultima_data = None

    def somar(self, a):
        self.servicos.append(a)
        self.recebido += a.valor_pago
        self.vap += a.valor_vap
        self.a_repassar += a.a_repassar_total
        if self.ultima_data is None or a.data_atendimento > self.ultima_data:
            self.ultima_data = a.data_atendimento

    @property
    def quantidade(self):
        return len(self.servicos)

    @property
    def situacao_repasse(self):
        """Resumo do repasse da placa: o "pior" estado entre os serviços (a repassar > em parte > aguardando > repassado)."""
        chaves = {a.situacao_repasse for a in self.servicos}
        for chave in (A_REPASSAR, PARCIAL, SEM_DIVISAO, AGUARDANDO):
            if chave in chaves:
                return chave
        return REPASSADO

    @property
    def situacao_repasse_texto(self):
        return rotulo_situacao_repasse(self.situacao_repasse)


def agrupar_por_placa(qs, ordem="recente"):
    """
    Lista de `GrupoPlaca` do queryset filtrado (todas as páginas). Ordem: "recente" = placa com o serviço mais recente
    primeiro (padrão); "placa" = alfabética. Serviço sem veículo cai num grupo "Sem placa".
    """
    grupos = {}
    for a in qs.order_by("data_atendimento", "id"):
        chave = a.veiculo_id or 0
        if chave not in grupos:
            v = a.veiculo
            grupos[chave] = GrupoPlaca(chave, v.placa if v else "Sem placa", f"{v.marca} {v.modelo}".strip() if v else "")
        grupos[chave].somar(a)
    lista = list(grupos.values())
    if ordem == "placa":
        lista.sort(key=lambda g: g.placa)
    else:
        lista.sort(key=lambda g: (g.ultima_data, g.placa), reverse=True)
    return lista


def totais_dos_grupos(grupos):
    return {"recebido": sum((g.recebido for g in grupos), ZERO), "vap": sum((g.vap for g in grupos), ZERO),
            "a_repassar": sum((g.a_repassar for g in grupos), ZERO), "servicos": sum(g.quantidade for g in grupos),
            "placas": len(grupos)}
