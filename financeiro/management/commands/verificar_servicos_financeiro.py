"""
Lista os serviços finalizados que NÃO aparecem no Financeiro (só tipo, módulo e número do registro: sem dados pessoais
nem valores). Não altera nada.

Uso:  python manage.py verificar_servicos_financeiro
"""
from collections import Counter

from django.core.management.base import BaseCommand

from financeiro import verificacao


class Command(BaseCommand):
    help = "Lista os serviços finalizados sem lançamento no Financeiro (somente leitura)."

    def handle(self, *args, **options):
        achados = verificacao.problemas()
        if not achados:
            self.stdout.write(self.style.SUCCESS("Tudo certo: todo serviço finalizado está no Financeiro."))
            return
        for tipo, quantidade in sorted(Counter(a[0] for a in achados).items()):
            self.stdout.write(f"{tipo}: {quantidade}")
        for tipo, modulo, pk, descricao in achados[:200]:
            self.stdout.write(f"  - {modulo} #{pk}: {descricao}")
        if len(achados) > 200:
            self.stdout.write(f"  ... e mais {len(achados) - 200}.")
        self.stdout.write(self.style.WARNING(
            f"{len(achados)} problema(s). Para corrigir o que é seguro: manage.py corrigir_servicos_financeiro "
            "(simula) e depois com --gravar."))
