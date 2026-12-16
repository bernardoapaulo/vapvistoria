from django import forms
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from financeiro.models import FormaPagamento
from servicos.models import TipoServico

from . import certificados, comprovantes
from .models import Aluno, Cliente, Turma, Veiculo


class _DataInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["nome", "cpf_cnpj", "telefone", "whatsapp", "email", "observacoes", "data_cadastro"]
        widgets = {"data_cadastro": _DataInput(), "observacoes": forms.Textarea(attrs={"rows": 3})}
        error_messages = {
            "nome": {"required": "Informe o nome do cliente."},
        }


class AlunoForm(forms.ModelForm):
    class Meta:
        model = Aluno
        fields = (
            ["nome", "cpf", "identidade", "identidade_orgao", "empresa", "curso", "carga_horaria", "valor_curso", "cobranca_ativa", "situacao", "email", "data_nascimento", "sexo", "celular", "endereco", "numero",
             "bairro", "cidade", "cep", "turma", "observacoes", "data_cadastro"]
            + [campo for campo, _ in Aluno.DOCUMENTOS]
        )
        widgets = {
            "data_cadastro": _DataInput(),
            "data_nascimento": _DataInput(),
            "sexo": forms.RadioSelect(),
            "observacoes": forms.Textarea(attrs={"rows": 3}),
            # FileInput simples: não exibe o link direto do arquivo (ele é protegido por login).
            **{campo: forms.FileInput() for campo, _ in Aluno.DOCUMENTOS},
        }
        error_messages = {
            "nome": {"required": "Informe o nome do aluno."},
            "cpf": {"required": "Informe o CPF do aluno."},
            "data_nascimento": {"required": "Informe a data de nascimento.", "invalid": "Data inválida."},
            "sexo": {"required": "Selecione feminino ou masculino."},
            "celular": {"required": "Informe o celular do aluno."},
            "endereco": {"required": "Informe a rua/logradouro."},
            "cep": {"required": "Informe o CEP."},
            "turma": {"required": "Selecione a turma do aluno."},
            "curso": {"required": "Selecione o curso do aluno."},
        }

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Valor e cobrança: só quem pode alterar valores (Administrador). Os outros não veem os campos.
        if usuario is None or not usuario.has_perm("atendimentos.alterar_valor"):
            del self.fields["valor_curso"], self.fields["cobranca_ativa"]
        else:
            self.fields["cobranca_ativa"].initial = True if not self.instance.pk else self.instance.cobranca_ativa
            self.fields["valor_curso"].help_text = "Vem do curso quando fica em branco. Altere só para dar desconto; zero = cortesia."
            if self.instance.pk and self.instance.pagamento_curso == "pago":
                self.fields["valor_curso"].disabled = True
                self.fields["valor_curso"].help_text = "Curso já pago: para mudar o valor, estorne o pagamento antes."
        # A turma provisória da migração só aparece para quem ainda está nela (a ideia é tirar os alunos de lá).
        atual = self.instance.turma_id if self.instance.pk else None
        self.fields["turma"].queryset = Turma.objects.filter(Q(provisoria=False) | Q(pk=atual)).order_by("-data_inicio", "nome")
        self.fields["turma"].empty_label = "Selecione a turma"
        cursos_qs = TipoServico.objects.filter(categoria="capacitacao").filter(
            Q(ativo=True) | Q(pk=self.instance.curso_id)).order_by("nome")
        self.fields["curso"].queryset = cursos_qs
        self.fields["curso"].required = True
        self.fields["curso"].empty_label = "Selecione o curso"
        self.cargas_dos_cursos = {c.pk: c.carga_horaria for c in cursos_qs if c.carga_horaria}
        self.fields["carga_horaria"].widget.attrs["min"] = 1
        self.fields["carga_horaria"].help_text = "Vem do curso; ajuste se este aluno fez outra carga."
        self.fields["situacao"].required = False
        self.fields["situacao"].help_text = (
            "Interessado (ainda não confirmado) e Cancelado ficam fora das listas da turma e sem certificado.")
        # Autocompletar com os valores já usados (as listas são desenhadas no template, com os mesmos ids).
        self.fields["cidade"].widget.attrs.update({"list": "lista-cidades", "autocomplete": "off"})
        self.fields["bairro"].widget.attrs.update({"list": "lista-bairros", "autocomplete": "off"})
        self.fields["sexo"].choices = Aluno.Sexo.choices  # sem a opção vazia "---------"
        # Para cada documento: mostra link do arquivo atual e opção de removê-lo.
        ordem = []
        for campo, rotulo in Aluno.DOCUMENTOS:
            ordem.append(campo)
            if self.instance.pk and getattr(self.instance, campo):
                url = reverse("aluno_documento", args=[self.instance.pk, campo])
                self.fields[campo].help_text = format_html(
                    '{} <br>Arquivo atual: <a href="{}" target="_blank">abrir</a>. '
                    "Enviar outro arquivo substitui o atual.",
                    self.fields[campo].help_text, url,
                )
                self.fields[f"remover_{campo}"] = forms.BooleanField(
                    required=False, label=f"Remover arquivo: {rotulo.lower()}",
                )
                ordem.append(f"remover_{campo}")
        base = [n for n in self.fields if n not in ordem]
        self.order_fields(base + ordem)

    def clean(self):
        dados = super().clean()
        if dados.get("curso") and not dados.get("carga_horaria"):
            dados["carga_horaria"] = dados["curso"].carga_horaria       # sem JavaScript: vem do curso no servidor
        return dados

    def clean_situacao(self):
        """Em branco (cadastro antigo ou formulário sem o campo): mantém a situação atual ou começa como Inscrito."""
        return self.cleaned_data.get("situacao") or (self.instance.situacao if self.instance.pk else Aluno.Situacao.INSCRITO)

    def save(self, commit=True):
        # Guarda os arquivos antigos para apagá-los do disco se forem trocados ou removidos.
        antigos = {}
        if self.instance.pk:
            anterior = Aluno.objects.get(pk=self.instance.pk)
            antigos = {campo: getattr(anterior, campo) for campo, _ in Aluno.DOCUMENTOS}
        for campo, _ in Aluno.DOCUMENTOS:
            if self.cleaned_data.get(f"remover_{campo}") and campo not in self.files:
                setattr(self.instance, campo, "")
        aluno = super().save(commit)
        if commit:
            for campo, antigo in antigos.items():
                if antigo and antigo.name != getattr(aluno, campo).name:
                    antigo.delete(save=False)
        return aluno


