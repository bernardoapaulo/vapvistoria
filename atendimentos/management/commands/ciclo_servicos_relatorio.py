"""
Relatório (e ajuste opcional) dos serviços ANTIGOS no novo ciclo "Situação do serviço" x "Pagamento".

O pagamento sempre foi calculado pelos recebimentos, então NADA do histórico precisa mudar: serviço concluído com
recebimento aparece "Concluído + Pago"; concluído sem recebimento, "Concluído + A Receber" (e entra em Devedores).
- SIMULA por padrão (--dry-run implícito): só conta, por módulo, o que cada situação mostrará. Sem dados pessoais.
- --gravar só PREENCHE a "data da conclusão" vazia dos concluídos antigos com a data do atendimento (campo novo; nenhum
  valor, recebimento, status ou data existente é alterado). Não é necessário: sem ela, as telas já usam a data do atendimento.

Uso:  python manage.py ciclo_servicos_relatorio [--gravar]
"""
from django.core.management.base import BaseCommand
from django.db.models import F, Q

from atendimentos.models import Atendimento
from dashboard.services import SALDO


class Command(BaseCommand):
    help = "Relatório do que os serviços antigos mostrarão no novo ciclo (simulação por padrão)."

    def add_arguments(self, parser):
        parser.add_argument("--gravar", action="store_true", help="Preenche a data de conclusão vazia (sem isto, só relata).")

    def handle(self, *args, **options):
        concluidos = Atendimento.objects.filter(status=Atendimento.Status.CONCLUIDO).annotate(saldo=SALDO)
        modulos = [
            ("Vip/Preparação", Q(item_vip__isnull=False)),
            ("Regravações", Q(registro_regravacao__isnull=False)),
            ("Consultas", Q(tipo_servico__categoria="consulta")),
            ("Vistoria Cautelar", Q(tipo_servico__categoria="vistoria_cautelar")),
        ]
        usados = Q()
        self.stdout.write("Serviços concluídos e como aparecerão (Concluído + pagamento):")
        for nome, filtro in modulos + [("Atendimentos (demais)", ~Q(pk__in=[]))]:
            base = concluidos.filter(filtro) if nome != "Atendimentos (demais)" else concluidos.exclude(usados)
            pagos, a_receber = base.filter(saldo__lte=0).count(), base.filter(saldo__gt=0).count()
            self.stdout.write(f"  {nome}: {pagos} Concluído + Pago · {a_receber} Concluído + A Receber (aparece em Devedores)")
            usados |= filtro
        sem_data = concluidos.filter(data_conclusao__isnull=True).count()
        self.stdout.write(f"Concluídos sem data de conclusão gravada: {sem_data} (as telas usam a data do atendimento).")
        if options["gravar"]:
            n = Atendimento.objects.filter(status=Atendimento.Status.CONCLUIDO, data_conclusao__isnull=True).update(
                data_conclusao=F("data_atendimento"))
            self.stdout.write(self.style.SUCCESS(f"GRAVOU: data de conclusão preenchida em {n} atendimento(s)."))
        else:
            self.stdout.write("Simulação: nada foi gravado. Use --gravar para preencher as datas.")
