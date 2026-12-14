"""
Cursos (Tipos de serviço da categoria Capacitação) que o sistema sabe criar a partir do histórico das turmas antigas,
e a cópia do curso e da carga horária da turma para cada aluno (nada é apagado; só preenche o que está vazio).
"""
from decimal import Decimal
from pathlib import Path

from servicos.models import TipoServico

FORMACAO = "Formação em Vistoria Veicular"
RECICLAGEM = "Reciclagem em Vistoria Veicular"
PADROES = {
    FORMACAO: {"sigla_curso": "CFVV", "carga_horaria": 20},
    RECICLAGEM: {"sigla_curso": "CRVV", "carga_horaria": 10},
}


def conteudo_padrao(nome):
    if nome != RECICLAGEM:
        return ""
    return (Path(__file__).with_name("conteudo_reciclagem.txt")).read_text(encoding="utf-8").strip()


def obter_curso(nome):
    """O curso com este nome (cria se não existir). Só completa o que estiver vazio: nunca sobrescreve o que o
    Administrador já preencheu."""
    curso = TipoServico.objects.filter(nome__iexact=nome, categoria=TipoServico.Categoria.CAPACITACAO).first()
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
