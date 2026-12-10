"""
Repasse dos PEQUENOS REPAROS: só a parte da VAP é receita; o resto é de uma empresa terceirizada.

REGRAS (único lugar que calcula, grava e estorna repasses)
- O percentual vem de `ConfiguracaoRepasse` (padrão 20% VAP / 80% repasse), nunca do código.
- Cada `Recebimento` de atendimento de categoria "Pequenos reparos" ganha UM `RepasseRecebimento` (idempotente):
  percentual aplicado, valor da VAP e valor a repassar no momento do pagamento. Mudar o percentual depois não
  altera o histórico.
- Arredondamento: VAP = valor x percentual, ROUND_HALF_UP em 2 casas; repasse = valor - VAP (a soma sempre fecha).
- `Recebimento.valor` continua sendo o dinheiro que entrou (100%). Receita da VAP = valor - repasse
  (`receita_vap`); os repasses NÃO são despesa nem receita: ficam numa lista própria ("A repassar" / "Repassado").
- Caixa real: entra o valor inteiro; sai o repasse na data em que é pago.
- Tudo roda em transação, trava mês fechado e deixa registro na auditoria.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Case, DecimalField, ExpressionWrapper, F, Sum, Value, When
from django.db.models.functions import Coalesce, Round
from django.utils import timezone

from servicos.models import TipoServico

from .dinheiro import ZERO, centavos, reais
from .models import ConfiguracaoRepasse, FormaPagamento, Recebimento, RegistroAuditoria, RepasseRecebimento

CATEGORIA_REPASSE = TipoServico.Categoria.REPAROS
CEM = Decimal("100.00")
Entidade = RegistroAuditoria.Entidade
DECIMAL = DecimalField(max_digits=12, decimal_places=2)


# ---------- Cálculo ----------
def percentual_vap():
    return ConfiguracaoRepasse.obter().percentual_vap


def dividir(valor, percentual=None):
    """(valor da VAP, valor a repassar). VAP arredondada em centavos (meio para cima); repasse = resto."""
    percentual = percentual_vap() if percentual is None else Decimal(percentual)
    valor = centavos(valor)
    vap = centavos(valor * percentual / CEM)
    return vap, valor - vap


def tem_repasse(atendimento):
    return atendimento.tipo_servico.categoria == CATEGORIA_REPASSE


def expressao_receita(campo_valor_final):
    """
    Expressão SQL: parte da VAP de um valor, para os serviços de pequenos reparos (o resto = 100%).
    Usada no dashboard e no financeiro (competência) para só contar a receita da VAP.
    """
    pct = Value(percentual_vap(), output_field=DECIMAL)
    return Case(
        When(tipo_servico__categoria=CATEGORIA_REPASSE,
             then=Round(ExpressionWrapper(campo_valor_final * pct / Value(CEM, output_field=DECIMAL), output_field=DECIMAL), 2)),
        default=campo_valor_final, output_field=DECIMAL)


# ---------- Consultas ----------
def parcelas_validas():
    """Repasses de recebimentos que valem (não estornados)."""
    return RepasseRecebimento.objects.filter(recebimento__estornado_em__isnull=True)


def a_repassar():
    return parcelas_validas().filter(repassado_em__isnull=True)


def total_a_repassar():
    return a_repassar().aggregate(t=Sum("valor_repasse"))["t"] or ZERO


def repassado_no_periodo(periodo):
    return parcelas_validas().filter(repassado_em__gte=periodo.inicio, repassado_em__lte=periodo.fim)


def total_repassado_no_periodo(periodo):
    return repassado_no_periodo(periodo).aggregate(t=Sum("valor_repasse"))["t"] or ZERO


def receita_vap(recebimentos):
    """Receita da VAP de um queryset de recebimentos válidos: dinheiro que entrou menos a parte de terceiros."""
    r = recebimentos.aggregate(t=Sum("valor"), rep=Sum("repasse__valor_repasse"))
    return (r["t"] or ZERO) - (r["rep"] or ZERO)


def valor_de_terceiros(recebimentos):
    return recebimentos.aggregate(t=Sum("repasse__valor_repasse"))["t"] or ZERO


# ---------- Gravação ----------
def criar_parcela(recebimento):
    """Chamada por `regras.registrar_recebimento` (já dentro da transação e com mês aberto). Idempotente."""
    if not tem_repasse(recebimento.atendimento):
        return None
    existente = RepasseRecebimento.objects.filter(recebimento=recebimento).first()
    if existente:
        return existente
    percentual = percentual_vap()
    vap, repasse = dividir(recebimento.valor, percentual)
    return RepasseRecebimento.objects.create(
        recebimento=recebimento, percentual_vap=percentual, valor_vap=vap, valor_repasse=repasse)


def exigir_recebimento_editavel(recebimento, novo_valor):
    """Se o repasse deste recebimento já foi pago, o valor não pode mudar (estorne o repasse antes)."""
    parcela = RepasseRecebimento.objects.filter(recebimento=recebimento).first()
    if parcela and parcela.repassado and centavos(novo_valor) != recebimento.valor:
        raise ValidationError(
            "O repasse deste recebimento já foi pago à empresa terceirizada. Estorne o repasse antes de alterar o valor.")


def exigir_recebimento_estornavel(recebimento):
    parcela = RepasseRecebimento.objects.filter(recebimento=recebimento).first()
    if parcela and parcela.repassado:
        raise ValidationError(
            "O repasse deste recebimento já foi pago à empresa terceirizada. Estorne o repasse antes de estornar o recebimento.")


def recalcular_parcela(recebimento, usuario):
    """Valor do recebimento mudou: recalcula a divisão com o MESMO percentual guardado (o histórico não muda)."""
    parcela = RepasseRecebimento.objects.select_for_update().filter(recebimento=recebimento).first()
    if parcela is None:
        return None
    vap, repasse = dividir(recebimento.valor, parcela.percentual_vap)
    if (vap, repasse) != (parcela.valor_vap, parcela.valor_repasse):
        antes = f"VAP {reais(parcela.valor_vap)} / repasse {reais(parcela.valor_repasse)}"
        parcela.valor_vap, parcela.valor_repasse = vap, repasse
        parcela.save(update_fields=["valor_vap", "valor_repasse"])
        from .regras import auditar
        auditar(Entidade.REPASSE, parcela.pk, "recalculado",
                f"Divisão recalculada ({antes} -> VAP {reais(vap)} / repasse {reais(repasse)}).", usuario)
    return parcela


@transaction.atomic
def repassar(ids, data, forma, usuario):
    """
    Marca repasses como pagos à empresa terceirizada (vários de uma vez). Idempotente: o que já foi repassado
    é ignorado. Devolve (quantidade, total). Bloqueia mês fechado e data futura.
    """
    from .regras import auditar, exigir_mes_aberto
    if data is None:
        raise ValidationError("Informe a data do repasse.")
    if data > timezone.localdate():
        raise ValidationError("A data do repasse não pode ser no futuro.")
    if forma not in FormaPagamento.values:
        raise ValidationError("Escolha a forma de pagamento do repasse.")
    exigir_mes_aberto(data, acao="registrar repasses")
    parcelas = list(parcelas_validas().select_for_update().filter(pk__in=list(ids), repassado_em__isnull=True)
                    .select_related("recebimento__atendimento"))
    if not parcelas:
        raise ValidationError("Nada a repassar: os itens escolhidos já foram repassados ou não existem.")
    total = ZERO
    for p in parcelas:
        if data < p.recebimento.data:
            raise ValidationError(
                f"O repasse do recebimento #{p.recebimento_id} não pode ser anterior ao recebimento ({p.recebimento.data:%d/%m/%Y}).")
    for p in parcelas:
        p.repassado_em, p.forma_repasse, p.repassado_por = data, forma, usuario
        p.save(update_fields=["repassado_em", "forma_repasse", "repassado_por"])
        total += p.valor_repasse
        auditar(Entidade.REPASSE, p.pk, "repassado",
                f"Repasse de {reais(p.valor_repasse)} pago em {data:%d/%m/%Y} ({dict(FormaPagamento.choices)[forma]}).", usuario)
    return len(parcelas), total


@transaction.atomic
def estornar_repasse(parcela, motivo, usuario):
    """Desfaz um repasse pago (volta para "A repassar"). Exige motivo, mês aberto e fica no histórico."""
    from .regras import auditar, exigir_mes_aberto
    p = RepasseRecebimento.objects.select_for_update().get(pk=parcela.pk)
    motivo = (motivo or "").strip()
    if not p.repassado:
        raise ValidationError("Este repasse ainda não foi pago.")
    if len(motivo) < 3:
        raise ValidationError("Informe o motivo do estorno do repasse.")
    exigir_mes_aberto(p.repassado_em, acao="estornar repasses")
    antes = f"{p.repassado_em:%d/%m/%Y}"
    p.repassado_em, p.forma_repasse, p.repassado_por = None, "", None
    p.save(update_fields=["repassado_em", "forma_repasse", "repassado_por"])
    auditar(Entidade.REPASSE, p.pk, "estornado", f"Repasse de {reais(p.valor_repasse)} pago em {antes} estornado. Motivo: {motivo}", usuario)
    return p


# ---------- Dados já existentes (comando de correção) ----------
def recebimentos_sem_divisao():
    """Recebimentos válidos de pequenos reparos que ainda não têm divisão (lançados quando era 100% receita)."""
    return (Recebimento.objects.validos().filter(atendimento__tipo_servico__categoria=CATEGORIA_REPASSE, repasse__isnull=True)
            .select_related("atendimento__tipo_servico").order_by("data", "id"))
