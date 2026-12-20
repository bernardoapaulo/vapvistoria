"""Telas de exclusão (confirmação com o que vai sair e motivo obrigatório) e a lista de excluídos."""
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from financeiro.dinheiro import reais
from financeiro.models import Recebimento
from regravacoes.models import RegistroRegravacao
from vip_preparacao.models import RegistroVip

from . import exclusao
from .models import Atendimento

APAGAR_SERVICO = "atendimentos.delete_atendimento"
ESTORNAR = "financeiro.estornar_recebimento"
TELA = "atendimentos/excluir.html"


def _mostrar_erros(request, erro):
    for texto in erro.messages:
        messages.error(request, texto)


class AtendimentoExcluir(PermissionRequiredMixin, View):
    permission_required = APAGAR_SERVICO

    def _obter(self, request, pk):
        """(atendimento, resposta): a resposta vem pronta quando não há o que confirmar aqui."""
        a = get_object_or_404(Atendimento.todos.select_related("tipo_servico", "cliente", "aluno"), pk=pk)
        if a.excluido:
            messages.info(request, "Este serviço já foi excluído.")
            return a, redirect("atendimento_lista")
        item = getattr(a, "item_vip", None)
        if item is not None:
            messages.info(request, "Este serviço foi gerado por um registro VIP/Preparação: exclua o registro inteiro.")
            return a, redirect("vip_excluir", pk=item.registro_id)
        registro = getattr(a, "registro_regravacao", None)
        if registro is not None:
            messages.info(request, "Este serviço foi gerado por uma regravação: exclua a regravação.")
            return a, redirect("regravacao_excluir", pk=registro.pk)
        return a, None

    def _tela(self, request, a):
        resumo = exclusao.resumo([a])
        return render(request, TELA, {
            "titulo": "Excluir serviço", "objeto": a, "resumo": resumo, "voltar": a.get_absolute_url(),
            "pode_estornar": request.user.has_perm(ESTORNAR),
        })

    def get(self, request, pk):
        a, resposta = self._obter(request, pk)
        return resposta or self._tela(request, a)

    def post(self, request, pk):
        a, resposta = self._obter(request, pk)
        if resposta:
            return resposta
        tem_pagamento = Recebimento.objects.validos().filter(atendimento=a).exists()
        if tem_pagamento and not request.user.has_perm(ESTORNAR):
            raise PermissionDenied("Somente um administrador exclui um serviço com pagamentos.")
        try:
            exclusao.excluir_atendimentos(
                [a], request.POST.get("motivo"), request.user,
                remover_comprovante=request.POST.get("remover_comprovante") == "1",
                desligar_cobranca=request.POST.get("desligar_cobranca") == "1")
        except ValidationError as erro:
            _mostrar_erros(request, erro)
            return self._tela(request, a)
        messages.success(request, "Serviço excluído." + (" Os pagamentos foram estornados." if tem_pagamento else ""))
        return redirect("atendimento_lista")


class RecebimentoExcluir(PermissionRequiredMixin, View):
    permission_required = ("financeiro.ver_financeiro", ESTORNAR)

    def _obter(self, pk):
        return get_object_or_404(Recebimento.todos.select_related("atendimento"), pk=pk)

    def _tela(self, request, r):
        return render(request, "atendimentos/excluir_pagamento.html", {
            "r": r, "voltar": reverse("atendimento_detalhe", args=[r.atendimento_id]),
            "impedimentos": exclusao.impedimentos([r]) if not r.estornado else
            ([exclusao.MES_FECHADO.format(data=r.data)] if exclusao.financeiro.mes_fechado(r.data) else []),
        })

    def get(self, request, pk):
        r = self._obter(pk)
        if r.excluido:
            messages.info(request, "Este pagamento já foi excluído.")
            return redirect("atendimento_detalhe", pk=r.atendimento_id)
        return self._tela(request, r)

    def post(self, request, pk):
        r = self._obter(pk)
        try:
            excluido = exclusao.excluir_recebimento(r, request.POST.get("motivo"), request.user)
        except ValidationError as erro:
            _mostrar_erros(request, erro)
            return self._tela(request, r)
        if excluido is None:
            messages.info(request, "Este pagamento já foi excluído.")
        else:
            messages.success(request, f"Pagamento de {reais(excluido.valor)} excluído e estornado.")
        return redirect("atendimento_detalhe", pk=r.atendimento_id)


def excluir_registro_com_servicos(request, registro, titulo, lista):
    """Confirmação e exclusão de um registro VIP/Regravação que já gerou serviços (só o Administrador)."""
    if not request.user.has_perms((APAGAR_SERVICO, ESTORNAR)):
        messages.error(request, "Este registro já gerou lançamentos: só um administrador pode excluí-lo.")
        return redirect(registro.get_absolute_url())
    if request.method == "POST":
        try:
            saiu = exclusao.excluir_registro(registro, request.POST.get("motivo"), request.user)
        except ValidationError as erro:
            _mostrar_erros(request, erro)
        else:
            messages.success(request, "Registro excluído." if saiu else "Este registro já foi excluído.")
            return redirect(lista)
    return render(request, TELA, {
        "titulo": titulo, "objeto": registro, "voltar": registro.get_absolute_url(), "pode_estornar": True,
        "resumo": exclusao.resumo(exclusao.atendimentos_do_registro(registro)),
    })


# ---------- Excluídos (restaurar) ----------
TIPOS = {"servico": Atendimento, "vip": RegistroVip, "regravacao": RegistroRegravacao}


class Excluidos(PermissionRequiredMixin, View):
    permission_required = APAGAR_SERVICO

    def get(self, request):
        servicos = (Atendimento.todos.filter(excluido_em__isnull=False, item_vip__isnull=True,
                                             registro_regravacao__isnull=True)
                    .select_related("tipo_servico", "cliente", "aluno", "excluido_por"))
        linhas = [("servico", "Serviço", o) for o in servicos]
        for chave, rotulo, modelo in (("vip", "VIP/Preparação", RegistroVip),
                                      ("regravacao", "Regravação", RegistroRegravacao)):
            linhas += [(chave, rotulo, o) for o in
                       modelo.todos.filter(excluido_em__isnull=False).select_related("excluido_por")]
        linhas.sort(key=lambda linha: linha[2].excluido_em, reverse=True)
        return render(request, "atendimentos/excluidos.html", {"linhas": linhas[:200]})


class Restaurar(PermissionRequiredMixin, View):
    permission_required = APAGAR_SERVICO
    http_method_names = ["post"]

    def post(self, request, tipo, pk):
        modelo = TIPOS.get(tipo)
        objeto = get_object_or_404(modelo.todos, pk=pk) if modelo else None
        if objeto is None:
            return redirect("excluidos")
        funcao = exclusao.restaurar_atendimento if tipo == "servico" else exclusao.restaurar_registro
        if funcao(objeto, request.user):
            messages.success(request, "Restaurado. Os pagamentos não voltam: registre-os de novo, se for o caso.")
        else:
            messages.info(request, "Este item já tinha sido restaurado.")
        return redirect("excluidos")
