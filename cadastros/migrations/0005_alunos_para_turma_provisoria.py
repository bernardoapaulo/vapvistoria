"""
Etapa 2 de 3 (só dados): informa quantos alunos tinham "cliente vinculado" (o campo sai na etapa 3) e coloca os alunos
que já existem na turma provisória "Sem turma (migração)". Nada é apagado nem perdido aqui.
"""
from datetime import date

from django.db import migrations

NOME_PROVISORIA = "Sem turma (migração)"


def alunos_para_turma_provisoria(apps, schema_editor):
    Aluno = apps.get_model("cadastros", "Aluno")
    Turma = apps.get_model("cadastros", "Turma")
    vinculos = Aluno.objects.filter(cliente__isnull=False).count()
    sem_turma = Aluno.objects.filter(turma__isnull=True)
    total = sem_turma.count()
    if vinculos:
        print(f"\n  [cadastros] {vinculos} aluno(s) tinham 'cliente vinculado'. O vínculo será removido na próxima etapa.")
    if total:
        turma, _ = Turma.objects.get_or_create(
            nome=NOME_PROVISORIA,
            defaults={
                "data_inicio": date.today(), "provisoria": True, "status": "planejada",
                "observacoes": "Turma provisória criada na migração. Mova cada aluno para a turma correta e depois exclua esta turma.",
            },
        )
        sem_turma.update(turma=turma)
        print(f"  [cadastros] {total} aluno(s) colocados na turma provisória '{NOME_PROVISORIA}'.")


class Migration(migrations.Migration):

    dependencies = [("cadastros", "0004_turmas_certificados_e_enderecos")]

    operations = [migrations.RunPython(alunos_para_turma_provisoria, migrations.RunPython.noop)]
