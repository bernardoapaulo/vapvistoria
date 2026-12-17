"""
Cursos (Tipos de serviço da categoria Capacitação) que o sistema sabe criar a partir do histórico das turmas antigas,
e a cópia do curso e da carga horária da turma para cada aluno (nada é apagado; só preenche o que está vazio).
"""
from decimal import Decimal
import unicodedata
from pathlib import Path

from servicos.models import TipoServico

FORMACAO = "Formação em Vistoria Veicular"
RECICLAGEM = "Reciclagem em Vistoria Veicular"
CAUTELAR = "Formação em Vistoria Cautelar"
NOMES_OFICIAIS = (FORMACAO, RECICLAGEM, CAUTELAR)
# Só o que NÃO se inventa: valor, carga e conteúdo do curso de Cautelar ficam em branco para o Administrador preencher.
PADROES = {
    FORMACAO: {"sigla_curso": "CFVV", "carga_horaria": 20},
    RECICLAGEM: {"sigla_curso": "CRVV", "carga_horaria": 10},
    CAUTELAR: {"sigla_curso": "CFVC"},
}


def chave_do_nome(nome):
    """Para reconhecer o mesmo nome escrito de outro jeito (maiúsculas, acentos, espaços)."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFD", nome or "") if unicodedata.category(c) != "Mn")
    return " ".join(sem_acento.casefold().split())


def conteudo_padrao(nome):
    if nome != RECICLAGEM:
        return ""
    return (Path(__file__).with_name("conteudo_reciclagem.txt")).read_text(encoding="utf-8").strip()


def obter_curso(nome):
    """O curso com este nome (cria se não existir). Só completa o que estiver vazio: nunca sobrescreve o que o
    Administrador já preencheu."""
    capacitacao = TipoServico.objects.filter(categoria=TipoServico.Categoria.CAPACITACAO).order_by("pk")
    curso = next((c for c in capacitacao if chave_do_nome(c.nome) == chave_do_nome(nome)), None)
    if curso is not None and curso.nome != nome and nome in NOMES_OFICIAIS:
        curso.nome = nome                       # mesmo registro, só o nome padronizado
        curso.save(update_fields=["nome"])
    if curso is None:
        curso = TipoServico.objects.create(nome=nome, categoria=TipoServico.Categoria.CAPACITACAO, valor_padrao=Decimal("0.00"))
    vazios = {c: v for c, v in PADROES.get(nome, {}).items() if not getattr(curso, c)}
    if not curso.conteudo_programatico and conteudo_padrao(nome):
        vazios["conteudo_programatico"] = conteudo_padrao(nome)
    if vazios:
        for campo, valor in vazios.items():
            setattr(curso, campo, valor)
        curso.save(update_fields=list(vazios))
    return curso


def nome_do_curso_da_turma(turma):
    """Nome do curso que a turma indicava, ou None quando não dá para saber (ex.: formação e reciclagem juntas)."""
    if turma.curso_id:
        return turma.curso.nome
    texto = turma.curso_outro.strip().casefold()
    for nome in (FORMACAO, RECICLAGEM):
        if texto == nome.casefold():
            return nome
    if not texto:
        return {"formacao": FORMACAO, "reciclagem": RECICLAGEM}.get(turma.tipo_curso)
    return None


def curso_da_modalidade(texto):
    """Mapeia o nome antigo (pasta "FORMAÇÃO", "Reciclagem", "Reciclagem em Vistoria Veicular"...) para um dos cursos oficiais."""
    chave = chave_do_nome(texto)
    for nome in NOMES_OFICIAIS:
        if chave == chave_do_nome(nome):
            return nome
    if "cautelar" in chave:
        return CAUTELAR
    if chave.startswith("recicl"):
        return RECICLAGEM
    if chave.startswith("forma"):
        return FORMACAO
    return None
