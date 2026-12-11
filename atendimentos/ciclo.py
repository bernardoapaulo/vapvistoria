"""
Ciclo de vida de um serviço, em DUAS perguntas independentes (único lugar que as responde, para os 5 módulos):
  - Situação do serviço: em andamento ... Concluído (data da conclusão).
  - Pagamento: A Receber ou Pago (calculado pelos Recebimentos do Financeiro).

REGRAS
- Concluir NUNCA cria recebimento. Concluído e não pago = devedor / conta a receber.
- Pagar cria o recebimento NA HORA, uma única vez (clicar de novo não duplica: já está pago). Pode ser antes de concluir.
- Desfazer pagamento estorna os recebimentos (ficam registrados; nada é apagado). Reabrir volta o serviço a "em andamento".
- Tudo em transação, trava mês fechado (via Financeiro) e deixa histórico de quem fez e quando.
- Pequenos reparos: o repasse (20% VAP / 80% terceirizada) é criado pelo próprio recebimento (financeiro.repasse).
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from financeiro import regras as financeiro
from financeiro.dinheiro import ZERO, centavos, reais

from . import historico
from .models import Atendimento

Status = Atendimento.Status


def _travar(atendimentos):
    ids = sorted({a.pk for a in atendimentos})
    return list(Atendimento.objects.select_for_update().filter(pk__in=ids).order_by("pk"))


def _sincronizar_regravacao(a, forma="", data=None):
    """A regravação guarda a própria situação de recebimento: acompanha o que aconteceu no atendimento dela."""
    from regravacoes.models import RegistroRegravacao
    r = RegistroRegravacao.objects.filter(atendimento=a).first()
    if r is None:
        return
    a.refresh_from_db(fields=["valor_pago", "valor_cobrado", "desconto"])
    S = RegistroRegravacao.Situacao
    if a.pago and r.recebimento_situacao != S.RECEBIDO:
        r.recebimento_situacao, r.forma_pagamento, r.data_recebimento = S.RECEBIDO, forma or r.forma_pagamento, data or r.data_recebimento
    elif not a.pago and r.recebimento_situacao == S.RECEBIDO:
        r.recebimento_situacao = S.PENDENTE
    else:
        return
    r.save(update_fields=["recebimento_situacao", "forma_pagamento", "data_recebimento", "alterado_em"])


def situacao(a):
    """Os dois rótulos que as telas mostram: (situação do serviço, pagamento)."""
    if a.status == Status.CANCELADO:
        return a.get_status_display(), "—"
    if a.pago:
        pagamento = "Pago"
    elif a.valor_pago > 0:
        pagamento = f"Parcial (falta {reais(a.valor_em_aberto)})"
    else:
        pagamento = "A Receber"
    return a.get_status_display(), pagamento


@transaction.atomic
def concluir(atendimentos, usuario, data=None):
    """Marca como Concluído (sem recebimento). Quem já está concluído não muda (idempotente). Devolve quantos mudaram."""
    data = data or timezone.localdate()
    if data > timezone.localdate():
        raise ValidationError("A data da conclusão não pode ser no futuro.")
    mudou = 0
    for a in _travar(atendimentos):
        if a.status == Status.CONCLUIDO:
            continue
        if a.status == Status.CANCELADO:
            raise ValidationError("Atendimento cancelado não pode ser concluído.")
        historico.alterar_status(a, Status.CONCLUIDO, usuario, data_conclusao=data)
        mudou += 1
    if not mudou:
        raise ValidationError("Este serviço já está concluído (talvez em outra aba). Atualize a página.")
    return mudou


@transaction.atomic
def pagar(atendimentos, forma, data, usuario, valor=None):
    """
    Marca como Pago: um recebimento do SALDO de cada serviço (ou de `valor`, só quando é um serviço único).
    Quem já está pago é ignorado; se nada sobrar a pagar, avisa (clique repetido não duplica). Devolve (quantidade, total).
    """
    data = data or timezone.localdate()
    lista = [a for a in _travar(atendimentos) if a.status != Status.CANCELADO]
    abertos = [a for a in lista if a.valor_em_aberto > 0]
    if not abertos:
        raise ValidationError("Este serviço já está pago (talvez em outra aba). Atualize a página.")
    if valor is not None and len(abertos) > 1:
        if centavos(valor) != sum((centavos(a.valor_em_aberto) for a in abertos), ZERO):
            raise ValidationError("O valor só pode ser alterado quando se paga um serviço de cada vez.")
        valor = None                      # é o total de todos: cada serviço paga o seu saldo
    total = ZERO
    for a in abertos:
        parcela = centavos(valor) if valor is not None else centavos(a.valor_em_aberto)
        financeiro.registrar_recebimento(a, parcela, data, forma, "Marcado como pago", usuario)
        total += parcela
        _sincronizar_regravacao(a, forma, data)
    return len(abertos), total


@transaction.atomic
def desfazer_pagamento(atendimentos, motivo, usuario):
    """Estorna os recebimentos (ficam registrados como estornados). Devolve a quantidade de recebimentos estornados."""
    motivo = (motivo or "").strip() or "Pagamento desfeito"
    recebimentos = [r for a in _travar(atendimentos) for r in a.recebimentos.validos()]
    if not recebimentos:
        raise ValidationError("Este serviço não tem pagamento para desfazer.")
    financeiro.exigir_mes_aberto(*[r.data for r in recebimentos], acao="desfazer o pagamento")
    for r in recebimentos:
        financeiro.estornar_recebimento(r, motivo, usuario)
    for a in {r.atendimento_id: r.atendimento for r in recebimentos}.values():
        _sincronizar_regravacao(a)
    return len(recebimentos)


@transaction.atomic
def reabrir(atendimentos, usuario):
    """Volta o serviço concluído para "Em andamento" (o pagamento, se houver, continua: desfaça-o à parte)."""
    mudou = 0
    for a in _travar(atendimentos):
        if a.status != Status.CONCLUIDO:
            continue
        historico.alterar_status(a, Status.EM_ANDAMENTO, usuario)
        mudou += 1
    if not mudou:
        raise ValidationError("Este serviço não está concluído.")
    return mudou
