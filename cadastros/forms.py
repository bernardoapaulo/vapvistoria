from django import forms
from django.db.models import Q
from django.urls import reverse
from django.utils.html import format_html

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
            ["nome", "cpf", "identidade", "identidade_orgao", "empresa", "curso", "carga_horaria", "situacao", "email", "data_nascimento", "sexo", "celular", "endereco", "numero",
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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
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
