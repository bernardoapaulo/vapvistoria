"""
Cobrança do curso do aluno: quando vira Recebimento no Financeiro e quando o aluno é DEVEDOR.

REGRAS
- Valor: `aluno.valor_curso` (copiado do curso no cadastro; só o Administrador altera). Zero ou vazio = sem cobrança.
- Só cobra quem tem `cobranca_ativa`. Os alunos que já existiam (importados ou cadastrados antes desta regra) ficam como
  "histórico": já foram pagos e controlados fora do sistema, então não geram devedor nem recebimento.
- PAGO = o atendimento do curso do aluno (`atendimento_curso`) está pago pelos recebimentos NÃO estornados. O recebimento
  nasce junto com o comprovante (mesma transação) ou, sem arquivo, com motivo obrigatório, pelo MESMO código dos outros módulos
  (`financeiro.regras.registrar_recebimento`: mês fechado, auditoria e histórico do atendimento já tratados lá).
- DEVEDOR = cobrança ativa, valor maior que zero, situação Inscrito, Aprovado ou Reprovado e ainda não pago. Interessado,
  Ausente e Cancelado não são devedores.
- Atrasado = depois do término da turma; turma sem término: mais de 30 dias do cadastro.
- Idempotência: o aluno é bloqueado (SELECT FOR UPDATE) durante o registro e só tem UM atendimento de curso; pago de novo, anexar de
  novo, trocar o arquivo ou clicar duas vezes nunca cria outro recebimento.
- Remover o comprovante NÃO apaga o recebimento: só o estorno (com motivo, histórico e mês aberto) o desfaz.
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from atendimentos import historico as historico_atendimento
from atendimentos.models import Atendimento
from financeiro import regras as regras_financeiro
from financeiro.dinheiro import ZERO, centavos, reais

from . import comprovantes, historico_aluno
from .models import Aluno, ComprovanteAluno, HistoricoAluno

PAGO, A_RECEBER, SEM_COBRANCA = "pago", "a_receber", "sem_cobranca"
TEXTOS = {PAGO: "Pago", A_RECEBER: "A Receber", SEM_COBRANCA: "Sem cobrança"}
SITUACOES_DEVEDORAS = (Aluno.Situacao.INSCRITO, Aluno.Situacao.APROVADO, Aluno.Situacao.REPROVADO)
DIAS_SEM_TERMINO = 30
Sit = Atendimento.SituacaoPagamento


def tem_valor(aluno):
    return (aluno.valor_curso or ZERO) > 0


def situacao(aluno):
    """Chave da situação do pagamento do curso: pago, a_receber ou sem_cobranca (texto em TEXTOS)."""
    atendimento = aluno.atendimento_curso if aluno.atendimento_curso_id else None
    if atendimento and atendimento.situacao_pagamento == Sit.PAGO:
        return PAGO
    if aluno.cobranca_ativa and tem_valor(aluno) and aluno.situacao in SITUACOES_DEVEDORAS:
        return A_RECEBER
    return SEM_COBRANCA


# ---------- Consultas (banco) ----------
_PAGO = Q(atendimento_curso__situacao_pagamento=Sit.PAGO)


def q_devedor():
    return Q(cobranca_ativa=True, valor_curso__gt=0, situacao__in=SITUACOES_DEVEDORAS) & ~_PAGO


def filtrar_por_pagamento(qs, chave):
    if chave == PAGO:
        return qs.filter(_PAGO)
    if chave == A_RECEBER:
        return qs.filter(q_devedor())
    if chave == SEM_COBRANCA:
        return qs.filter(~_PAGO & ~q_devedor())
    return qs


def alunos_devedores():
    return Aluno.objects.filter(q_devedor()).select_related("turma", "curso", "atendimento_curso")


def atrasado(aluno, hoje=None):
    hoje = hoje or timezone.localdate()
    termino = aluno.turma.data_termino
    if termino:
        return hoje > termino
    return (hoje - aluno.data_cadastro) > timedelta(days=DIAS_SEM_TERMINO)


def linhas_de_devedores(hoje=None):
    """Uma linha por aluno devedor, para a página Devedores e a caixa da página inicial (mais antigos primeiro)."""
    hoje = hoje or timezone.localdate()
    linhas = []
    for a in alunos_devedores().order_by("data_cadastro", "nome"):
        linhas.append({"aluno": a, "valor": a.valor_curso, "dias": max((hoje - a.data_cadastro).days, 0), "atrasado": atrasado(a, hoje)})
    return linhas


def total_devido(linhas):
    return sum((l["valor"] for l in linhas), ZERO)


# ---------- Pagamento ----------
def _atendimento_do_curso(aluno, data, usuario):
    """O serviço de capacitação (sem cliente) que carrega o recebimento. Um por aluno; reaproveitado depois de um estorno."""
    a = aluno.atendimento_curso
    if a is None:
        a = Atendimento.objects.create(
            cliente=None, tipo_servico=aluno.curso, aluno=aluno, data_atendimento=data, valor_cobrado=aluno.valor_curso,
            desconto=ZERO, status=Atendimento.Status.CONCLUIDO, data_conclusao=data, registrado_por=usuario)
        historico_atendimento.registrar_criacao(a, usuario)
        Aluno.objects.filter(pk=aluno.pk).update(atendimento_curso=a)       # update: não gera linha de edição no histórico
        aluno.atendimento_curso = a
        return a
    a = Atendimento.objects.select_for_update().get(pk=a.pk)
    if not a.recebimentos.validos().exists():
        a.valor_cobrado, a.desconto = aluno.valor_curso, ZERO               # o valor do aluno pode ter mudado depois do estorno
        a.save(update_fields=["valor_cobrado", "desconto", "atualizado_em"])
    if a.status != Atendimento.Status.CONCLUIDO:
        historico_atendimento.alterar_status(a, Atendimento.Status.CONCLUIDO, usuario, data)
    return a


@transaction.atomic
def registrar_pagamento(aluno, usuario, *, forma, data, valor, dados_arquivo=None, motivo=""):
    """
    Registra o pagamento do curso e/ou o comprovante, tudo numa transação: se algo falhar, nada é criado.
    Devolve {"recebimento": Recebimento|None, "acao_comprovante": ...|None}.
    """
    aluno = (Aluno.objects.select_for_update(of=("self",))
             .select_related("curso", "turma", "atendimento_curso").get(pk=aluno.pk))
    motivo = (motivo or "").strip()
    deve = situacao(aluno) != PAGO and aluno.cobranca_ativa and tem_valor(aluno)
    tinha_arquivo = ComprovanteAluno.objects.filter(aluno=aluno).exists()
    recebimento = None
    if deve:
        if not aluno.curso_id:
            raise ValidationError("Defina o curso do aluno antes de registrar o pagamento.")
        if valor is None or centavos(valor) != centavos(aluno.valor_curso):
            raise ValidationError(f"Confirme o valor do curso ({reais(aluno.valor_curso)}). Só o Administrador o altera, no cadastro do aluno.")
        if dados_arquivo is None and not tinha_arquivo and len(motivo) < 3:
            raise ValidationError("Sem comprovante, informe o motivo (por exemplo: pagou em dinheiro no balcão).")
        atendimento = _atendimento_do_curso(aluno, data, usuario)
        observacao = "Curso do aluno" + ("" if dados_arquivo or tinha_arquivo else f" · sem comprovante: {motivo}")
        recebimento = regras_financeiro.registrar_recebimento(atendimento, valor, data, forma, observacao, usuario)
        historico_aluno.registrar(
            aluno, HistoricoAluno.Tipo.PAGAMENTO,
            f"Pagamento registrado: {reais(recebimento.valor)} · {recebimento.get_forma_display()} · {data:%d/%m/%Y}"
            + ("" if dados_arquivo or tinha_arquivo else " · sem comprovante"), usuario)
    elif dados_arquivo is None:
        raise ValidationError("Escolha o arquivo do comprovante.")
    acao = comprovantes.anexar(aluno, dados_arquivo, usuario) if dados_arquivo is not None else None
    return {"recebimento": recebimento, "acao_comprovante": acao}


@transaction.atomic
def estornar_pagamento(aluno, usuario, motivo):
    """Estorna o(s) recebimento(s) do curso (nunca apaga). Mês fechado barra (ValidationError) e nada muda."""
    aluno = Aluno.objects.select_for_update(of=("self",)).select_related("atendimento_curso").get(pk=aluno.pk)
    atendimento = aluno.atendimento_curso
    abertos = list(atendimento.recebimentos.validos()) if atendimento else []
    if not abertos:
        raise ValidationError("Este aluno não tem pagamento para estornar.")
    for r in abertos:
        regras_financeiro.estornar_recebimento(r, motivo, usuario)
    total = sum((r.valor for r in abertos), Decimal("0.00"))
    historico_aluno.registrar(
        aluno, HistoricoAluno.Tipo.PAGAMENTO, f"Pagamento estornado: {reais(total)} · {motivo.strip()[:150]}", usuario)
    return total
