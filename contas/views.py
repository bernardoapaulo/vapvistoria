from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.utils import timezone
from django.views.generic import TemplateView

from .acesso import pagina_inicial

from agenda.consultas import contar_pendencias
from agenda.models import Agendamento
from atendimentos.models import Atendimento
from cadastros.models import Aluno, Cliente, Veiculo
from dashboard.inicio import caixas_da_pagina_inicial
from dashboard.services import resumo_do_mes
from financeiro.models import FormaPagamento
from financeiro.services import resumo_do_mes as resumo_financeiro_do_mes
from servicos.models import TipoServico


class InicioView(LoginRequiredMixin, TemplateView):
    """Página inicial simples com contadores. Será enriquecida nas próximas etapas."""
    template_name = "inicio.html"

    def dispatch(self, request, *args, **kwargs):
        # Perfil sem o módulo "inicio" (ex.: Funcionário) vai direto para a página inicial dele
        if request.user.is_authenticated and pagina_inicial(request.user) != "inicio":
            return redirect(pagina_inicial(request.user))
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["total_clientes"] = Cliente.objects.count()
        ctx["total_alunos"] = Aluno.objects.count()
        ctx["total_veiculos"] = Veiculo.objects.count()
        ctx["total_servicos"] = TipoServico.objects.filter(ativo=True).count()
        ctx["total_em_aberto"] = Atendimento.objects.em_aberto().count()
        ctx["recentes"] = Atendimento.objects.select_related("cliente", "aluno", "tipo_servico")[:5]
        if self.request.user.has_perm("atendimentos.view_atendimento"):
            ctx["resumo_mes"] = resumo_do_mes(com_valores=self.request.user.has_perm("atendimentos.ver_faturamento"))
        if self.request.user.has_perm("financeiro.ver_financeiro"):
            ctx["resumo_financeiro"] = resumo_financeiro_do_mes()
        # As 4 caixas (Devedores, A Receber, Agendados, A Realizar): só entra o que o perfil pode ver (dashboard/inicio.py)
        ctx["caixas"] = caixas_da_pagina_inicial(self.request.user)
        ctx["formas"], ctx["hoje"] = FormaPagamento.choices, timezone.localdate()
        if self.request.user.has_perm("agenda.view_agendamento"):
            ctx["agenda_hoje"] = Agendamento.objects.com_detalhes().hoje()
            ctx["total_pendencias"] = contar_pendencias()
        return ctx
