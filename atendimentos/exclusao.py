"""
Exclusão de serviços, pagamentos e registros (VIP/Preparação e Regravação): um único lugar para todos os módulos.

"Excluir" = arquivar (ver contas/arquivo.py): o pagamento é estornado, o registro some das listas e dos totais e fica
guardado com quem, quando e por quê. Tudo numa transação só; repetir a operação (clique duplo) não faz nada.
Quem pode chamar é conferido nas views.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from agenda.models import Agendamento
from cadastros import comprovantes, historico_aluno
from cadastros.models import Aluno, HistoricoAluno
from financeiro import regras as financeiro
from financeiro import repasse
from financeiro.dinheiro import ZERO, reais
from financeiro.models import Recebimento, RegistroAuditoria
from regravacoes import regras as regras_regravacao
from regravacoes.models import RegistroRegravacao
from servicos.models import TipoServico
from vip_preparacao import regras as regras_vip
from vip_preparacao.models import RegistroVip

from . import ciclo, historico
from .models import Atendimento, HistoricoAtendimento

MES_FECHADO = "O mês de {data:%m/%Y} está fechado. Reabra o mês para excluir este pagamento."
CAMPOS = ["excluido_em", "excluido_por", "motivo_exclusao"]


def validar_motivo(motivo):
    motivo = (motivo or "").strip()
    if len(motivo) < 3:
        raise ValidationError("Informe o motivo da exclusão.")
    return motivo[:300]


def _marcar(objeto, motivo, usuario):
    objeto.excluido_em, objeto.excluido_por, objeto.motivo_exclusao = timezone.now(), usuario, motivo


def _desmarcar(objeto):
    objeto.excluido_em, objeto.excluido_por, objeto.motivo_exclusao = None, None, ""


def impedimentos(recebimentos):
    """O que impede excluir: mês fechado ou repasse já pago (só para pagamentos que ainda valem)."""
    textos = []
    for r in recebimentos:
        if r.estornado:
            continue
        if financeiro.mes_fechado(r.data):
            textos.append(MES_FECHADO.format(data=r.data))
        try:
            repasse.exigir_recebimento_estornavel(r)
        except ValidationError as erro:
            textos.extend(erro.messages)
    return list(dict.fromkeys(textos))


def descricao_dos_pagamentos(recebimentos):
    """"2 pagamentos registrados no Financeiro (R$ 810,00 e R$ 90,00)"."""
    valores = [reais(r.valor) for r in recebimentos]
    lista = " e ".join([", ".join(valores[:-1]), valores[-1]]) if len(valores) > 1 else valores[0]
    n = len(valores)
    return f"{n} pagamento{'s' if n > 1 else ''} registrado{'s' if n > 1 else ''} no Financeiro ({lista})"


def resumo(atendimentos):
    """O que a tela de confirmação lista antes de excluir."""
    itens, todos = [], []
    for a in atendimentos:
        recebimentos = list(Recebimento.objects.filter(atendimento=a).order_by("data", "id"))
        todos.extend(recebimentos)
        itens.append({
            "atendimento": a, "recebimentos": recebimentos,
            "agendamentos": list(Agendamento.todos.filter(atendimento=a)),
        })
    validos = [r for r in todos if not r.estornado]
    return {
        "itens": itens, "pagamentos": len(validos), "total": sum((r.valor for r in validos), ZERO),
        "aviso_pagamentos": descricao_dos_pagamentos(validos) if validos else "",
        "impedimentos": impedimentos(validos),
        "aluno": Aluno.objects.filter(atendimento_curso__in=[a.pk for a in atendimentos]).first(),
    }


def _arquivar_recebimento(r, motivo, usuario):
    if not r.estornado:
        r = financeiro.estornar_recebimento(r, motivo, usuario)
    _marcar(r, motivo, usuario)
    r.save(update_fields=CAMPOS)
    financeiro.auditar(
        RegistroAuditoria.Entidade.RECEBIMENTO, r.pk, "excluido",
        f"Pagamento de {reais(r.valor)} excluído. Motivo: {motivo}", usuario)


@transaction.atomic
def excluir_recebimento(recebimento, motivo, usuario):
    """Devolve o recebimento excluído ou None se ele já estava excluído."""
    motivo = validar_motivo(motivo)
    r = Recebimento.todos.select_for_update().get(pk=recebimento.pk)
    if r.excluido:
        return None
    if financeiro.mes_fechado(r.data):
        raise ValidationError(MES_FECHADO.format(data=r.data))
    a = Atendimento.todos.select_for_update().get(pk=r.atendimento_id)
    _arquivar_recebimento(r, motivo, usuario)
    ciclo._sincronizar_regravacao(a)
    aluno = Aluno.objects.filter(atendimento_curso=a).first()
    if aluno:
        historico_aluno.registrar(
            aluno, HistoricoAluno.Tipo.PAGAMENTO, f"Pagamento excluído: {reais(r.valor)} · {motivo[:150]}", usuario)
    return r


@transaction.atomic
def excluir_atendimentos(atendimentos, motivo, usuario, remover_comprovante=False, desligar_cobranca=False):
    """Exclui os serviços e os pagamentos deles. Devolve quantos serviços saíram (0 = já estavam excluídos)."""
    motivo = validar_motivo(motivo)
    ids = sorted({a.pk for a in atendimentos})
    travados = list(Atendimento.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    if not travados:
        return 0
    faltas = impedimentos(Recebimento.objects.filter(atendimento__in=travados))
    if faltas:
        raise ValidationError(faltas)
    for a in travados:
        for r in Recebimento.objects.filter(atendimento=a):
            _arquivar_recebimento(r, motivo, usuario)
        a.refresh_from_db()
        ciclo._sincronizar_regravacao(a)
        _marcar(a, motivo, usuario)
        a.save(update_fields=CAMPOS + ["atualizado_em"])
        historico._gravar(a, HistoricoAtendimento.Tipo.EXCLUSAO, "", f"Serviço excluído: {motivo[:150]}", usuario)
        _soltar_do_aluno(a, motivo, usuario, remover_comprovante, desligar_cobranca)
    return len(travados)


def _soltar_do_aluno(a, motivo, usuario, remover_comprovante, desligar_cobranca):
    aluno = Aluno.objects.select_for_update().filter(atendimento_curso=a).first()
    if not aluno:
        return
    Aluno.objects.filter(pk=aluno.pk).update(atendimento_curso=None)
    aluno.atendimento_curso = None
    historico_aluno.registrar(
        aluno, HistoricoAluno.Tipo.PAGAMENTO, f"Serviço do curso excluído · {motivo[:150]}", usuario)
    if remover_comprovante:
        comprovantes.remover(aluno, usuario)
    if desligar_cobranca and aluno.cobranca_ativa:
        aluno.cobranca_ativa = False
        aluno.save(update_fields=["cobranca_ativa"])


@transaction.atomic
def restaurar_atendimento(atendimento, usuario):
    """O serviço volta SEM os pagamentos (os estornos não são desfeitos: registre-os de novo)."""
    a = Atendimento.todos.select_for_update().get(pk=atendimento.pk)
    if not a.excluido:
        return False
    _desmarcar(a)
    a.save(update_fields=CAMPOS + ["atualizado_em"])
    historico._gravar(a, HistoricoAtendimento.Tipo.EXCLUSAO, "", "Serviço restaurado", usuario)
    if a.aluno_id and a.tipo_servico.categoria == TipoServico.Categoria.CAPACITACAO:
        aluno = Aluno.objects.filter(pk=a.aluno_id, atendimento_curso__isnull=True).first()
        if aluno:
            Aluno.objects.filter(pk=aluno.pk).update(atendimento_curso=a)
            historico_aluno.registrar(aluno, HistoricoAluno.Tipo.PAGAMENTO, "Serviço do curso restaurado", usuario)
    return True


# ---------- Registros que geram serviços (VIP/Preparação e Regravação) ----------
def atendimentos_do_registro(registro, incluir_excluidos=False):
    manager = Atendimento.todos if incluir_excluidos else Atendimento.objects
    if isinstance(registro, RegistroVip):
        return list(manager.filter(item_vip__registro_id=registro.pk).order_by("pk"))
    return list(manager.filter(registro_regravacao__pk=registro.pk))


def _anotar(registro, texto, usuario):
    if isinstance(registro, RegistroVip):
        regras_vip._gravar(registro, regras_vip.Tipo.EDICAO, "", texto, usuario)
    else:
        regras_regravacao._gravar(registro, regras_regravacao.Tipo.STATUS, "", texto, usuario)


@transaction.atomic
def excluir_registro(registro, motivo, usuario):
    """Exclui o registro junto com os serviços que ele gerou. False = já estava excluído."""
    motivo = validar_motivo(motivo)
    r = type(registro).todos.select_for_update().get(pk=registro.pk)
    if r.excluido:
        return False
    excluir_atendimentos(atendimentos_do_registro(r), motivo, usuario)
    r.refresh_from_db()
    _marcar(r, motivo, usuario)
    r.save(update_fields=CAMPOS)
    _anotar(r, f"Registro excluído: {motivo[:150]}", usuario)
    return True


@transaction.atomic
def restaurar_registro(registro, usuario):
    r = type(registro).todos.select_for_update().get(pk=registro.pk)
    if not r.excluido:
        return False
    _desmarcar(r)
    r.save(update_fields=CAMPOS)
    for a in atendimentos_do_registro(r, incluir_excluidos=True):
        restaurar_atendimento(a, usuario)
    _anotar(r, "Registro restaurado", usuario)
    return True
