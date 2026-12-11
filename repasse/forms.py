from django import forms

from .regras import SITUACOES_REPASSE


class _MesInput(forms.DateInput):
    input_type = "month"

    def format_value(self, value):
        return value.strftime("%Y-%m") if hasattr(value, "strftime") else value


class MesField(forms.DateField):
    """Campo <input type=month> (2026-12) que vira o primeiro dia do mês."""
    widget = _MesInput

    def to_python(self, valor):
        if valor in self.empty_values:
            return None
        try:
            ano, mes = str(valor).split("-")
            from datetime import date
            return date(int(ano), int(mes), 1)
        except (ValueError, TypeError):
            raise forms.ValidationError("Mês inválido.")


class FiltroRepasseForm(forms.Form):
    q = forms.CharField(label="Busca", required=False, max_length=80)
    mes = MesField(label="Mês", required=False)
    pagamento = forms.ChoiceField(
        label="Pagamento do cliente", required=False,
        choices=[("", "Todos"), ("pago", "Pago"), ("parcial", "Parcial"), ("a_receber", "A Receber (inclui parcial)")])
    repasse = forms.ChoiceField(label="Situação do repasse", required=False, choices=[("", "Todas")] + SITUACOES_REPASSE)
    ordem = forms.ChoiceField(
        label="Ordenar por", required=False,
        choices=[("data_desc", "Data (mais recente)"), ("data_asc", "Data (mais antiga)"),
                 ("valor_desc", "Valor (maior)"), ("valor_asc", "Valor (menor)")])


class RepassarPlacasForm(forms.Form):
    from financeiro.models import FormaPagamento
    forma = forms.ChoiceField(choices=FormaPagamento.choices, error_messages={"required": "Informe a forma de pagamento."})
    data = forms.DateField(required=False)

    def clean_data(self):
        from django.utils import timezone
        data = self.cleaned_data.get("data") or timezone.localdate()
        if data > timezone.localdate():
            raise forms.ValidationError("A data não pode ser no futuro.")
        return data


class ConfiguracaoRepasseForm(forms.ModelForm):
    class Meta:
        from financeiro.models import ConfiguracaoRepasse
        model = ConfiguracaoRepasse
        fields = ["percentual_vap", "empresa_nome"]
        error_messages = {"percentual_vap": {"required": "Informe o percentual da VAP.", "invalid": "Informe um número válido."}}
