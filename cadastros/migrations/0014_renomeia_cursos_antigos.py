"""
Renomeia os cursos cadastrados pela tela com os nomes antigos para os três nomes oficiais (a 0013 só reconhecia o nome já
oficial). Renomeia o MESMO registro: alunos, turmas, valores, comprovantes, lançamentos e histórico continuam ligados.

Cautelar: a 0013 pode ter criado um registro novo ao lado do antigo. Ele só é apagado quando NADA aponta para ele (o que
tiver sido preenchido nele passa para o antigo, sem sobrescrever). Fora esse caso, nada é apagado, mesclado ou inativado.
Pode rodar de novo sem efeito. No fim, escreve no log da publicação os cursos cadastrados (nenhum dado de pessoa).
"""
import unicodedata

from django.db import migrations

CAUTELAR = "Formação em Vistoria Cautelar"
# nome oficial -> (sigla, como o nome antigo foi cadastrado)
CURSOS = {
    "Formação em Vistoria Veicular": ("CFVV", "Curso de Vistoria - Formação/ECV"),
    "Reciclagem em Vistoria Veicular": ("CRVV", "Curso de Vistoria - Reciclagem/ECV"),
    CAUTELAR: ("CFVC", "Curso de vistoria- Cautelar"),
}


def _chave(nome):
    """Só letras e números, sem acento nem caixa: espaços, traços e barras diferentes não importam."""
    sem_acento = unicodedata.normalize("NFD", nome or "")
    return "".join(c for c in sem_acento.casefold() if c.isalnum())


def _em_uso(curso):
    return any(rel.related_model._default_manager.filter(**{rel.field.name: curso.pk}).exists()
               for rel in curso._meta.related_objects)


def _log(texto):
    print(f"\n    [cursos] {texto}", end="")


def renomear(apps, schema_editor):
    Tipo = apps.get_model("servicos", "TipoServico")
    for nome, (sigla, antigo) in CURSOS.items():
        cursos = list(Tipo.objects.filter(categoria="capacitacao").order_by("pk"))
        antigos = [c for c in cursos if _chave(c.nome) == _chave(antigo)]
        oficiais = [c for c in cursos if _chave(c.nome) == _chave(nome)]
        if len(antigos) > 1:
            _log(f"ATENÇÃO: há {len(antigos)} cursos com o nome antigo de '{nome}'. Nada foi alterado neles.")
            continue
        if antigos and oficiais:
            velho = antigos[0]
            if nome != CAUTELAR or any(_em_uso(c) for c in oficiais):
                _log(f"ATENÇÃO: existem o curso antigo e o novo de '{nome}', ambos mantidos. Precisa decidir.")
                continue
            for vazio in oficiais:
                for campo in ("valor_padrao", "carga_horaria", "sigla_curso", "conteudo_programatico"):
                    if not getattr(velho, campo) and getattr(vazio, campo):
                        setattr(velho, campo, getattr(vazio, campo))
                _log(f"apagado o curso repetido e sem uso id {vazio.pk} ('{vazio.nome}').")
                vazio.delete()
            oficiais = []
        alvos = antigos or oficiais
        if len(alvos) != 1:
            continue
        curso = alvos[0]
        if curso.nome != nome:
            _log(f"id {curso.pk}: '{curso.nome}' renomeado para '{nome}'.")
        curso.nome = nome
        curso.sigla_curso = curso.sigla_curso or sigla
        curso.save()

    Aluno = apps.get_model("cadastros", "Aluno")
    for c in Tipo.objects.filter(categoria="capacitacao").order_by("pk"):
        faltam = [rotulo for rotulo, valor in (("valor", c.valor_padrao), ("carga horária", c.carga_horaria),
                                                ("conteúdo programático", c.conteudo_programatico)) if not valor]
        _log(f"id {c.pk} | {c.nome} | {'ativo' if c.ativo else 'inativo'} | "
             f"{Aluno._default_manager.filter(curso=c.pk).count()} aluno(s) | falta: {', '.join(faltam) or 'nada'}")


class Migration(migrations.Migration):
    dependencies = [
        ("cadastros", "0013_nomes_oficiais_dos_cursos"),
        ("servicos", "0004_tiposervico_carga_horaria_and_more"),
        # quem aponta para Tipo de serviço: precisa estar carregado para saber se um curso está em uso
        ("atendimentos", "0009_pendente_a_receber"),
        ("financeiro", "0003_repasse_pequenos_reparos"),
        ("vip_preparacao", "0004_historico_mais_recente_primeiro"),
    ]
    operations = [migrations.RunPython(renomear, migrations.RunPython.noop)]
