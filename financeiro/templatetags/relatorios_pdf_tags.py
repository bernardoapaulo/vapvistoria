"""Botão e janela "Gerar PDF" de cada aba, e o "Relatório do Financeiro" do topo."""
from django import template
from django.utils import timezone

from .. import relatorios

register = template.Library()


def _base(context):
    request = context["request"]
    hoje = timezone.localdate()
    return {"request": request, "csrf_token": context.get("csrf_token"), "hoje": hoje, "mes_atual": f"{hoje:%Y-%m}"}


@register.inclusion_tag("financeiro/relatorio_janela.html", takes_context=True)
def pdf_da_aba(context, chave, total=None):
    """Numa aba com seleção, mostra também a barra "Selecionar todas". `total` = total do filtro que a tela exibe."""
    ctx = _base(context)
    parametros = ctx["request"].GET.copy()
    parametros.pop("page", None)
    ctx.update(aba=relatorios.ABAS[chave], filtros=parametros.urlencode(), total_filtro=total)
    return ctx


@register.inclusion_tag("financeiro/relatorio_geral.html", takes_context=True)
def relatorio_geral(context):
    ctx = _base(context)
    usuario = ctx["request"].user
    ctx["abas"] = [a for a in relatorios.ABAS.values() if not a.permissao or usuario.has_perm(a.permissao)]
    return ctx
