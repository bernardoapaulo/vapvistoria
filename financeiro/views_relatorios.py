"""
PDFs do Financeiro e das abas Consultas, Vistoria Cautelar, Vip/Preparação e Regravações (só Administrador:
`financeiro.ver_financeiro`, mais a permissão de ver a lista de origem; Repasses exige também `registrar_repasse`).
O PDF é gerado na hora, nunca guardado, sem cache; a auditoria registra quem emitiu, qual relatório, o período e a
quantidade de linhas (sem nomes nem valores).
"""
import logging

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, QueryDict
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View

from regravacoes.models import ConfiguracaoEmpresa

from . import relatorios, relatorios_pdf
from .models import RegistroAuditoria
from .regras import auditar
from .views import ModuloFinanceiro

logger = logging.getLogger("vap")


def _empresa():
    cfg = ConfiguracaoEmpresa.obter()
    contato = " · ".join(x for x in (f"Tel.: {cfg.telefones}" if cfg.telefones else "", f"E-mail: {cfg.email}" if cfg.email else "") if x)
    dados = {"razao_social": cfg.razao_social, "cnpj": cfg.cnpj, "endereco": cfg.endereco, "contato": contato}
    return dados, bytes(cfg.logo) if cfg.logo else None


def _exigir(request, chaves):
    for chave in chaves:
        info = relatorios.aba(chave)
        for permissao in (info.permissao, info.ver):
            if permissao and not request.user.has_perm(permissao):
                raise PermissionDenied


def _ids(valores):
    if len(valores) > relatorios.LIMITE_LINHAS:
        raise relatorios.ErroDeRelatorio(f"Selecione no máximo {relatorios.LIMITE_LINHAS} itens.")
    if not all(v.isdigit() and len(v) <= 12 for v in valores):
        raise relatorios.ErroDeRelatorio("A seleção tem itens inválidos. Atualize a página e selecione de novo.")
    return sorted({int(v) for v in valores})


def _responder(request, chaves, pedido, titulo, arquivo, identificador, com_indice, origem="Financeiro"):
    secoes = relatorios.montar(chaves, pedido)
    orientacao = request.POST.get("orientacao")
    largas = any(len(t.cabecalho) > 5 for s in secoes for t in s.elementos if isinstance(t, relatorios.Tabela))
    paisagem = orientacao == "paisagem" or (orientacao != "retrato" and largas)
    empresa, logo = _empresa()
    periodo = pedido.periodo_texto
    if com_indice:
        periodo = f"{relatorios.data_br(pedido.periodo.inicio)} a {relatorios.data_br(pedido.periodo.fim)}"
    pdf = relatorios_pdf.gerar(
        secoes, empresa=empresa, logo=logo, titulo=titulo, periodo_texto=periodo,
        filtros_texto="; ".join(pedido.filtros_texto) + (" · nomes ocultados" if pedido.ocultar else ""),
        emitido_em=timezone.localtime(), emitido_por=request.user.get_username(), paisagem=paisagem, com_indice=com_indice)
    selecao = " (selecionados)" if pedido.ids is not None else ""
    pessoal = "; com dados pessoais (chassi ou proprietário)" if pedido.sensivel else ""
    auditar(RegistroAuditoria.Entidade.RELATORIO, 0, "pdf_emitido",
            f"PDF do {origem} emitido: {identificador}{selecao}; período: {periodo or '—'}; linhas: {pedido.linhas}{pessoal}.",
            request.user)
    logger.info("PDF do %s (%s) emitido por usuário %s: %s linha(s)%s", origem, identificador, request.user.pk, pedido.linhas, pessoal)
    resposta = HttpResponse(pdf, content_type="application/pdf")
    resposta["Content-Disposition"] = f'attachment; filename="{arquivo}"'
    resposta["Cache-Control"] = "no-store"
    return resposta


class PdfDaAba(ModuloFinanceiro, View):
    """POST de uma aba: `modo` (selecionados | filtro), `filtros` (o GET da tela), `sel`, `col`, `bloco`."""
    http_method_names = ["post"]

    def post(self, request, aba):
        info = relatorios.aba(aba)
        if info is None:
            raise Http404("Relatório inexistente.")
        _exigir(request, [aba])
        filtros_tela = request.POST.get("filtros", "")[:2000]
        voltar = reverse(info.url) + (f"?{filtros_tela}" if filtros_tela else "")
        try:
            pedido = relatorios.Pedido(
                params=QueryDict(filtros_tela), ocultar=bool(request.POST.get("ocultar")),
                colunas=set(request.POST.getlist("col")) if info.colunas else None,
                blocos=set(request.POST.getlist("bloco")) if info.blocos else None)
            if info.blocos and not pedido.blocos:
                raise relatorios.ErroDeRelatorio("Marque ao menos um bloco para o relatório.")
            if request.POST.get("modo") == "selecionados" and info.selecionavel:
                pedido.ids = {"sel": _ids(request.POST.getlist("sel")), "sel_alunos": _ids(request.POST.getlist("sel_alunos"))}
                if not any(pedido.ids.values()):
                    raise relatorios.ErroDeRelatorio("Selecione ao menos um item (ou use “PDF do filtro atual”).")
            if aba in ("resumo", "fluxo"):
                from .forms import FiltroPeriodoForm
                pedido.periodo = FiltroPeriodoForm(pedido.params or None).periodo_escolhido()
            elif info.pede_periodo:
                pedido.periodo = relatorios.periodo_do_formulario(request.POST)
            if info.origem:        # aba de outro módulo (Consultas, Vip/Preparação...): o mesmo mecanismo
                return _responder(request, [aba], pedido, f"Relatório de {info.origem}", f"relatorio-{aba}.pdf", aba, False,
                                  origem=info.origem)
            return _responder(request, [aba], pedido, f"Financeiro — {info.titulo}", f"financeiro-{aba}.pdf", aba, False)
        except relatorios.ErroDeRelatorio as erro:
            messages.error(request, str(erro))
            return redirect(voltar)


class PdfGeral(ModuloFinanceiro, View):
    """Relatório do Financeiro: as abas marcadas, num PDF só, com índice."""
    http_method_names = ["post"]

    def post(self, request):
        chaves = [c for c in relatorios.ABAS if c in request.POST.getlist("abas")]
        _exigir(request, chaves)
        voltar = request.POST.get("voltar", "")
        if not voltar.startswith("/financeiro/"):
            voltar = reverse("financeiro")
        try:
            if not chaves:
                raise relatorios.ErroDeRelatorio("Marque ao menos uma aba para o relatório.")
            pedido = relatorios.Pedido(geral=True, ocultar=bool(request.POST.get("ocultar")),
                                       periodo=relatorios.periodo_do_formulario(request.POST))
            return _responder(request, chaves, pedido, "Relatório do Financeiro", "relatorio-financeiro.pdf",
                              "geral (" + ", ".join(chaves) + ")", True)
        except relatorios.ErroDeRelatorio as erro:
            messages.error(request, str(erro))
            return redirect(voltar)
