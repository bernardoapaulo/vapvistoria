"""
Monta os eventos do calendário a partir de 3 fontes: compromissos livres (editáveis), agendamentos de atendimentos e
eventos automáticos dos outros módulos (só leitura, com link para o registro de origem).

LGPD: só vai o necessário (título, horário, tags, local). Nada de telefone, CPF ou endereço. Cada fonte só aparece para
quem tem a permissão de ver aquele módulo.
"""
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from cadastros import cursos

from .models import Agendamento, EventoAgenda, TagAgenda

LIMITE = 500
COR_PADRAO = {codigo: cor for codigo, _, cor in TagAgenda.PADRAO}
NOME_PADRAO = {codigo: nome for codigo, nome, _ in TagAgenda.PADRAO}
CODIGO_POR_CATEGORIA = {"regravacao": "regravacao", "capacitacao": "curso", "pequenos_reparos": "reparos"}


def iso_local(valor):
    """Hora local SEM fuso: o calendário mostra exatamente o horário da empresa."""
    return timezone.localtime(valor).replace(tzinfo=None).isoformat()


def _tag_json(tag):
    return {"id": tag.pk, "nome": tag.nome, "cor": tag.cor}


class Montador:
    def __init__(self, usuario, ini, fim, tags_filtro=None, busca=""):
        """ini/fim: datetimes com fuso (ou None). tags_filtro: None = todas; senão, conjunto de ids de tag."""
        agora = timezone.now()
        self.usuario = usuario
        self.ini = ini or agora - timedelta(days=30)
        self.fim = fim or agora + timedelta(days=30)
        self.dia_ini = timezone.localtime(self.ini).date()
        self.dia_fim = timezone.localtime(self.fim).date()           # exclusivo
        self.tags_filtro = tags_filtro
        self.busca = busca.strip().lower()
        self.por_codigo = {t.codigo: t for t in TagAgenda.objects.exclude(codigo="")}

    # ---------- apoio ----------
    def _tag_padrao(self, codigo):
        tag = self.por_codigo.get(codigo)
        if tag:
            return [_tag_json(tag)]
        return [{"id": None, "nome": NOME_PADRAO[codigo], "cor": COR_PADRAO[codigo]}]

    def _passa(self, evento, texto_busca=""):
        if self.tags_filtro is not None:
            if not any(t["id"] in self.tags_filtro for t in evento["extendedProps"]["tags"]):
                return False
        if self.busca and self.busca not in f'{evento["title"]} {texto_busca}'.lower():
            return False
        return True

    def _auto(self, chave, titulo, dia, url, codigo, origem, pdf_titulo, ate=None, extra_busca=""):
        """Evento automático de dia inteiro (só leitura)."""
        ate = ate or dia
        tags = self._tag_padrao(codigo)
        ev = {
            "id": chave, "title": titulo, "start": dia.isoformat(), "end": (ate + timedelta(days=1)).isoformat(), "allDay": True,
            "url": url, "classNames": [f"evento-tag-{tags[0]['cor']}", "evento-automatico"],
            "extendedProps": {"tipo": "automatico", "origem": origem, "tags": tags, "editavel": False, "pdf_titulo": pdf_titulo},
        }
        return ev if self._passa(ev, extra_busca) else None

    # ---------- fontes ----------
    def livres(self):
        u = self.usuario
        if not u.has_perm("agenda.view_eventoagenda"):
            return
        qs = (EventoAgenda.objects.prefetch_related("tags").select_related("cliente")
              .filter(inicio__lt=self.fim, fim__gt=self.ini)[:LIMITE])
        pode = u.has_perm("agenda.change_eventoagenda")
        for e in qs:
            tags = [_tag_json(t) for t in e.tags.all()]
            classes = [f"evento-tag-{tags[0]['cor']}" if tags else "evento-tag-cinza"] + (["evento-cancelado"] if e.cancelado else [])
            if e.dia_inteiro:
                ini, fim = timezone.localtime(e.inicio).date().isoformat(), timezone.localtime(e.fim).date().isoformat()
            else:
                ini, fim = iso_local(e.inicio), iso_local(e.fim)
            ev = {
                "id": f"ev-{e.pk}", "title": e.titulo, "start": ini, "end": fim, "allDay": e.dia_inteiro, "classNames": classes,
                "editable": pode,
                "extendedProps": {
                    "tipo": "livre", "origem": "Compromisso", "tags": tags, "editavel": pode, "pk": e.pk,
                    "situacao": e.situacao, "situacao_texto": e.get_situacao_display(), "local": e.local,
                    "observacao": e.observacao, "placa": e.placa, "cliente_id": e.cliente_id,
                    "cliente_nome": e.cliente.nome if e.cliente_id else "", "tag_ids": [t["id"] for t in tags],
                    "pdf_titulo": e.titulo,
                },
            }
            if self._passa(ev, f"{e.local} {e.observacao} {e.placa} {e.cliente.nome if e.cliente_id else ''}"):
                yield ev

    def agendamentos(self):
        if not self.usuario.has_perm("agenda.view_agendamento"):
            return
        qs = Agendamento.objects.com_detalhes().filter(inicio__lt=self.fim, fim__gt=self.ini)[:LIMITE]
        for g in qs:
            tipo = g.atendimento.tipo_servico
            tags = self._tag_padrao(CODIGO_POR_CATEGORIA.get(tipo.categoria, "vistoria"))
            classes = [f"evento-status-{g.status}", "evento-automatico"] + (["evento-atrasado"] if g.atrasado else [])
            ev = {
                "id": g.pk, "title": f"{tipo.nome} · {g.atendimento.pessoa_nome}",
                "start": iso_local(g.inicio), "end": iso_local(g.fim), "url": g.get_absolute_url(), "classNames": classes,
                "extendedProps": {"tipo": "agendamento", "origem": "Atendimento agendado", "tags": tags, "editavel": False,
                                  "situacao_texto": g.get_status_display(), "pdf_titulo": tipo.nome,
                                  "local": g.detalhe_local},
            }
            if self._passa(ev, g.atendimento.veiculo.placa if g.atendimento.veiculo_id else ""):
                yield ev

    @staticmethod
    def _dias_da_turma(t):
        """Datas informadas do curso; sem elas, cada dia se o período é curto, senão só o início e o término (turma longa)."""
        if t.datas_curso.strip():
            return [(d, "Curso") for d in cursos.datas_da_turma(t)]
        if not t.data_termino or (t.data_termino - t.data_inicio).days <= 6:
            return [(d, "Curso") for d in cursos.datas_da_turma(t)]
        return [(t.data_inicio, "Início da turma"), (t.data_termino, "Término da turma")]

    def turmas(self):
        from cadastros.models import Turma
        if not self.usuario.has_perm("cadastros.view_turma"):
            return
        qs = Turma.objects.exclude(status=Turma.Status.CANCELADA).filter(data_inicio__lt=self.dia_fim).filter(
            Q(data_termino__gte=self.dia_ini) | Q(data_termino__isnull=True, data_inicio__gte=self.dia_ini)
            | Q(datas_curso__gt=""))[:LIMITE]
        for t in qs:
            horario = f" · {t.horario_aulas}" if t.horario_aulas else ""
            for dia, rotulo in self._dias_da_turma(t):
                if self.dia_ini <= dia < self.dia_fim:
                    ev = self._auto(f"tu-{t.pk}-{dia.isoformat()}", f"{rotulo}: {t.nome}{horario if rotulo == 'Curso' else ''}", dia,
                                    reverse("turma_detalhe", args=[t.pk]), "curso", "Cursos (turma)", "Aula de curso")
                    if ev:
                        yield ev

    def regravacoes(self):
        from regravacoes.models import RegistroRegravacao
        if not self.usuario.has_perm("regravacoes.view_registroregravacao"):
            return
        qs = RegistroRegravacao.objects.filter(cancelada=False, data_agendada__gte=self.dia_ini, data_agendada__lt=self.dia_fim)[:LIMITE]
        for r in qs:
            ev = self._auto(f"rg-{r.pk}", f"Regravação · {r.placa}", r.data_agendada, r.get_absolute_url(), "regravacao",
                            "Regravações (data agendada)", "Regravação agendada")
            if ev:
                yield ev

    def vip(self):
        from vip_preparacao.models import RegistroVip
        if not self.usuario.has_perm("vip_preparacao.view_registrovip"):
            return
        campos = (("data_preparacao", "Preparação"), ("data_vip", "VIP"), ("data_devolucao", "Devolução"))
        filtro = Q()
        for campo, _ in campos:
            filtro |= Q(**{f"{campo}__gte": self.dia_ini, f"{campo}__lt": self.dia_fim})
        for r in RegistroVip.objects.filter(filtro)[:LIMITE]:
            for campo, rotulo in campos:
                dia = getattr(r, campo)
                if dia and self.dia_ini <= dia < self.dia_fim:
                    ev = self._auto(f"vp-{r.pk}-{campo}", f"{rotulo} · {r.placa}", dia, r.get_absolute_url(), "vip",
                                    f"Vip/Preparação ({rotulo.lower()})", f"{rotulo} de veículo")
                    if ev:
                        yield ev

    def cobrancas(self):
        u = self.usuario
        if u.has_perm("vip_preparacao.view_registrovip"):
            from vip_preparacao.models import RegistroVip
            qs = RegistroVip.objects.filter(previsao_pagamento__gte=self.dia_ini, previsao_pagamento__lt=self.dia_fim)[:LIMITE]
            for r in qs:
                ev = self._auto(f"vc-{r.pk}", f"Previsão de pagamento · VIP {r.placa}", r.previsao_pagamento, r.get_absolute_url(),
                                "cobranca", "Previsão de pagamento (VIP)", "Previsão de pagamento")
                if ev:
                    yield ev
        if u.has_perm("financeiro.view_despesa"):
            from financeiro.models import Despesa
            qs = Despesa.objects.filter(data_pagamento__isnull=True, vencimento__gte=self.dia_ini, vencimento__lt=self.dia_fim)[:LIMITE]
            for d in qs:
                ev = self._auto(f"ds-{d.pk}", f"A pagar: {d.descricao}", d.vencimento, reverse("despesa_detalhe", args=[d.pk]),
                                "cobranca", "Despesa a pagar (vencimento)", "Despesa a pagar")
                if ev:
                    yield ev

    def todos(self):
        eventos = []
        for fonte in (self.livres, self.agendamentos, self.turmas, self.regravacoes, self.vip, self.cobrancas):
            eventos.extend(fonte())
        return eventos


def intervalo_do_dia(dia):
    inicio = timezone.make_aware(datetime.combine(dia, time.min))
    return inicio, inicio + timedelta(days=1)
