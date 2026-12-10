"""
As quatro caixas da página inicial do Administrador. TODA a regra fica aqui (views e templates só exibem), com
agregações no banco, reaproveitando o saldo (`SALDO`) do dashboard e a base de "a receber" do Financeiro.

DEFINIÇÕES (juntando Atendimentos, Vip/Preparação, Regravações, Consultas e Vistoria Cautelar, que viram Atendimento):
- A receber: atendimento NÃO cancelado com saldo maior que zero (valor cobrado - desconto - recebido).
- Devedor: cliente com saldo em aberto de serviço JÁ REALIZADO (atendimento Concluído). Serviço ainda em andamento
  entra em "A receber", mas não faz o cliente ser devedor.
- Atrasado: se o serviço tem PREVISÃO de pagamento, está atrasado quando ela já passou; sem previsão, quando o serviço
  é de um MÊS ANTERIOR ao atual. Serviço do mês corrente sem previsão vencida é "a receber" normal (muita gente paga
  só no fim do mês). O cliente é "Atrasado" se algum serviço dele está atrasado.
- Agendados: agendamentos ativos de hoje e dos próximos 7 dias.
- A realizar: serviços solicitados ou em andamento ainda não concluídos: atendimentos abertos + registros Vip em
  andamento + regravações ainda não concluídas (sem contar duas vezes o atendimento que um Vip/regravação reaberto tem).
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Min, Q, Sum
from django.utils import timezone

from agenda.models import Agendamento
from contas.acesso import modulos_do_usuario
from atendimentos.models import Atendimento
from financeiro import repasse, services as financeiro
from regravacoes.models import RegistroRegravacao
from vip_preparacao.models import RegistroVip

from .services import SALDO

ZERO = Decimal("0.00")

ORDENS = {
    "maior_valor": ("-total", "cliente__nome"),
    "mais_antigo": ("mais_antigo", "cliente__nome"),
    "nome": ("cliente__nome",),
    "mais_atrasado": ("-qtd_atrasados", "mais_antigo", "cliente__nome"),
}
ORDEM_PADRAO = "maior_valor"


def _atrasado(hoje):
    inicio_mes = hoje.replace(day=1)
    return (Q(previsao_pagamento__isnull=False, previsao_pagamento__lt=hoje)
            | Q(previsao_pagamento__isnull=True, data_atendimento__lt=inicio_mes))


def base_devedores(cliente=None, de=None, ate=None):
    """Serviços já realizados (Concluídos) com saldo em aberto, de clientes."""
    qs = (Atendimento.objects.filter(status=Atendimento.Status.CONCLUIDO, cliente__isnull=False)
          .annotate(saldo=SALDO).filter(saldo__gt=0))
    if cliente:
        qs = qs.filter(cliente=cliente)
    if de:
        qs = qs.filter(data_atendimento__gte=de)
    if ate:
        qs = qs.filter(data_atendimento__lte=ate)
    return qs


def devedores(hoje=None, *, termo="", cliente=None, de=None, ate=None, so_atrasados=False, ordem=ORDEM_PADRAO):
    """
    Uma linha por cliente devedor (queryset de dicionários): total devido, quantidade de serviços em aberto, serviço
    mais antigo, previsão de pagamento mais próxima e quantos serviços estão atrasados.
    """
    hoje = hoje or timezone.localdate()
    qs = base_devedores(cliente, de, ate)
    if termo:
        qs = qs.filter(cliente__nome__icontains=termo)
    linhas = (qs.values("cliente_id", "cliente__nome")
              .annotate(total=Sum("saldo"), quantidade=Count("pk"), mais_antigo=Min("data_atendimento"),
                        previsao=Min("previsao_pagamento"),
                        qtd_atrasados=Count("pk", filter=_atrasado(hoje))))
    if so_atrasados:
        linhas = linhas.filter(qtd_atrasados__gt=0)
    return linhas.order_by(*ORDENS.get(ordem, ORDENS[ORDEM_PADRAO]))


def preparar(linhas, hoje=None):
    """Acrescenta a cada linha o que a tela mostra: dias do serviço mais antigo e o indicador de atraso."""
    hoje = hoje or timezone.localdate()
    saida = []
    for d in linhas:
        d = dict(d)
        d["dias_mais_antigo"] = (hoje - d["mais_antigo"]).days
        d["atrasado"] = d["qtd_atrasados"] > 0
        saida.append(d)
    return saida


def total_devido(linhas):
    return sum((d["total"] for d in linhas), ZERO)


def resumo_devedores(limite=8, hoje=None):
    """Caixa principal da página inicial: os maiores devedores e o total geral devido por todos."""
    hoje = hoje or timezone.localdate()
    todas = list(devedores(hoje))
    return {
        "linhas": preparar(todas[:limite], hoje),
        "total_geral": total_devido(todas),
        "quantidade_clientes": len(todas),
        "mostrando": min(limite, len(todas)),
    }


def a_receber(hoje=None):
    """Valor total em aberto e quantidade de serviços (qualquer serviço não cancelado com saldo)."""
    r = financeiro.a_receber_base().aggregate(total=Sum("saldo"), quantidade=Count("pk"))
    return {"total": r["total"] or ZERO, "quantidade": r["quantidade"]}


def agendados(dias=7):
    """Hoje e os próximos `dias` dias (ativos), com tudo que a tela mostra."""
    base = Agendamento.objects.com_detalhes()
    hoje, proximos = list(base.hoje()), list(base.proximos_dias(dias))
    return {"hoje": hoje, "proximos": proximos, "dias": dias, "total": len(hoje) + len(proximos)}


def a_realizar():
    """Serviços solicitados ou em andamento ainda não concluídos, somando os módulos sem contar duas vezes."""
    atendimentos = (Atendimento.objects.em_aberto().filter(item_vip__isnull=True, registro_regravacao__isnull=True)
                    .count())
    vip = RegistroVip.objects.filter(status=RegistroVip.Status.EM_ANDAMENTO).count()
    regravacoes = (RegistroRegravacao.objects.filter(cancelada=False)
                   .filter(Q(data_concluida__isnull=True) | Q(tecnico__isnull=True)).count())
    return {"total": atendimentos + vip + regravacoes, "atendimentos": atendimentos, "vip": vip,
            "regravacoes": regravacoes}


def caixas_da_pagina_inicial(usuario, hoje=None):
    """Só calcula (e só entrega ao template) o que o usuário pode ver: sem permissão, nem sai do servidor."""
    hoje = hoje or timezone.localdate()
    caixas = {}
    if usuario.has_perm("financeiro.ver_financeiro"):
        caixas["devedores"] = resumo_devedores(hoje=hoje)
        caixas["a_receber"] = a_receber(hoje)
        caixas["pode_receber"] = usuario.has_perm("financeiro.add_recebimento")
        if usuario.has_perm("financeiro.registrar_repasse"):
            caixas["a_repassar"] = {"total": repasse.total_a_repassar()}
    if usuario.has_perm("regravacoes.view_registroregravacao") and "regravacoes" in modulos_do_usuario(usuario):
        caixas["regravacoes_pendentes"] = {"total": RegistroRegravacao.objects.filter(cancelada=False, pendente=True).count()}
    if usuario.has_perm("agenda.view_agendamento"):
        caixas["agendados"] = agendados()
    if usuario.has_perm("atendimentos.view_atendimento"):
        caixas["a_realizar"] = a_realizar()
    return caixas
