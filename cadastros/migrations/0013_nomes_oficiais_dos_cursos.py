"""
Padroniza os nomes dos cursos: Formação em Vistoria Veicular, Reciclagem em Vistoria Veicular e Formação em Vistoria Cautelar.

Só mexe no NOME (e na sigla, se estiver vazia) de cursos da categoria Capacitação que já são esses mesmos nomes escritos de
outro jeito (maiúsculas, acentos, espaços). Renomeia o mesmo registro: alunos, valores, comprovantes, lançamentos e histórico
continuam ligados. Cria apenas o curso de Cautelar, se não existir, sem valor (0,00), sem carga e sem conteúdo. Nunca mescla,
nunca apaga e pode rodar de novo sem efeito.
"""
import unicodedata

from django.db import migrations

FORMACAO, RECICLAGEM, CAUTELAR = "Formação em Vistoria Veicular", "Reciclagem em Vistoria Veicular", "Formação em Vistoria Cautelar"
SIGLAS = {FORMACAO: "CFVV", RECICLAGEM: "CRVV", CAUTELAR: "CFVC"}


def _chave(nome):
    sem_acento = "".join(c for c in unicodedata.normalize("NFD", nome or "") if unicodedata.category(c) != "Mn")
    return " ".join(sem_acento.casefold().split())


def padronizar(apps, schema_editor):
    Tipo = apps.get_model("servicos", "TipoServico")
    cursos = list(Tipo.objects.filter(categoria="capacitacao").order_by("pk"))
    for nome, sigla in SIGLAS.items():
        achado = next((c for c in cursos if _chave(c.nome) == _chave(nome)), None)
        if achado is None:
            if nome == CAUTELAR:
                Tipo.objects.create(nome=nome, categoria="capacitacao", valor_padrao=0, sigla_curso=sigla)
            continue
        campos = []
        if achado.nome != nome:
            achado.nome = nome
            campos.append("nome")
        if not achado.sigla_curso:
            achado.sigla_curso = sigla
            campos.append("sigla_curso")
        if campos:
            achado.save(update_fields=campos)


class Migration(migrations.Migration):
    dependencies = [
        ("cadastros", "0012_permissao_historico_aluno"),
        ("servicos", "0004_tiposervico_carga_horaria_and_more"),
    ]
    operations = [migrations.RunPython(padronizar, migrations.RunPython.noop)]
