"""
Filtros das listas de Alunos e de Turmas. Vêm da URL (GET): dá para compartilhar o endereço, e a paginação mantém os
filtros. A exceção é o CPF: chega por POST e fica na sessão (nunca na URL nem nos logs de acesso). Um filtro com valor inválido é ignorado (a tela não quebra). `etiquetas()` monta os "chips" dos filtros ativos.
"""
from django import forms
from django.db.models import Count, F, Q, Value
from django.db.models.functions import Lower, Replace

from servicos.models import TipoServico

from .models import Aluno, Turma


class _Data(forms.DateField):
    widget = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class FiltroBase(forms.Form):
    """Formulário só de leitura (GET): valida cada filtro e entrega as etiquetas dos que estão ativos."""
    q = forms.CharField(label="Busca", required=False, max_length=100)

    def __init__(self, dados=None, *args, **kwargs):
        super().__init__(dados, *args, **kwargs)
        self.get = dados
        self.is_valid()                       # cleaned_data guarda só o que é válido; o resto é ignorado

    def valor(self, nome):
        return self.cleaned_data.get(nome)

    def etiquetas(self):
        saida = []
        for nome, campo in self.fields.items():
            if nome in ("ordem", "q"):
                continue
            valor = self.cleaned_data.get(nome)
            if valor in (None, "", False):
                continue
            if isinstance(campo, forms.ModelChoiceField):
                texto = str(valor)
            elif isinstance(campo, forms.ChoiceField):
                texto = dict(campo.choices).get(valor, valor)
            elif valor is True:
                texto = "Sim"
            elif hasattr(valor, "strftime"):
                texto = valor.strftime("%d/%m/%Y")
            else:
                texto = str(valor)
            parametros = self.get.copy()
            parametros.pop(nome, None)
            parametros.pop("page", None)
            consulta = parametros.urlencode()
            saida.append({"rotulo": campo.label, "valor": texto, "remover": f"?{consulta}" if consulta else "?"})
        return saida

    @property
    def total_ativos(self):
        return len(self.etiquetas()) + (1 if self.valor("q") else 0)


# ---------------------------------------------------------------------------------------------------------------
class FiltroAluno(FiltroBase):
    CAMPOS_DATA = [("cadastro", "Data de cadastro do aluno"), ("turma_inicio", "Início da turma"), ("turma_termino", "Término da turma")]
    ORDENS = [("nome", "Nome (A–Z)"), ("-data_cadastro", "Cadastro (mais recente)"), ("data_cadastro", "Cadastro (mais antigo)"),
              ("turma", "Turma"), ("cidade", "Cidade")]

    turma = forms.ModelChoiceField(queryset=Turma.objects.all(), label="Turma", required=False)
    provisoria = forms.BooleanField(label="Só alunos sem turma definida", required=False)
    curso = forms.ChoiceField(label="Curso", required=False)
    situacao = forms.ChoiceField(label="Situação na turma", required=False, choices=Aluno.Situacao.choices)
    campo_data = forms.ChoiceField(label="Período por", required=False, choices=CAMPOS_DATA)
    de = _Data(label="De", required=False)
    ate = _Data(label="Até", required=False)
    status_turma = forms.ChoiceField(label="Status da turma", required=False, choices=Turma.Status.choices)
    certificado = forms.ChoiceField(label="Certificado", required=False, choices=[("com", "Com certificado"), ("sem", "Sem certificado")])
    pagamento = forms.ChoiceField(
        label="Pagamento do curso", required=False,
        choices=[("a_receber", "A Receber"), ("pago", "Pago"), ("sem_cobranca", "Sem cobrança")])
    ordem = forms.ChoiceField(label="Ordenar por", required=False, choices=ORDENS)

    def __init__(self, dados=None, *args, **kwargs):
        cursos = [(str(pk), nome) for pk, nome in
                  TipoServico.objects.filter(categoria="capacitacao").order_by("nome").values_list("pk", "nome")]
        # os campos são copiados no __init__ do formulário: as opções entram antes da validação
        self.base_fields["curso"].choices = [("sem", "Sem curso"), *cursos]
        super().__init__(dados, *args, **kwargs)

    def filtrar(self, qs):
        c = self.cleaned_data
        if c.get("q"):
            for termo in c["q"].split():
                qs = qs.filter(
                    Q(nome__icontains=termo) | Q(celular__icontains=termo) | Q(email__icontains=termo)
                    | Q(cidade__icontains=termo) | Q(bairro__icontains=termo))
        if c.get("turma"):
            qs = qs.filter(turma=c["turma"])
        if c.get("provisoria"):
            qs = qs.filter(turma__provisoria=True)
        if c.get("curso") == "sem":
            qs = qs.filter(curso__isnull=True)
        elif c.get("curso"):
            qs = qs.filter(curso_id=c["curso"])
        if c.get("situacao"):
            qs = qs.filter(situacao=c["situacao"])
        campo = {"cadastro": "data_cadastro", "turma_inicio": "turma__data_inicio", "turma_termino": "turma__data_termino"}[
            c.get("campo_data") or "cadastro"]
        if c.get("de"):
            qs = qs.filter(**{f"{campo}__gte": c["de"]})
        if c.get("ate"):
            qs = qs.filter(**{f"{campo}__lte": c["ate"]})
        if c.get("status_turma"):
            qs = qs.filter(turma__status=c["status_turma"])
        if c.get("certificado") == "com":
            qs = qs.filter(certificado__isnull=False)
        elif c.get("certificado") == "sem":
            qs = qs.filter(certificado__isnull=True)
        if c.get("pagamento"):
            from . import cobranca
            qs = cobranca.filtrar_por_pagamento(qs, c["pagamento"])
        ordem = c.get("ordem") or "nome"
        campos = {"turma": ["turma__nome", "nome"], "cidade": [Lower("cidade"), "nome"]}.get(ordem, [ordem, "nome"])
        return qs.order_by(*campos, "id")


