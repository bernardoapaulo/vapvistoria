"""
Confere se TODO serviço finalizado está no Financeiro (nunca fora do sistema): pago = Recebimento (entrada de caixa);
não pago = atendimento concluído com saldo (conta a receber). Só LISTA identificadores e tipos de problema: nada de
nome, CPF, telefone ou valores. A correção (`corrigir`) só mexe no que é seguro refazer e roda em modo de simulação
por padrão.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum

from atendimentos.models import Atendimento
from regravacoes import regras as regras_regravacao
from regravacoes.models import RegistroRegravacao
from vip_preparacao.models import ItemServicoVip, RegistroVip

from . import regras
from .dinheiro import ZERO

Situacao = RegistroRegravacao.Situacao


def _regravacoes_concluidas():
    return RegistroRegravacao.objects.filter(cancelada=False, data_concluida__isnull=False, tecnico__isnull=False)


def problemas():
    """Lista de (tipo, modulo, id, descrição curta). Vazia = tudo certo."""
    achados = []
    # Regravação concluída que não virou atendimento no Financeiro (ou recebida sem o recebimento)
    for r in _regravacoes_concluidas().select_related("atendimento"):
        if not r.atendimento_id or r.lancado_em is None:
            achados.append(("regravacao_sem_lancamento", "regravacoes", r.pk, "concluída e fora do Financeiro"))
        elif r.recebimento_situacao == Situacao.RECEBIDO and not r.atendimento.recebimentos.validos().exists():
            achados.append(("regravacao_sem_recebimento", "regravacoes", r.pk, "marcada como recebida, sem recebimento"))
    # Vip concluído com serviço sem atendimento
    for item in (ItemServicoVip.objects.filter(registro__status=RegistroVip.Status.CONCLUIDO, registro__excluido_em__isnull=True,
                                             atendimento__isnull=True)):
        achados.append(("vip_item_sem_atendimento", "vip", item.registro_id, "serviço concluído sem atendimento"))
    # Atendimento concluído cujo "pago" não bate com a soma dos recebimentos válidos
    soma = Sum("recebimentos__valor", filter=Q(recebimentos__estornado_em__isnull=True))
    for a in Atendimento.objects.filter(status=Atendimento.Status.CONCLUIDO).annotate(soma=soma):
        if (a.soma or ZERO) != a.valor_pago:
            achados.append(("pagamento_desatualizado", "atendimentos", a.pk, "valor pago diferente dos recebimentos"))
    return achados


def corrigir(gravar=False):
    """
    Refaz o que é seguro: lança no Financeiro as regravações concluídas e recalcula o valor pago desatualizado.
    O Vip sem atendimento NÃO é corrigido sozinho (precisa de decisão humana). Sem `gravar`, só conta.
    Devolve {"corrigidos": n, "pendentes": [(tipo, modulo, id, motivo)...]}.
    """
    corrigidos, pendentes = 0, []
    for tipo, modulo, pk, descricao in problemas():
        if tipo in ("regravacao_sem_lancamento", "regravacao_sem_recebimento"):
            if gravar:
                try:
                    with transaction.atomic():
                        regras_regravacao.lancar(RegistroRegravacao.objects.get(pk=pk), None)
                except ValidationError as erro:
                    pendentes.append((tipo, modulo, pk, " ".join(erro.messages)))
                    continue
            corrigidos += 1
        elif tipo == "pagamento_desatualizado":
            if gravar:
                regras.recalcular_pagamento(Atendimento.objects.get(pk=pk))
            corrigidos += 1
        else:
            pendentes.append((tipo, modulo, pk, descricao))
    return {"corrigidos": corrigidos, "pendentes": pendentes}
