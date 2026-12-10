"""Compromissos livres (criar, editar, mover, excluir), tags, busca de clientes e PDF do dia/semana. Tudo com permissão no servidor."""
from datetime import date, datetime, timedelta
from io import BytesIO

from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models import Count
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views import View
from django.views.generic import TemplateView

from cadastros.crud import CriarCrud, EditarCrud, ExcluirCrud, ListaCrud
from cadastros.models import Cliente

from .calendario import Montador, intervalo_do_dia
from .forms import CompromissoForm, TagForm
from .models import EventoAgenda, TagAgenda


def _erros(form):
    erros = {c: [str(m) for m in lista] for c, lista in form.errors.items()}
    return JsonResponse({"ok": False, "erros": erros}, status=400)


def _aviso_conflito(evento):
    conflitos = list(evento.conflitos()[:3])
    if not conflitos:
        return ""
    nomes = ", ".join(c.titulo for c in conflitos)
    return f"Atenção: este horário coincide com outro compromisso ({nomes}). O evento foi salvo mesmo assim."


class _ApiPermissao(PermissionRequiredMixin, View):
    """Endpoints JSON: sem permissão devolvem 403 (não redirecionam)."""
    raise_exception = True
    http_method_names = ["post"]


class CompromissoSalvar(_ApiPermissao):
    """Cria (sem pk) ou edita (com pk) um compromisso. Permissão conforme a ação."""

    def has_permission(self):
        acao = "change" if self.request.POST.get("pk") else "add"
        return self.request.user.has_perm(f"agenda.{acao}_eventoagenda")

    def post(self, request):
        pk = request.POST.get("pk")
        instancia = get_object_or_404(EventoAgenda, pk=pk) if pk else EventoAgenda(criado_por=request.user)
        form = CompromissoForm(request.POST, instance=instancia)
        if not form.is_valid():
            return _erros(form)
        evento = form.save()
        return JsonResponse({"ok": True, "aviso": _aviso_conflito(evento)})


class CompromissoMover(_ApiPermissao):
    """Arrastar ou esticar no calendário. O calendário manda a hora local (sem fuso) como 'AAAA-MM-DDTHH:MM' ou 'AAAA-MM-DD'."""
    permission_required = "agenda.change_eventoagenda"

    def post(self, request):
        e = get_object_or_404(EventoAgenda, pk=request.POST.get("pk"))
        dia_inteiro = request.POST.get("dia_inteiro") == "true"
        fuso = timezone.get_current_timezone()
        if dia_inteiro:
            ini, fim = parse_date(request.POST.get("inicio", "")), parse_date(request.POST.get("fim", ""))
            if not ini:
                return JsonResponse({"ok": False, "erros": {"inicio": ["Data inválida."]}}, status=400)
            fim = fim if fim and fim > ini else ini + timedelta(days=1)
            e.inicio = timezone.make_aware(datetime.combine(ini, datetime.min.time()), fuso)
            e.fim = timezone.make_aware(datetime.combine(fim, datetime.min.time()), fuso)
        else:
            ini, fim = parse_datetime(request.POST.get("inicio", "")), parse_datetime(request.POST.get("fim", ""))
            if not ini:
                return JsonResponse({"ok": False, "erros": {"inicio": ["Data inválida."]}}, status=400)
            fim = fim or ini + timedelta(hours=1)
            e.inicio, e.fim = timezone.make_aware(ini.replace(tzinfo=None), fuso), timezone.make_aware(fim.replace(tzinfo=None), fuso)
            if e.fim <= e.inicio:
                return JsonResponse({"ok": False, "erros": {"fim": ["O fim deve ser depois do início."]}}, status=400)
        e.dia_inteiro = dia_inteiro
        e.save(update_fields=["inicio", "fim", "dia_inteiro", "atualizado_em"])
        return JsonResponse({"ok": True, "aviso": _aviso_conflito(e)})


class CompromissoExcluir(_ApiPermissao):
    permission_required = "agenda.delete_eventoagenda"

    def post(self, request):
        get_object_or_404(EventoAgenda, pk=request.POST.get("pk")).delete()
        return JsonResponse({"ok": True})


class ClientesBusca(PermissionRequiredMixin, View):
    """Autocompletar do cliente: só id e nome (nada de CPF ou telefone)."""
    raise_exception = True

    def has_permission(self):
        u = self.request.user
        return u.has_perm("agenda.add_eventoagenda") or u.has_perm("agenda.change_eventoagenda")

    def get(self, request):
        termo = request.GET.get("q", "").strip()
        if len(termo) < 2:
            return JsonResponse([], safe=False)
        achados = Cliente.objects.filter(nome__icontains=termo).order_by("nome").values("id", "nome")[:10]
        return JsonResponse(list(achados), safe=False)


# ---------- Tags ----------
class TagLista(ListaCrud):
    model = TagAgenda
    template_name = "agenda/tag_lista.html"
    campos_busca = ["nome"]
    paginate_by = None

    def get_queryset(self):
        return super().get_queryset().annotate(em_uso=Count("eventos"))


class TagCriar(CriarCrud):
    model = TagAgenda
    form_class = TagForm
    template_name = "agenda/tag_form.html"
    success_url = reverse_lazy("agenda_tags")
    mensagem_sucesso = "Tag criada."

    def get_context_data(self, **kwargs):
        return super().get_context_data(titulo="Nova tag", **kwargs)


class TagEditar(EditarCrud):
    model = TagAgenda
    form_class = TagForm
    template_name = "agenda/tag_form.html"
    success_url = reverse_lazy("agenda_tags")
    mensagem_sucesso = "Tag atualizada."

    def get_context_data(self, **kwargs):
        return super().get_context_data(titulo="Editar tag", **kwargs)


class TagExcluir(ExcluirCrud):
    model = TagAgenda
    template_name = "agenda/tag_excluir.html"
    success_url = reverse_lazy("agenda_tags")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["em_uso"] = self.object.eventos.count()
        return ctx

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.has_perm("agenda.delete_tagagenda") and kwargs.get("pk"):
            tag = get_object_or_404(TagAgenda, pk=kwargs["pk"])
            if tag.padrao:
                messages.error(request, "As tags padrão podem ser editadas, mas não excluídas.")
                return redirect("agenda_tags")
        return super().dispatch(request, *args, **kwargs)


# ---------- PDF do dia ou da semana ----------
class AgendaPdf(PermissionRequiredMixin, View):
    """Resumo para imprimir. Sem dados sensíveis: só título genérico, horário, tags e local (nada de cliente, placa ou valores)."""
    permission_required = "agenda.view_eventoagenda"
    raise_exception = True

    def get(self, request):
        from .pdf import gerar_pdf_agenda
        dia = parse_date(request.GET.get("dia", "")) or timezone.localdate()
        semana = request.GET.get("modo") == "semana"
        if semana:
            dia = dia - timedelta(days=(dia.weekday() + 1) % 7)        # domingo
        ini, _ = intervalo_do_dia(dia)
        fim = ini + timedelta(days=7 if semana else 1)
        eventos = Montador(request.user, ini, fim).todos()
        pdf = gerar_pdf_agenda(eventos, dia, 7 if semana else 1, timezone.localtime())
        resposta = HttpResponse(pdf, content_type="application/pdf")
        resposta["Content-Disposition"] = f'inline; filename="agenda-{dia.isoformat()}.pdf"'
        resposta["Cache-Control"] = "private, no-store"
        return resposta