def so_digitos(texto):
    return "".join(c for c in texto or "" if c.isdigit())


def alunos_filtrados(get, cpf=""):
    """`cpf`: só dígitos (parcial ou completo), vindo da sessão e nunca da URL."""
    filtro = FiltroAluno(get)
    qs = filtro.filtrar(Aluno.objects.select_related("turma", "certificado", "curso", "atendimento_curso"))
    digitos = so_digitos(cpf)
    if digitos:
        qs = qs.annotate(cpf_digitos=Replace(Replace("cpf", Value("."), Value("")), Value("-"), Value(""))).filter(
            cpf_digitos__contains=digitos)
    return filtro, qs


# ---------------------------------------------------------------------------------------------------------------
class FiltroTurma(FiltroBase):
    ORDENS = [("-data_inicio", "Início (mais recente)"), ("data_inicio", "Início (mais antigo)"), ("nome", "Nome (A–Z)"),
              ("-total_alunos", "Mais alunos")]

    status = forms.ChoiceField(label="Status", required=False, choices=Turma.Status.choices)
    inicio = _Data(label="Início", required=False)
    termino = _Data(label="Término", required=False)
    curso = forms.ModelChoiceField(queryset=TipoServico.objects.filter(categoria="capacitacao"), label="Curso", required=False)
    alunos_min = forms.IntegerField(label="Alunos (mínimo)", required=False, min_value=0)
    alunos_max = forms.IntegerField(label="Alunos (máximo)", required=False, min_value=0)
    pendentes = forms.BooleanField(label="Com certificados pendentes", required=False)
    ordem = forms.ChoiceField(label="Ordenar por", required=False, choices=ORDENS)

    def filtrar(self, qs):
        c = self.cleaned_data
        if c.get("q"):
            qs = qs.filter(Q(nome__icontains=c["q"]))
        if c.get("status"):
            qs = qs.filter(status=c["status"])
        if c.get("inicio"):
            qs = qs.filter(data_inicio=c["inicio"])
        if c.get("termino"):
            qs = qs.filter(data_termino=c["termino"])
        if c.get("curso"):      # turmas que têm ao menos um aluno deste curso
            qs = qs.filter(pk__in=Aluno.objects.filter(curso=c["curso"]).values("turma_id"))
        if c.get("alunos_min") is not None:
            qs = qs.filter(total_alunos__gte=c["alunos_min"])
        if c.get("alunos_max") is not None:
            qs = qs.filter(total_alunos__lte=c["alunos_max"])
        if c.get("pendentes"):
            qs = qs.filter(pendentes__gt=0)
        return qs.order_by(c.get("ordem") or "-data_inicio", "nome")


def turmas_com_contagens():
    """Contagens feitas no banco: total de alunos, com certificado e pendentes."""
    return (Turma.objects
            .annotate(total_alunos=Count("alunos", distinct=True), com_certificado=Count("alunos__certificado", distinct=True))
            .annotate(pendentes=F("total_alunos") - F("com_certificado")))


def turmas_filtradas(get):
    filtro = FiltroTurma(get)
    return filtro, filtro.filtrar(turmas_com_contagens())
