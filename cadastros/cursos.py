"""
Regras dos documentos da turma (Cursos): máscaras de CPF e identidade, datas do curso, textos do ofício.

Tudo aqui é função pura (sem banco e sem PDF), para ser testada com facilidade. A máscara é aplicada ANTES de gerar o PDF:
o dado completo nunca entra no arquivo do ofício de aprovados (LGPD).
"""
import re
from datetime import date, datetime, timedelta

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro",
         "Novembro", "Dezembro"]

SIGLAS = {"formacao": "CFVV", "reciclagem": "CRVV", "ambos": "CFVV e CRVV"}
TITULOS = {
    "formacao": "CURSO DE FORMAÇÃO DE VISTORIADOR VEICULAR",
    "reciclagem": "CURSO DE RECICLAGEM DE VISTORIADOR VEICULAR",
    "ambos": "CURSO DE FORMAÇÃO E RECICLAGEM DE VISTORIADOR VEICULAR",
}
CURSOS_NO_TEXTO = {
    "formacao": "Curso de Formação de Vistoriador Veicular",
    "reciclagem": "Curso de Reciclagem de Vistoriador Veicular",
    "ambos": "Curso de Formação de Vistoriador Veicular e Curso de Reciclagem de Vistoriador Veicular",
}

TEXTO_PADRAO_OFICIO = (
    "Conforme {resolucao}, segue abaixo relação dos candidatos aprovados no {curso} que foi ministrado nos dias {dias} "
    "nesta empresa no período de {horario_aulas}, as respectivas provas no período de {horario_provas}.")
A_DEFINIR = "(a definir)"


# ---------- Máscaras (LGPD) ----------
def somente_digitos(valor):
    return re.sub(r"\D", "", valor or "")


def mascarar_cpf(cpf):
    """XXX.ddd.ddd-XX: oculta os 3 primeiros e os 2 últimos dígitos. CPF malformado sai todo oculto; vazio sai vazio."""
    d = somente_digitos(cpf)
    if not d:
        return ""
    if len(d) != 11:
        return "XXX.XXX.XXX-XX"
    return f"XXX.{d[3:6]}.{d[6:9]}-XX"


def mascarar_identidade(identidade, orgao=""):
    """Troca os 3 últimos dígitos do número por XXX e mantém letras, pontuação e órgão/UF.

    "MG-22.265-609" vira "MG-22.265-XXX"; "3624395 SPTC ES" vira "3624XXX SPTC ES". Com menos de 3 dígitos, todos são ocultados.
    """
    texto = (identidade or "").strip()
    saida, restantes = [], 3
    for caractere in reversed(texto):
        if caractere.isdigit() and restantes:
            saida.append("X")
            restantes -= 1
        else:
            saida.append(caractere)
    resultado = "".join(reversed(saida))
    orgao = (orgao or "").strip()
    if orgao and orgao.upper() not in resultado.upper():
        resultado = f"{resultado} {orgao}".strip()
    return resultado


def identidade_completa(identidade, orgao=""):
    """Para a lista de candidatos (sem máscara)."""
    texto = (identidade or "").strip()
    orgao = (orgao or "").strip()
    if orgao and orgao.upper() not in texto.upper():
        texto = f"{texto} {orgao}".strip()
    return texto


# ---------- Datas ----------
def ler_datas(texto):
    """Lê "26/11/2026, 27/11/2026" (também aceita 2026-11-26). Ignora o que não for data. Sem repetidas, em ordem."""
    datas = set()
    for pedaco in re.split(r"[,;]", texto or ""):
        pedaco = pedaco.strip()
        for formato in ("%d/%m/%Y", "%Y-%m-%d"):
            try:
                datas.add(datetime.strptime(pedaco, formato).date())
                break
            except ValueError:
                continue
    return sorted(datas)


def validar_datas(texto):
    """Devolve a lista de trechos inválidos (para o formulário avisar)."""
    ruins = []
    for pedaco in re.split(r"[,;]", texto or ""):
        pedaco = pedaco.strip()
        if pedaco and not ler_datas(pedaco):
            ruins.append(pedaco)
    return ruins


def datas_da_turma(turma):
    """Dias de aula: os informados em "datas do curso" ou, sem isso, do início ao término (ou só o início)."""
    informadas = ler_datas(turma.datas_curso)
    if informadas:
        return informadas
    inicio, fim = turma.data_inicio, turma.data_termino or turma.data_inicio
    if not inicio:
        return []
    if fim < inicio:
        fim = inicio
    return [inicio + timedelta(days=i) for i in range((fim - inicio).days + 1)][:60]


