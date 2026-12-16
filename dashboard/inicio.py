"""
As quatro caixas da página inicial do Administrador. TODA a regra fica aqui (views e templates só exibem), com
agregações no banco, reaproveitando o saldo (`SALDO`) do dashboard e a base de "a receber" do Financeiro.

DEFINIÇÕES (juntando Atendimentos, Vip/Preparação, Regravações, Consultas e Vistoria Cautelar, que viram Atendimento):
- A receber (= conta a receber do Financeiro): serviço CONCLUÍDO com saldo maior que zero (valor cobrado - desconto -
  recebido). Concluir não recebe; pagar é à parte (atendimentos/ciclo.py).
- Devedor: cliente com serviço concluído e não pago. É a MESMA base de "A receber" (financeiro.services.a_receber_base)
  vista por cliente, então os totais fecham e nada é contado duas vezes (a diferença é só o serviço sem cliente, como o
  de capacitação, que está em "A receber" mas não tem a quem cobrar).
- A realizar: serviço ainda não concluído. Se já foi pago adiantado, esse valor aparece à parte ("já pago").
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
from cadastros.models import Aluno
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
    return financeiro.a_receber_base(cliente.pk if cliente else None, de, ate).filter(cliente__isnull=False)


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


def servicos_em_aberto(cliente_ids, hoje=None):
    """Os serviços concluídos e não pagos de cada cliente: {cliente_id: [atendimento com saldo, atrasado]}."""
    hoje = hoje or timezone.localdate()
    inicio_mes = hoje.replace(day=1)
    por_cliente = {}
    qs = (base_devedores().filter(cliente_id__in=list(cliente_ids))
          .select_related("tipo_servico", "veiculo").order_by("data_conclusao", "data_atendimento", "id"))
    for a in qs:
        a.parte_vap = repasse.dividir(a.saldo)[0] if repasse.tem_repasse(a) else None     # pequenos reparos: só isto é da VAP
        a.atrasado = (a.previsao_pagamento < hoje) if a.previsao_pagamento else a.data_atendimento < inicio_mes
        por_cliente.setdefault(a.cliente_id, []).append(a)
    return por_cliente


def preparar(linhas, hoje=None):
    """Acrescenta a cada linha o que a tela mostra: dias do serviço mais antigo, atraso e os serviços em aberto."""
    hoje = hoje or timezone.localdate()
    linhas = [dict(d) for d in linhas]
    servicos = servicos_em_aberto([d["cliente_id"] for d in linhas], hoje)
    for d in linhas:
        d["dias_mais_antigo"] = (hoje - d["mais_antigo"]).days
        d["atrasado"] = d["qtd_atrasados"] > 0
        d["servicos"] = servicos.get(d["cliente_id"], [])
    return linhas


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


def resumo_devedores_cursos(limite=8, hoje=None):
    """Alunos que devem o curso (ver cadastros/cobranca.py): os mais antigos primeiro e o total geral."""
    from cadastros import cobranca
    todas = cobranca.linhas_de_devedores(hoje)
    return {"linhas": todas[:limite], "total_geral": cobranca.total_devido(todas), "quantidade": len(todas),
            "mostrando": min(limite, len(todas))}


def a_receber(hoje=None):
    """
    Total dos serviços CONCLUÍDOS e não pagos (a mesma base dos devedores) e quanto disso está atrasado. Em andamento
    não entra aqui: é "a realizar".
    """
    hoje = hoje or timezone.localdate()
    r = financeiro.a_receber_base().aggregate(
        total=Sum("saldo"), quantidade=Count("pk"), atrasado=Sum("saldo", filter=_atrasado(hoje)))
    return {"total": r["total"] or ZERO, "quantidade": r["quantidade"], "atrasado": r["atrasado"] or ZERO}


def agendados(dias=7):
    """Hoje e os próximos `dias` dias (ativos), com tudo que a tela mostra."""
    base = Agendamento.objects.com_detalhes()
    hoje, proximos = list(base.hoje()), list(base.proximos_dias(dias))
    return {"hoje": hoje, "proximos": proximos, "dias": dias, "total": len(hoje) + len(proximos)}


def a_realizar(com_valores=False):
    """Serviços solicitados ou em andamento ainda não concluídos, somando os módulos sem contar duas vezes."""
    atendimentos = (Atendimento.objects.em_aberto().filter(item_vip__isnull=True, registro_regravacao__isnull=True)
                    .count())
    vip = RegistroVip.objects.filter(status=RegistroVip.Status.EM_ANDAMENTO).count()
    abertas = (RegistroRegravacao.objects.filter(cancelada=False)
               .filter(Q(data_concluida__isnull=True) | Q(tecnico__isnull=True)))
    regravacoes = abertas.count()
    # Dinheiro já recebido por serviços ainda não concluídos (pagamento antecipado): informado à parte, nunca somado a "A Receber"
    pre_pago = None
    if com_valores:           # valores em dinheiro só para quem vê o Financeiro
        pre_pago = (Atendimento.objects.em_aberto().aggregate(t=Sum("valor_pago"))["t"] or ZERO) + (
            abertas.filter(recebimento_situacao="recebido", atendimento__isnull=True).aggregate(t=Sum("valor"))["t"] or ZERO)
    return {"total": atendimentos + vip + regravacoes, "atendimentos": atendimentos, "vip": vip,
            "regravacoes": regravacoes, "pre_pago": pre_pago}


def caixas_da_pagina_inicial(usuario, hoje=None):
    """Só calcula (e só entrega ao template) o que o usuário pode ver: sem permissão, nem sai do servidor."""
    hoje = hoje or timezone.localdate()
    caixas = {}
    if usuario.has_perm("financeiro.ver_financeiro"):
        caixas["devedores"] = resumo_devedores(hoje=hoje)
        if usuario.has_perm("cadastros.view_aluno") and usuario.has_perm("cadastros.anexar_comprovante"):
            caixas["devedores_cursos"] = resumo_devedores_cursos(hoje=hoje)
            caixas["pode_pagar_curso"] = usuario.has_perm("financeiro.add_recebimento")
        caixas["a_receber"] = a_receber(hoje)
        caixas["pode_receber"] = usuario.has_perm("financeiro.add_recebimento")
        if usuario.has_perm("financeiro.registrar_repasse"):
            caixas["a_repassar"] = {"total": repasse.total_a_repassar()}
    if usuario.has_perm("regravacoes.view_registroregravacao") and "regravacoes" in modulos_do_usuario(usuario):
        caixas["regravacoes_pendentes"] = {"total": RegistroRegravacao.objects.filter(cancelada=False, pendente=True).count()}
    if usuario.has_perm("agenda.view_agendamento"):
        caixas["agendados"] = agendados()
    if usuario.has_perm("cadastros.view_aluno") and "cursos" in modulos_do_usuario(usuario):
        interessados = Aluno.objects.filter(situacao=Aluno.Situacao.INTERESSADO).count()
        if interessados:
            caixas["interessados"] = {"total": interessados}
    if usuario.has_perm("atendimentos.view_atendimento"):
        caixas["a_realizar"] = a_realizar(com_valores=usuario.has_perm("financeiro.ver_financeiro"))
    return caixas
