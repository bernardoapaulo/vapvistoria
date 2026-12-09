"""
Corrige o que `verificar_servicos_financeiro` achou e é seguro refazer (lança no Financeiro as regravações concluídas e
recalcula o valor pago). SIMULA por padrão: só grava com --gravar. Faça backup do banco antes de gravar.

Uso:  python manage.py corrigir_servicos_financeiro [--gravar]
"""
from django.core.management.base import BaseCommand

from financeiro import verificacao


class Command(BaseCommand):
    help = "Corrige serviços finalizados sem lançamento no Financeiro (simulação por padrão)."

    def add_arguments(self, parser):
        parser.add_argument("--gravar", action="store_true", help="Grava de verdade (sem isto, só simula).")

    def handle(self, *args, **options):
        gravar = options["gravar"]
        resultado = verificacao.corrigir(gravar=gravar)
        self.stdout.write(("GRAVOU" if gravar else "SIMULAÇÃO (nada foi gravado)") + f": {resultado['corrigidos']} a corrigir.")
        for tipo, modulo, pk, motivo in resultado["pendentes"]:
            self.stdout.write(self.style.WARNING(f"  precisa de decisão: {modulo} #{pk} ({tipo}): {motivo}"))