def _lista_com_e(itens):
    itens = [str(i) for i in itens]
    if len(itens) <= 1:
        return "".join(itens)
    return ", ".join(itens[:-1]) + " e " + itens[-1]


def dias_por_extenso(datas):
    """[26/11, 27/11/2026] -> "26 e 27 de Novembro". Meses diferentes: "30 de Novembro e 1 de Dezembro"."""
    if not datas:
        return A_DEFINIR
    grupos = []
    for d in datas:
        if grupos and grupos[-1][0] == (d.year, d.month):
            grupos[-1][1].append(d.day)
        else:
            grupos.append(((d.year, d.month), [d.day]))
    anos = {d.year for d in datas}
    partes = []
    for (ano, mes), dias in grupos:
        trecho = f"{_lista_com_e(dias)} de {MESES[mes - 1]}"
        if len(anos) > 1:
            trecho += f" de {ano}"
        partes.append(trecho)
    return _lista_com_e(partes)


def periodo_curto(datas):
    """Para a coluna Período da tabela: "26 e 27/11/2026"; meses diferentes: "30/11/2026 e 01/12/2026"."""
    if not datas:
        return ""
    if len({(d.year, d.month) for d in datas}) == 1:
        d = datas[0]
        return f"{_lista_com_e([x.day for x in datas])}/{d:%m/%Y}"
    return _lista_com_e([f"{d:%d/%m/%Y}" for d in datas])


def data_por_extenso(d):
    """27 de Novembro de 2026 (como no ofício de exemplo)."""
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


# ---------- Curso ----------
def titulo_do_curso(turma):
    if turma.tipo_curso in TITULOS:
        return TITULOS[turma.tipo_curso]
    return (turma.curso_nome or turma.nome).upper()


def curso_no_texto(turma):
    if turma.tipo_curso in CURSOS_NO_TEXTO:
        return CURSOS_NO_TEXTO[turma.tipo_curso]
    return turma.curso_nome or turma.nome


def sigla_do_curso(turma):
    return SIGLAS.get(turma.tipo_curso, "")


def nome_curto_do_curso(turma):
    """Para o cabeçalho da lista de presença (ex.: "Curso de Formação e Reciclagem")."""
    if turma.tipo_curso == "ambos":
        return "CURSO DE FORMAÇÃO E RECICLAGEM"
    if turma.tipo_curso == "formacao":
        return "CURSO DE FORMAÇÃO"
    if turma.tipo_curso == "reciclagem":
        return "CURSO DE RECICLAGEM"
    return (turma.curso_nome or turma.nome).upper()


class _Seguro(dict):
    def __missing__(self, chave):
        return "{" + chave + "}"


def texto_do_oficio(modelo, resolucao, turma, datas):
    """Preenche o texto-modelo (do Administrador ou o padrão). Chaves desconhecidas ficam como estão, sem erro."""
    base = (modelo or "").strip() or TEXTO_PADRAO_OFICIO
    valores = _Seguro(
        resolucao=(resolucao or "resolução").strip(), curso=curso_no_texto(turma), dias=dias_por_extenso(datas),
        horario_aulas=turma.horario_aulas.strip() or A_DEFINIR, horario_provas=turma.horario_provas.strip() or A_DEFINIR)
    try:
        return base.format_map(valores)
    except (ValueError, IndexError):         # chave mal escrita (ex.: "{") no texto do Administrador
        return TEXTO_PADRAO_OFICIO.format_map(valores)


def alunos_ativos(turma):
    """Alunos que aparecem nas listas: todos menos os Cancelados, em ordem alfabética (sem diferenciar acento/caixa)."""
    from .models import Aluno
    alunos = list(turma.alunos.exclude(situacao=Aluno.Situacao.CANCELADO))
    alunos.sort(key=lambda a: _chave_nome(a.nome))
    return alunos


def alunos_aprovados(turma):
    from .models import Aluno
    alunos = list(turma.alunos.filter(situacao=Aluno.Situacao.APROVADO))
    alunos.sort(key=lambda a: _chave_nome(a.nome))
    return alunos


def _chave_nome(nome):
    import unicodedata
    base = unicodedata.normalize("NFKD", (nome or "").strip().lower())
    return "".join(c for c in base if not unicodedata.combining(c))
