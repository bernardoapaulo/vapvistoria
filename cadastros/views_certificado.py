"""
Geração do certificado em PDF. Só o Administrador (permissão conferida no servidor); exige aluno Aprovado e comprovante
de pagamento anexado, também na URL direta. Cada emissão fica registrada (aluno, número, quem e quando). O PDF é gerado
na hora e não é guardado.
"""
import logging

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from . import certificado_pdf, comprovantes, cursos, historico_aluno
from .models import Aluno, CertificadoEmitido, HistoricoAluno

logger = logging.getLogger("vap")


class EmitirCertificadoForm(forms.Form):
    data = forms.DateField(label="Data impressa no certificado", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                           error_messages={"required": "Informe a data do certificado.", "invalid": "Data inválida."})
    com_numero = forms.BooleanField(label="Imprimir o número do certificado", required=False, initial=True)
    com_verso = forms.BooleanField(label="Incluir o verso com o conteúdo programático", required=False, initial=True)
    com_assinatura = forms.BooleanField(label="Usar a assinatura digitalizada do instrutor", required=False)

    def __init__(self, *args, tem_conteudo, tem_assinatura, **kwargs):
        super().__init__(*args, **kwargs)
        if not tem_conteudo:
            del self.fields["com_verso"]
        if not tem_assinatura:
            del self.fields["com_assinatura"]


def _pendencias(aluno, cfg):
    faltam = []
    if not aluno.curso_id:
        faltam.append("o curso do aluno")
    if not aluno.carga_horaria:
        faltam.append("a carga horária do aluno")
    if not aluno.cpf:
        faltam.append("o CPF do aluno")
    for valor, rotulo in ((cfg.nome_centro, "o nome do centro de capacitação (aba Empresa)"), (cfg.cnpj, "o CNPJ (aba Empresa)"),
                          (cfg.cidade, "a cidade (aba Empresa)"),
                          (aluno.turma.instrutor.strip() or cfg.instrutor_nome, "o instrutor (na turma ou na aba Empresa)")):
        if not valor:
            faltam.append(rotulo)
    return faltam


def _numerar(aluno, ano):
    """Reemissão do mesmo aluno mantém o número; o primeiro certificado dele pega o próximo do ano."""
    anterior = CertificadoEmitido.objects.filter(aluno=aluno).order_by("emitido_em", "id").first()
    if anterior:
        return anterior.ano, anterior.sequencia
    from regravacoes.documentos.emissao import proximo_numero
    return ano, proximo_numero("certificado", ano)


class CertificadoGerar(PermissionRequiredMixin, View):
    permission_required = "cadastros.emitir_documento_turma"

    def _preparar(self, request, pk):
        from regravacoes.models import ConfiguracaoEmpresa
        aluno = get_object_or_404(Aluno.objects.select_related("turma", "curso"), pk=pk)
        bloqueio = comprovantes.motivo_bloqueio_certificado(aluno)
        if bloqueio:
            return None, None, HttpResponseForbidden(bloqueio, content_type="text/plain; charset=utf-8")
        cfg = ConfiguracaoEmpresa.obter()
        faltam = _pendencias(aluno, cfg)
        if faltam:
            messages.error(request, f"Para gerar o certificado, preencha: {', '.join(faltam)}.")
            return None, None, redirect(aluno)
        return aluno, cfg, None

    def _form(self, aluno, cfg, dados=None):
        termino = aluno.turma.data_termino or aluno.turma.data_inicio
        return EmitirCertificadoForm(
            dados, initial={"data": termino}, tem_conteudo=bool(aluno.curso.conteudo_programatico.strip()),
            tem_assinatura=bool(cfg.assinatura_instrutor))

    def get(self, request, pk):
        aluno, cfg, resposta = self._preparar(request, pk)
        if resposta:
            return resposta
        return render(request, "cadastros/certificado_emitir.html", {
            "aluno": aluno, "form": self._form(aluno, cfg), "aviso_certificado": comprovantes.aviso_certificado(aluno)})

    def post(self, request, pk):
        aluno, cfg, resposta = self._preparar(request, pk)
        if resposta:
            return resposta
        form = self._form(aluno, cfg, request.POST)
        if not form.is_valid():
            messages.error(request, "Não foi possível gerar o certificado. Corrija o que está indicado.")
            return render(request, "cadastros/certificado_emitir.html", {
                "aluno": aluno, "form": form, "aviso_certificado": comprovantes.aviso_certificado(aluno)})
        c = form.cleaned_data
        turma = aluno.turma
        with transaction.atomic():
            ano, sequencia = _numerar(aluno, timezone.localdate().year)
            registro = CertificadoEmitido.objects.create(
                aluno=aluno, ano=ano, sequencia=sequencia, data_certificado=c["data"], com_numero=c["com_numero"],
                com_verso=c.get("com_verso", False), emitido_por=request.user)
            historico_aluno.registrar(
                aluno, HistoricoAluno.Tipo.CERTIFICADO,
                f"Certificado emitido" + (f" (nº {registro.numero})" if c["com_numero"] else ""), request.user)
            pdf = certificado_pdf.gerar({
                "centro": cfg.nome_centro, "cnpj": cfg.cnpj, "nome": aluno.nome, "cpf": aluno.cpf, "rg": aluno.identidade.strip(),
                "curso": aluno.curso.nome, "carga": aluno.carga_horaria,
                "periodo": cursos.periodo_do_certificado(turma.data_inicio, turma.data_termino),
                "cidade": cfg.cidade, "data": cursos.data_por_extenso(c["data"]).lower(),
                "instrutor": turma.instrutor.strip() or cfg.instrutor_nome, "cargo": cfg.instrutor_cargo or "Instrutor",
                "qualificacao": cfg.instrutor_qualificacao,
                "assinatura": cfg.assinatura_para_pdf() if c.get("com_assinatura") else None,
                "escala_assinatura": cfg.tamanho_assinatura_certificado,
                "numero": registro.numero if c["com_numero"] else None,
                "conteudo": aluno.curso.conteudo_programatico if c.get("com_verso") else "",
                "logo": bytes(cfg.logo) if cfg.logo else None,
            })
        logger.info("Certificado %s emitido: aluno %s, usuário %s", registro.numero, aluno.pk, request.user.pk)
        resposta = HttpResponse(pdf, content_type="application/pdf")
        resposta["Content-Disposition"] = f'inline; filename="certificado-{registro.ano}-{registro.sequencia:04d}.pdf"'
        resposta["Cache-Control"] = "no-store"
        resposta["X-Content-Type-Options"] = "nosniff"
        return resposta
