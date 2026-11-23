"""
Filtros das listas de Alunos e de Turmas. Tudo vem da URL (GET): dá para compartilhar o endereço, e a paginação mantém
os filtros. Um filtro com valor inválido é ignorado (a tela não quebra). `etiquetas()` monta os "chips" dos filtros ativos.
"""
from django import forms
from django.db.models import Count, F, Q
from django.db.models.functions import Lower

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
    cidade = forms.CharField(label="Cidade", required=False, max_length=80)
    bairro = forms.CharField(label="Bairro", required=False, max_length=80)
    campo_data = forms.ChoiceField(label="Período por", required=False, choices=CAMPOS_DATA)
    de = _Data(label="De", required=False)
    ate = _Data(label="Até", required=False)
    status_turma = forms.ChoiceField(label="Status da turma", required=False, choices=Turma.Status.choices)
    certificado = forms.ChoiceField(label="Certificado", required=False, choices=[("com", "Com certificado"), ("sem", "Sem certificado")])
    ordem = forms.ChoiceField(label="Ordenar por", required=False, choices=ORDENS)

    def filtrar(self, qs):
        c = self.cleaned_data
        if c.get("q"):
            for termo in c["q"].split():
                qs = qs.filter(
                    Q(nome__icontains=termo) | Q(celular__icontains=termo) | Q(email__icontains=termo)
                    | Q(cidade__icontains=termo) | Q(bairro__icontains=termo) | Q(cpf__icontains=termo))
        if c.get("turma"):
            qs = qs.filter(turma=c["turma"])
        if c.get("provisoria"):
            qs = qs.filter(turma__provisoria=True)
        if c.get("cidade"):
            qs = qs.filter(cidade__iexact=c["cidade"])
        if c.get("bairro"):
            qs = qs.filter(bairro__iexact=c["bairro"])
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
        ordem = c.get("ordem") or "nome"
        campos = {"turma": ["turma__nome", "nome"], "cidade": [Lower("cidade"), "nome"]}.get(ordem, [ordem, "nome"])
        return qs.order_by(*campos, "id")


def alunos_filtrados(get):
    filtro = FiltroAluno(get)
    qs = Aluno.objects.select_related("turma", "certificado")
    return filtro, filtro.filtrar(qs)


# ---------------------------------------------------------------------------------------------------------------
class FiltroTurma(FiltroBase):
    ORDENS = [("-data_inicio", "Início (mais recente)"), ("data_inicio", "Início (mais antigo)"), ("nome", "Nome (A–Z)"),
              ("-total_alunos", "Mais alunos")]

    status = forms.ChoiceField(label="Status", required=False, choices=Turma.Status.choices)
    inicio_de = _Data(label="Início a partir de", required=False)
    inicio_ate = _Data(label="Início até", required=False)
    termino_de = _Data(label="Término a partir de", required=False)
    termino_ate = _Data(label="Término até", required=False)
    curso = forms.ModelChoiceField(queryset=TipoServico.objects.filter(categoria="capacitacao"), label="Curso", required=False)
    instrutor = forms.CharField(label="Instrutor", required=False, max_length=120)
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
        if c.get("inicio_de"):
            qs = qs.filter(data_inicio__gte=c["inicio_de"])
        if c.get("inicio_ate"):
            qs = qs.filter(data_inicio__lte=c["inicio_ate"])
        if c.get("termino_de"):
            qs = qs.filter(data_termino__gte=c["termino_de"])
        if c.get("termino_ate"):
            qs = qs.filter(data_termino__lte=c["termino_ate"])
        if c.get("curso"):
            qs = qs.filter(curso=c["curso"])
        if c.get("instrutor"):
            qs = qs.filter(instrutor__iexact=c["instrutor"])
        if c.get("alunos_min") is not None:
            qs = qs.filter(total_alunos__gte=c["alunos_min"])
        if c.get("alunos_max") is not None:
            qs = qs.filter(total_alunos__lte=c["alunos_max"])
        if c.get("pendentes"):
            qs = qs.filter(pendentes__gt=0)
        return qs.order_by(c.get("ordem") or "-data_inicio", "nome")


def turmas_com_contagens():
    """Contagens feitas no banco: total de alunos, com certificado e pendentes."""
    return (Turma.objects.select_related("curso")
            .annotate(total_alunos=Count("alunos", distinct=True), com_certificado=Count("alunos__certificado", distinct=True))
            .annotate(pendentes=F("total_alunos") - F("com_certificado")))


def turmas_filtradas(get):
    filtro = FiltroTurma(get)
    return filtro, filtro.filtrar(turmas_com_contagens())
