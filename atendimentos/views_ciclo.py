"""
Botões "Marcar como concluído", "Marcar como pago", "Desfazer pagamento" e "Reabrir" dos 5 módulos (Atendimentos,
Vip/Preparação, Regravações, Consultas e Vistoria Cautelar). O código é um só: cada módulo só diz QUAIS atendimentos
pertencem ao registro (`atendimentos_do_registro`) e para onde voltar. As regras estão em `atendimentos/ciclo.py`.
Só POST; permissão conferida no servidor.
"""
from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from django.shortcuts import redirect

from financeiro.dinheiro import reais
from financeiro.models import FormaPagamento

from . import ciclo


class _DataInput(forms.DateInput):
    input_type = "date"


class ConcluirForm(forms.Form):
    data_conclusao = forms.DateField(label="Data da conclusão", required=False, error_messages={"invalid": "Data inválida."})


class PagarForm(forms.Form):
    forma = forms.ChoiceField(
        label="Forma de pagamento", choices=FormaPagamento.choices,
        error_messages={"required": "Escolha a forma de pagamento.", "invalid_choice": "Forma de pagamento inválida."})
    data = forms.DateField(label="Data do pagamento", required=False, error_messages={"invalid": "Data inválida."})
    valor = forms.DecimalField(
        label="Valor (R$)", required=False, max_digits=10, decimal_places=2, min_value=0,
        error_messages={"invalid": "Informe um valor válido, por exemplo 150.00.", "min_value": "O valor não pode ser negativo."})

    def __init__(self, *args, pode_ajustar=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.pode_ajustar = pode_ajustar

    def clean_data(self):
        return (self.cleaned_data.get("data") or timezone.localdate()) if self.pode_ajustar else timezone.localdate()

    def clean_valor(self):
        return self.cleaned_data.get("valor") if self.pode_ajustar else None


class AcaoCiclo(PermissionRequiredMixin, View):
    """Base: o módulo define como achar os atendimentos do registro e a URL de volta."""
    http_method_names = ["post"]

    def atendimentos_do_registro(self, request, pk):
        raise NotImplementedError

    def url_padrao(self, pk):
        raise NotImplementedError

    def voltar(self, request, pk):
        destino = request.POST.get("voltar", "")
        if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
            return destino
        return self.url_padrao(pk)

    def post(self, request, pk):
        atendimentos = self.atendimentos_do_registro(request, pk)
        try:
            self.executar(request, pk, atendimentos)
        except ValidationError as erro:
            messages.error(request, " ".join(erro.messages))
        return redirect(self.voltar(request, pk))

    def executar(self, request, pk, atendimentos):
        raise NotImplementedError


class Concluir(AcaoCiclo):
    permission_required = "atendimentos.change_atendimento"

    def executar(self, request, pk, atendimentos):
        form = ConcluirForm(request.POST)
        if not form.is_valid():
            raise ValidationError([e for erros in form.errors.values() for e in erros])
        self.concluir(request, pk, atendimentos, form.cleaned_data["data_conclusao"])
        messages.success(request, "Serviço marcado como concluído. O pagamento é separado: marque como pago quando receber.")

    def concluir(self, request, pk, atendimentos, data):
        ciclo.concluir(atendimentos, request.user, data)


class Pagar(AcaoCiclo):
    permission_required = "financeiro.add_recebimento"

    def executar(self, request, pk, atendimentos):
        form = PagarForm(request.POST, pode_ajustar=request.user.has_perm("financeiro.change_recebimento"))
        if not form.is_valid():
            raise ValidationError([e for erros in form.errors.values() for e in erros])
        c = form.cleaned_data
        qtd, total = self.pagar(request, pk, atendimentos, c["forma"], c["data"], c["valor"])
        messages.success(request, f"Marcado como pago: {reais(total)} recebidos (Financeiro).")

    def pagar(self, request, pk, atendimentos, forma, data, valor):
        return ciclo.pagar(atendimentos, forma, data, request.user, valor)


class DesfazerPagamento(AcaoCiclo):
    permission_required = "financeiro.estornar_recebimento"

    def executar(self, request, pk, atendimentos):
        self.desfazer(request, pk, atendimentos, request.POST.get("motivo", ""))
        messages.success(request, "Pagamento desfeito. O estorno ficou registrado no Financeiro e no histórico.")

    def desfazer(self, request, pk, atendimentos, motivo):
        ciclo.desfazer_pagamento(atendimentos, motivo, request.user)


class Reabrir(AcaoCiclo):
    permission_required = "atendimentos.reabrir"

    def executar(self, request, pk, atendimentos):
        self.reabrir(request, pk, atendimentos)
        messages.success(request, "Serviço reaberto (em andamento). Fica registrado no histórico.")

    def reabrir(self, request, pk, atendimentos):
        ciclo.reabrir(atendimentos, request.user)
