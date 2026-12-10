"""
Aplica a divisão VAP x repasse aos recebimentos ANTIGOS de pequenos reparos (lançados quando 100% do valor era receita).

- SIMULA por padrão (--dry-run implícito): lista quantos recebimentos seriam afetados, por mês, e quanto da receita
  passaria a ser repasse. Só grava com --gravar.
- NÃO altera nenhum recebimento: só cria o registro de divisão (percentual da configuração atual) de cada um.
- NUNCA grava em mês FECHADO: esses meses aparecem na lista com a diferença, para você decidir (reabra o mês e rode de
  novo, se quiser corrigi-lo). Sem dados pessoais na saída: só números de recebimento e valores.
- Idempotente: rodar de novo não duplica nada. Faça backup do banco antes de gravar.

Uso:  python manage.py corrigir_repasse_pequenos_reparos [--gravar]
"""
from collections import defaultdict

from django.core.management.base import BaseCommand
from django.db import transaction

from financeiro import regras, repasse
from financeiro.dinheiro import ZERO, reais


class Command(BaseCommand):
    help = "Cria a divisão VAP x repasse dos recebimentos antigos de pequenos reparos (simulação por padrão)."

    def add_arguments(self, parser):
        parser.add_argument("--gravar", action="store_true", help="Grava de verdade (sem isto, só simula).")

    def handle(self, *args, **options):
        gravar = options["gravar"]
        percentual = repasse.percentual_vap()
        abertos, fechados = defaultdict(list), defaultdict(list)
        for r in repasse.recebimentos_sem_divisao():
            (fechados if regras.mes_fechado(r.data) else abertos)[f"{r.data:%Y-%m}"].append(r)

        self.stdout.write(f"Percentual da VAP usado: {percentual}%.")
        total_abertos = self._listar("Meses ABERTOS (serão corrigidos)" if gravar else "Meses ABERTOS (seriam corrigidos)", abertos)
        self._listar("Meses FECHADOS (NÃO serão alterados: decida o que fazer)", fechados, estilo=self.style.WARNING)

        if gravar and total_abertos:
            with transaction.atomic():
                for lista in abertos.values():
                    for r in lista:
                        repasse.criar_parcela(r)
            self.stdout.write(self.style.SUCCESS(f"GRAVOU: {total_abertos} recebimento(s) com a divisão criada."))
        elif gravar:
            self.stdout.write("Nada a gravar nos meses abertos.")
        else:
            self.stdout.write(self.style.WARNING("SIMULAÇÃO: nada foi gravado. Use --gravar para aplicar (depois do backup)."))

    def _listar(self, titulo, grupos, estilo=None):
        self.stdout.write(f"\n{titulo}:")
        total = 0
        if not grupos:
            self.stdout.write("  nenhum recebimento.")
            return 0
        for mes in sorted(grupos):
            lista = grupos[mes]
            recebido = sum((r.valor for r in lista), ZERO)
            vap = sum((repasse.dividir(r.valor)[0] for r in lista), ZERO)
            linha = (f"  {mes}: {len(lista)} recebimento(s) ({', '.join('#' + str(r.pk) for r in lista[:15])}{'...' if len(lista) > 15 else ''}); "
                     f"recebido {reais(recebido)}, receita da VAP passaria a {reais(vap)}, repasse {reais(recebido - vap)}.")
            self.stdout.write(estilo(linha) if estilo else linha)
            total += len(lista)
        return total
