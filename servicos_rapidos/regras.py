"""
Regras de Consultas e Vistoria Cautelar. Tudo que grava passa por aqui e roda dentro de `transaction.atomic`: se o
recebimento falhar (mês fechado, valor inválido), o serviço também não é gravado. O dinheiro SEMPRE entra pelo
Financeiro (`financeiro.regras.registrar_recebimento`), que já cuida de mês fechado, histórico e auditoria.
"""
from django.core.exceptions import ValidationError
from django.db import transaction

from atendimentos import historico
from atendimentos.models import Atendimento
from cadastros import textos
from cadastros.models import Veiculo
from cadastros.validators import normalizar_placa
from dashboard.services import SALDO
from financeiro import regras as financeiro
from financeiro.dinheiro import ZERO, centavos, reais


def atendimentos_do_modulo(modulo):
    """Os registros do módulo (a categoria do serviço define a que módulo pertencem), com tudo que a tela mostra."""
    return (Atendimento.objects.filter(tipo_servico__categoria=modulo.categoria)
            .exclude(status=Atendimento.Status.CANCELADO)
            .select_related("cliente", "veiculo", "tipo_servico"))


def com_saldo(qs):
    return qs.annotate(saldo=SALDO)


def a_receber_do_modulo(modulo, cliente=None):
    qs = com_saldo(atendimentos_do_modulo(modulo)).filter(saldo__gt=0)
    return qs.filter(cliente=cliente) if cliente else qs


def _veiculo(placa, cliente, marca="", modelo=""):
    """O veículo da placa (de qualquer cliente) ou um novo. Marca e modelo são opcionais: o que for digitado é
    padronizado (sem duplicar "Fiat" e "FIAT") e gravado no veículo; em branco, o que o veículo já tem é mantido."""
    placa = normalizar_placa(placa)
    marca = textos.canonico(Veiculo, "marca", marca, padronizar=textos.padronizar_veiculo)
    modelo = textos.canonico(Veiculo, "modelo", modelo, padronizar=textos.padronizar_veiculo)
    veiculo = Veiculo.objects.filter(placa=placa).first()
    if veiculo is None:
        return Veiculo.objects.create(placa=placa, proprietario=cliente, marca=marca, modelo=modelo)
    mudou = []
    for campo, novo in (("marca", marca), ("modelo", modelo)):
        if novo and getattr(veiculo, campo) != novo:
            setattr(veiculo, campo, novo)
            mudou.append(campo)
    if mudou:
        veiculo.save(update_fields=mudou)
    return veiculo


@transaction.atomic
def registrar(modulo, *, cliente, placa, data, servico, valor, pago, forma, data_recebimento, previsao, observacoes,
              usuario, marca="", modelo=""):
    """Cria o serviço já CONCLUÍDO. Pago: lança o recebimento agora. A Receber: fica como conta a receber (devedor)."""
    valor = centavos(valor)
    if valor <= 0:
        raise ValidationError("O valor deve ser maior que zero.")
    veiculo = _veiculo(placa, cliente, marca, modelo)
    atendimento = Atendimento.objects.create(
        cliente=cliente, tipo_servico=servico, veiculo=veiculo, data_atendimento=data, valor_cobrado=valor,
        desconto=ZERO, status=Atendimento.Status.CONCLUIDO, data_conclusao=data, observacoes=(observacoes or "").strip(),
        previsao_pagamento=None if pago else previsao, registrado_por=usuario)
    historico.registrar_criacao(atendimento, usuario)
    if pago:
        financeiro.registrar_recebimento(
            atendimento, valor, data_recebimento, forma, f"{modulo.singular} {veiculo.placa}", usuario)
    return atendimento


@transaction.atomic
def receber_tudo(modulo, cliente, forma, data, usuario):
    """Quita, de uma vez, tudo que o cliente deve NESTE módulo (fim do mês). Devolve (quantidade, total)."""
    abertos = list(a_receber_do_modulo(modulo, cliente).order_by("data_atendimento", "id"))
    if not abertos:
        raise ValidationError("Este cliente não tem nada a receber neste módulo.")
    total = ZERO
    for a in abertos:
        saldo = centavos(a.saldo)
        financeiro.registrar_recebimento(a, saldo, data, forma, f"Quitação do mês · {modulo.singular}", usuario)
        total += saldo
    return len(abertos), total


def resumo_de_recebimento(quantidade, total):
    return f"{quantidade} serviço(s) quitado(s), {reais(total)} recebidos."