class TurmaForm(forms.ModelForm):
    class Meta:
        model = Turma
        fields = ["nome", "data_inicio", "data_termino", "datas_aproximadas", "instrutor", "vagas", "status", "observacoes"]
        widgets = {"data_inicio": _DataInput(), "data_termino": _DataInput(), "observacoes": forms.Textarea(attrs={"rows": 3})}
        error_messages = {
            "nome": {"required": "Informe o nome ou código da turma."},
            "data_inicio": {"required": "Informe a data de início.", "invalid": "Data inválida."},
            "data_termino": {"invalid": "Data inválida."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vagas"].widget.attrs["min"] = 1

    def clean_nome(self):
        return " ".join(self.cleaned_data["nome"].split())


class CertificadoForm(forms.Form):
    arquivo = forms.FileField(
        label="Arquivo do certificado", error_messages={"required": "Escolha o arquivo do certificado."},
        help_text="PDF, JPEG ou PNG, até 10 MB.",
    )

    def clean_arquivo(self):
        arquivo = self.cleaned_data["arquivo"]
        self.dados = certificados.processar(arquivo)
        return arquivo


class ComprovanteForm(forms.Form):
    arquivo = forms.FileField(
        label="Arquivo do comprovante", error_messages={"required": "Escolha o arquivo do comprovante."},
        help_text="PDF, JPEG ou PNG, até 5 MB.")

    def clean_arquivo(self):
        arquivo = self.cleaned_data["arquivo"]
        self.dados = comprovantes.processar(arquivo)
        return arquivo


class PagamentoCursoForm(forms.Form):
    """Janelinha de "Anexar comprovante" do aluno que ainda deve o curso: forma, data, valor confirmado e o arquivo (ou o motivo)."""
    arquivo = forms.FileField(
        label="Comprovante de pagamento", required=False, help_text="PDF, JPEG ou PNG, até 5 MB.")
    forma = forms.ChoiceField(
        label="Forma de pagamento", choices=FormaPagamento.choices,
        error_messages={"required": "Escolha a forma de pagamento.", "invalid_choice": "Forma de pagamento inválida."})
    data = forms.DateField(
        label="Data do pagamento", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"required": "Informe a data do pagamento.", "invalid": "Data inválida."})
    confirmo_valor = forms.BooleanField(label="Confirmo o valor", error_messages={"required": "Confirme o valor do curso."})
    motivo = forms.CharField(
        label="Motivo (só se não houver comprovante)", required=False, max_length=200,
        help_text="Obrigatório quando não houver arquivo. Ex.: pagou em dinheiro no balcão.")

    def __init__(self, *args, aluno, **kwargs):
        super().__init__(*args, **kwargs)
        self.aluno = aluno
        self.fields["data"].initial = timezone.localdate()
        self.fields["data"].widget.attrs["max"] = timezone.localdate().isoformat()
        self.dados = None

    def clean_arquivo(self):
        arquivo = self.cleaned_data.get("arquivo")
        if arquivo:
            self.dados = comprovantes.processar(arquivo)
        return arquivo

    def clean(self):
        dados = super().clean()
        if not self.dados and not self.aluno.tem_comprovante and len((dados.get("motivo") or "").strip()) < 3 \
                and "arquivo" not in self.errors:
            self.add_error("motivo", "Anexe o comprovante ou informe o motivo de não haver arquivo.")
        return dados


class PagamentoRemoverForm(forms.Form):
    """Remoção do comprovante de um aluno que já pagou: manter o recebimento ou estorná-lo (com motivo)."""
    estornar = forms.ChoiceField(
        label="O que fazer com o recebimento", required=False,
        choices=[("nao", "Manter o recebimento (só remove o arquivo)"), ("sim", "Estornar o recebimento também")])
    motivo = forms.CharField(label="Motivo do estorno", required=False, max_length=200)

    def clean(self):
        dados = super().clean()
        if dados.get("estornar") == "sim" and len((dados.get("motivo") or "").strip()) < 3:
            self.add_error("motivo", "Informe o motivo do estorno.")
        return dados


class VeiculoForm(forms.ModelForm):
    class Meta:
        model = Veiculo
        fields = ["placa", "marca", "modelo", "ano", "cor", "chassi", "proprietario", "observacoes"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 3})}
        error_messages = {
            "placa": {"required": "Informe a placa do veículo."},
            "marca": {"required": "Informe a marca."},
            "modelo": {"required": "Informe o modelo."},
            "ano": {"required": "Informe o ano.", "invalid": "Informe um ano válido (somente números)."},
            "cor": {"required": "Informe a cor."},
            "proprietario": {"required": "Selecione o proprietário (cliente)."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["proprietario"].empty_label = "Selecione o cliente"
        self.fields["placa"].widget.attrs["placeholder"] = "ABC1D23"
        for campo in ("marca", "modelo", "ano", "cor"):   # opcionais só no cadastro rápido por placa (Consultas/Vistoria)
            self.fields[campo].required = True
