from decimal import Decimal

from django import forms
from django.utils import timezone

from atendimentos.forms import SelectComDados, _DataInput
from cadastros import textos
from cadastros.models import Cliente
from cadastros.validators import normalizar_placa, validar_placa
from financeiro.dinheiro import reais
from financeiro.models import FormaPagamento
from servicos.models import TipoServico

PAGO, A_RECEBER = "pago", "a_receber"


class ServicoRapidoForm(forms.Form):
    """Formulário "Novo" de Consultas e Vistoria Cautelar (o módulo define a categoria dos serviços)."""
    placa = forms.CharField(
        label="Placa", max_length=8, validators=[validar_placa],
        error_messages={"required": "Informe a placa do veículo."},
        help_text="Formato antigo (ABC1234) ou Mercosul (ABC1D23).")
    marca = forms.CharField(
        label="Marca", max_length=60, required=False,
        widget=forms.TextInput(attrs={"list": "lista-marcas", "autocomplete": "off", "placeholder": "Ex.: Fiat"}),
        help_text="Opcional. Se a placa já tem marca e modelo, eles são preenchidos sozinhos.")
    modelo = forms.CharField(
        label="Modelo", max_length=80, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Ex.: Uno Mille"}))
    cliente = forms.ModelChoiceField(
        label="Cliente", queryset=Cliente.objects.none(), empty_label="Selecione o cliente",
        error_messages={"required": "Selecione o cliente.", "invalid_choice": "Cliente inválido."})
    data = forms.DateField(
        label="Data", widget=_DataInput(),
        error_messages={"required": "Informe a data.", "invalid": "Data inválida."})
    servico = forms.ModelChoiceField(
        label="Serviço", queryset=TipoServico.objects.none(), empty_label="Selecione o serviço",
        error_messages={"required": "Selecione o serviço.", "invalid_choice": "Serviço inválido."})
    valor = forms.DecimalField(
        label="Valor (R$)", max_digits=10, decimal_places=2, min_value=Decimal("0.01"), required=False,
        error_messages={"invalid": "Informe um valor válido, por exemplo 150.00.",
                        "min_value": "O valor deve ser maior que zero."})
    pagamento = forms.ChoiceField(
        label="Pagamento", choices=[(PAGO, "Pago"), (A_RECEBER, "A Receber")], widget=forms.RadioSelect,
        error_messages={"required": "Escolha Pago ou A Receber.", "invalid_choice": "Escolha Pago ou A Receber."})
    forma = forms.ChoiceField(
        label="Forma de pagamento", choices=[("", "Selecione...")] + list(FormaPagamento.choices), required=False,
        error_messages={"invalid_choice": "Forma de pagamento inválida."})
    data_recebimento = forms.DateField(
        label="Data do recebimento", widget=_DataInput(), required=False, error_messages={"invalid": "Data inválida."})
    previsao_pagamento = forms.DateField(
        label="Previsão de pagamento", widget=_DataInput(), required=False,
        help_text="Opcional. Para quem paga no fim do mês.", error_messages={"invalid": "Data inválida."})
    observacoes = forms.CharField(label="Observações", required=False, widget=forms.Textarea(attrs={"rows": 2}))
    token = forms.CharField(widget=forms.HiddenInput, required=False)   # contra duplo clique (a view confere)

    def __init__(self, *args, modulo, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.modulo, self.usuario = modulo, usuario
        hoje = timezone.localdate()
        self.fields["cliente"].queryset = Cliente.objects.order_by("nome")
        servicos = TipoServico.objects.filter(categoria=modulo.categoria, ativo=True).order_by("nome")
        campo = self.fields["servico"]
        campo.widget = SelectComDados(dados={s.pk: {"valor": str(s.valor_padrao)} for s in servicos})
        campo.queryset = servicos
        campo.label_from_instance = lambda s: f"{s.nome} — {reais(s.valor_padrao)}"
        campo.help_text = f"Serviços de {modulo.titulo.lower()} cadastrados em Serviços. O valor padrão preenche o campo Valor."
        self.initial.setdefault("data", hoje)
        self.initial.setdefault("data_recebimento", hoje)
        # Só quem tem a permissão altera o valor: "disabled" ignora o que vier no POST (nem forjando a requisição).
        self.pode_alterar_valor = usuario.has_perm("atendimentos.alterar_valor")
        if not self.pode_alterar_valor:
            self.fields["valor"].disabled = True
            self.fields["valor"].help_text = "Vem do serviço escolhido. Só o Administrador altera o valor."

    def clean_placa(self):
        return normalizar_placa(self.cleaned_data["placa"])

    def clean_marca(self):
        return textos.padronizar_veiculo(self.cleaned_data.get("marca", ""))

    def clean_modelo(self):
        return textos.padronizar_veiculo(self.cleaned_data.get("modelo", ""))

    def clean(self):
        dados = super().clean()
        hoje = timezone.localdate()
        servico = dados.get("servico")
        if servico is not None and (not self.pode_alterar_valor or dados.get("valor") is None):
            dados["valor"] = servico.valor_padrao
            self.errors.pop("valor", None)      # o valor padrão vale (campo desabilitado ou em branco)
        if dados.get("valor") is not None and dados["valor"] <= 0:
            self.add_error("valor" if self.pode_alterar_valor else "servico",
                           "O valor deve ser maior que zero." if self.pode_alterar_valor
                           else "Este serviço está com valor padrão zero. Peça ao administrador para ajustar o serviço.")
        if dados.get("data") and dados["data"] > hoje:
            self.add_error("data", "A data do serviço não pode ser no futuro.")
        if dados.get("pagamento") == PAGO:
            if not dados.get("forma"):
                self.add_error("forma", "Informe a forma de pagamento.")
            dados["data_recebimento"] = dados.get("data_recebimento") or hoje
            if dados["data_recebimento"] > hoje:
                self.add_error("data_recebimento", "A data do recebimento não pode ser no futuro.")
        elif dados.get("pagamento") == A_RECEBER:
            dados["forma"], dados["data_recebimento"] = "", None
            previsao, data = dados.get("previsao_pagamento"), dados.get("data")
            if previsao and data and previsao < data:
                self.add_error("previsao_pagamento", "A previsão não pode ser anterior à data do serviço.")
        return dados


class FiltroForm(forms.Form):
    """Só valida os filtros da lista (GET); valores inválidos são ignorados."""
    q = forms.CharField(required=False)
    de = forms.DateField(required=False)
    ate = forms.DateField(required=False)
    cliente = forms.ModelChoiceField(queryset=Cliente.objects.all(), required=False)
    pagamento = forms.ChoiceField(choices=[(PAGO, "Pago"), (A_RECEBER, "A Receber")], required=False)
    situacao = forms.ChoiceField(choices=[("concluido", "Concluído"), ("andamento", "Em andamento")], required=False)


class ReceberTudoForm(forms.Form):
    forma = forms.ChoiceField(choices=FormaPagamento.choices, error_messages={
        "required": "Escolha a forma de pagamento.", "invalid_choice": "Forma de pagamento inválida."})
    data = forms.DateField(required=False, error_messages={"invalid": "Data inválida."})

    def clean_data(self):
        data = self.cleaned_data.get("data") or timezone.localdate()
        if data > timezone.localdate():
            raise forms.ValidationError("A data do recebimento não pode ser no futuro.")
        return data
