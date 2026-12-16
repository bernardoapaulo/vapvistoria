"""
Copia o curso e a carga horária que a TURMA tinha para cada ALUNO dela (o curso passou a ser do aluno).

- SIMULA por padrão: só conta. Com --gravar, grava.
- Só preenche o que está vazio no aluno: rodar de novo não muda nada. Nenhuma coluna ou dado da turma é apagado.
- Turma sem curso identificável (vazio, "Vistoria Veicular" ou formação e reciclagem juntas): o aluno fica "sem curso"
  e aparece na lista de Alunos (filtro "Sem curso") para ser completado.
- Sem dados pessoais na saída. Faça backup do banco antes de gravar.

Uso:  python manage.py copiar_curso_para_alunos [--gravar]
"""
from collections import Counter

from django.core.management.base import BaseCommand
from django.db import transaction

from cadastros import catalogo_cursos as catalogo
from cadastros.models import Aluno


class Command(BaseCommand):
    help = "Copia curso e carga horária da turma para os alunos (simulação por padrão)."

    def add_arguments(self, parser):
        parser.add_argument("--gravar", action="store_true", help="Grava de verdade (sem isto, só simula).")

    @transaction.atomic
    def handle(self, *args, **options):
        gravar = options["gravar"]
        alunos = list(Aluno.objects.select_related("turma", "turma__curso").order_by("pk"))
        por_curso, cursos, mudados = Counter(), {}, []
        sem_curso = 0
        for a in alunos:
            mudou = False
            if a.curso_id is None:
                nome = catalogo.nome_do_curso_da_turma(a.turma)
                if nome is None:
                    sem_curso += 1
                else:
                    por_curso[nome] += 1
                    if gravar:
                        if nome not in cursos:
                            cursos[nome] = a.turma.curso or catalogo.obter_curso(nome)
                        a.curso = cursos[nome]
                        mudou = True
            if a.carga_horaria is None and a.turma.carga_horaria:
                por_curso["carga horária copiada"] += 1
                if gravar:
                    a.carga_horaria = a.turma.carga_horaria
                    mudou = True
            if mudou:
                mudados.append(a)
        if gravar:
            for a in mudados:                     # save (e não bulk_update): cada mudança entra no histórico do aluno
                a.save(update_fields=["curso", "carga_horaria"])
            for nome in (catalogo.FORMACAO, catalogo.RECICLAGEM):
                catalogo.obter_curso(nome)
        self.stdout.write(f"Alunos no banco: {len(alunos)}")
        for nome, total in sorted(por_curso.items()):
            self.stdout.write(f"  {nome}: {total}")
        self.stdout.write(f"Ficam sem curso (completar à mão): {sem_curso}")
        self.stdout.write(self.style.SUCCESS(f"GRAVOU: {len(mudados)} aluno(s) atualizados.") if gravar
                          else "Simulação: nada foi gravado. Use --gravar para copiar.")
