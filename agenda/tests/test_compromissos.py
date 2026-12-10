"""Etapa B: compromissos livres, tags, eventos automáticos de leitura, filtro, mover/redimensionar, PDF e permissões."""
import json
from datetime import date, timedelta
from io import BytesIO

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from agenda.models import EventoAgenda, TagAgenda
from agenda.tests.base import BaseAgendaTest


def eventos(resposta):
    return resposta.json()


class BaseCompromissoTest(BaseAgendaTest):
    def setUp(self):
        self.client.force_login(self.admin)
        self.tag = TagAgenda.objects.get(codigo="pessoal")
        self.dia = date(2030, 1, 7)

    def dados(self, **extra):
        dados = {"titulo": "Reunião de teste", "tags": [self.tag.pk], "data_inicio": "2030-01-07", "hora_inicio": "10:00",
                 "data_fim": "2030-01-07", "hora_fim": "11:00", "situacao": "agendado", "local": "Sala", "observacao": "", "placa": ""}
        dados.update(extra)
        return dados

    def criar_evento(self, **extra):
        dados = dict(titulo="Evento", inicio=self.momento(10), fim=self.momento(11), criado_por=self.admin)
        dados.update(extra)
        return EventoAgenda.objects.create(**dados)

    def lista(self, **params):
        params.setdefault("start", "2030-01-01T00:00:00-03:00")
        params.setdefault("end", "2030-02-01T00:00:00-03:00")
        return self.client.get(reverse("agenda_eventos"), params)


class TagsTest(BaseCompromissoTest):
    def test_sete_tags_padrao_existem_com_cores_da_paleta(self):
        tags = {t.codigo: t for t in TagAgenda.objects.exclude(codigo="")}
        self.assertEqual(set(tags), {"vistoria", "regravacao", "curso", "vip", "reparos", "pessoal", "cobranca"})
        self.assertTrue(all(t.cor in TagAgenda.Cor.values for t in tags.values()))

    def test_crud_de_tag(self):
        r = self.client.post(reverse("agenda_tag_nova"), {"nome": "  Reunião   Externa ", "cor": "rosa"})
        self.assertRedirects(r, reverse("agenda_tags"))
        t = TagAgenda.objects.get(cor="rosa")
        self.assertEqual(t.nome, "Reunião Externa")
        self.client.post(reverse("agenda_tag_editar", args=[t.pk]), {"nome": "Externa", "cor": "verde"})
        t.refresh_from_db()
        self.assertEqual((t.nome, t.cor), ("Externa", "verde"))
        self.assertContains(self.client.get(reverse("agenda_tags")), "Externa")
        self.client.post(reverse("agenda_tag_excluir", args=[t.pk]))
        self.assertFalse(TagAgenda.objects.filter(pk=t.pk).exists())

    def test_nome_duplicado_e_cor_fora_da_paleta_sao_recusados(self):
        r = self.client.post(reverse("agenda_tag_nova"), {"nome": "pessoal", "cor": "azul"})
        self.assertContains(r, "Já existe uma tag com este nome")
        r = self.client.post(reverse("agenda_tag_nova"), {"nome": "Nova", "cor": "#ff0000"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(TagAgenda.objects.filter(nome="Nova").exists())

    def test_tag_padrao_pode_editar_mas_nao_excluir(self):
        self.client.post(reverse("agenda_tag_editar", args=[self.tag.pk]), {"nome": "Particular", "cor": "roxo"})
        self.tag.refresh_from_db()
        self.assertEqual((self.tag.nome, self.tag.codigo), ("Particular", "pessoal"))
        r = self.client.post(reverse("agenda_tag_excluir", args=[self.tag.pk]), follow=True)
        self.assertContains(r, "não excluídas")
        self.assertTrue(TagAgenda.objects.filter(pk=self.tag.pk).exists())

    def test_excluir_avisa_quando_em_uso_e_nao_apaga_o_evento(self):
        t = TagAgenda.objects.create(nome="Temporária", cor="azul")
        e = self.criar_evento()
        e.tags.add(t)
        self.assertContains(self.client.get(reverse("agenda_tag_excluir", args=[t.pk])), "está em uso em 1 evento")
        self.client.post(reverse("agenda_tag_excluir", args=[t.pk]))
        self.assertTrue(EventoAgenda.objects.filter(pk=e.pk).exists())

    def test_legenda_mostra_nome_junto_da_cor(self):
        pagina = self.client.get(reverse("agenda_calendario"))
        self.assertContains(pagina, 'class="tag tag--cinza tag-botao"')
        self.assertContains(pagina, ">Pessoal</button>")


class CompromissoTest(BaseCompromissoTest):
    def salvar(self, **extra):
        return self.client.post(reverse("agenda_compromisso_salvar"), self.dados(**extra))

    def test_cria_com_horario_no_fuso_de_sao_paulo_e_varias_tags(self):
        outra = TagAgenda.objects.get(codigo="cobranca")
        r = self.salvar(tags=[self.tag.pk, outra.pk])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["ok"])
        e = EventoAgenda.objects.get()
        self.assertEqual(timezone.localtime(e.inicio).strftime("%H:%M"), "10:00")
        self.assertEqual(e.tags.count(), 2)
        self.assertEqual(e.criado_por, self.admin)

    def test_dia_inteiro_guarda_meia_noite_ate_o_dia_seguinte_ao_ultimo(self):
        self.salvar(dia_inteiro="on", hora_inicio="", hora_fim="", data_fim="2030-01-08")
        e = EventoAgenda.objects.get()
        self.assertTrue(e.dia_inteiro)
        self.assertEqual((timezone.localtime(e.inicio).date(), timezone.localtime(e.fim).date()), (date(2030, 1, 7), date(2030, 1, 9)))
        ev = eventos(self.lista())[0]
        self.assertEqual((ev["start"], ev["end"], ev["allDay"]), ("2030-01-07", "2030-01-09", True))

    def test_validacoes(self):
        for extra, trecho in ((dict(titulo=""), "titulo"), (dict(hora_fim="09:00"), "hora_fim"), (dict(hora_inicio=""), ""),
                              (dict(placa="12"), "placa"), (dict(situacao="xx"), "situacao")):
            r = self.salvar(**extra)
            self.assertEqual(r.status_code, 400, extra)
            self.assertFalse(r.json()["ok"])
        self.assertFalse(EventoAgenda.objects.exists())

    def test_edita_pelo_pk_e_normaliza_placa(self):
        e = self.criar_evento()
        r = self.salvar(pk=e.pk, titulo="Novo título", placa="abc-1d23", situacao="cancelado")
        self.assertTrue(r.json()["ok"], r.content)
        e.refresh_from_db()
        self.assertEqual((e.titulo, e.placa, e.situacao), ("Novo título", "ABC1D23", "cancelado"))

    def test_cancelado_sai_riscado_no_calendario(self):
        self.criar_evento(situacao="cancelado")
        ev = eventos(self.lista())[0]
        self.assertIn("evento-cancelado", ev["classNames"])
        self.assertEqual(ev["extendedProps"]["situacao_texto"], "Cancelado")

    def test_conflito_so_avisa_e_salva(self):
        self.criar_evento(titulo="Outro")
        r = self.salvar(hora_inicio="10:30", hora_fim="11:30")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Outro", r.json()["aviso"])
        self.assertEqual(EventoAgenda.objects.count(), 2)
        sem = self.salvar(hora_inicio="11:30", hora_fim="12:30")            # só encosta: sem aviso
        self.assertEqual(sem.json()["aviso"], "")

    def test_cliente_e_placa_opcionais_e_autocompletar_so_traz_id_e_nome(self):
        self.salvar(cliente=self.cliente.pk, placa="ABC1D23")
        self.assertEqual(EventoAgenda.objects.get().cliente, self.cliente)
        achados = self.client.get(reverse("agenda_clientes"), {"q": self.cliente.nome[:3]}).json()
        self.assertEqual(set(achados[0]), {"id", "nome"})
        self.assertEqual(self.client.get(reverse("agenda_clientes"), {"q": "a"}).json(), [])

    def test_excluir(self):
        e = self.criar_evento()
        r = self.client.post(reverse("agenda_compromisso_excluir"), {"pk": e.pk})
        self.assertTrue(r.json()["ok"])
        self.assertFalse(EventoAgenda.objects.exists())
        self.assertEqual(self.client.get(reverse("agenda_compromisso_excluir")).status_code, 405)


class MoverTest(BaseCompromissoTest):
    def mover(self, e, **dados):
        return self.client.post(reverse("agenda_compromisso_mover"), {"pk": e.pk, "dia_inteiro": "false", **dados})

    def test_arrastar_muda_data_e_hora(self):
        e = self.criar_evento()
        r = self.mover(e, inicio="2030-01-08T14:00", fim="2030-01-08T15:30")
        self.assertTrue(r.json()["ok"])
        e.refresh_from_db()
        self.assertEqual(timezone.localtime(e.inicio).strftime("%d/%m %H:%M"), "08/01 14:00")
        self.assertEqual(e.fim - e.inicio, timedelta(minutes=90))

    def test_esticar_muda_a_duracao(self):
        e = self.criar_evento()
        self.mover(e, inicio="2030-01-07T10:00", fim="2030-01-07T12:00")
        e.refresh_from_db()
        self.assertEqual(e.fim - e.inicio, timedelta(hours=2))

    def test_trocar_para_dia_inteiro_e_valores_invalidos(self):
        e = self.criar_evento()
        self.assertTrue(self.mover(e, dia_inteiro="true", inicio="2030-01-09", fim="2030-01-10").json()["ok"])
        e.refresh_from_db()
        self.assertTrue(e.dia_inteiro)
        self.assertEqual(self.mover(e, inicio="lixo", fim="").status_code, 400)
        self.assertEqual(self.mover(e, inicio="2030-01-07T10:00", fim="2030-01-07T09:00").status_code, 400)

    def test_mover_avisa_conflito(self):
        self.criar_evento(titulo="Fixo")
        e = self.criar_evento(titulo="Móvel", inicio=self.momento(14), fim=self.momento(15))
        r = self.mover(e, inicio="2030-01-07T10:30", fim="2030-01-07T11:30")
        self.assertIn("Fixo", r.json()["aviso"])


class FiltroEBuscaTest(BaseCompromissoTest):
    def test_filtro_por_tag_e_busca(self):
        cobranca = TagAgenda.objects.get(codigo="cobranca")
        a = self.criar_evento(titulo="Cobrar fulano", local="Banco")
        a.tags.add(cobranca)
        b = self.criar_evento(titulo="Almoço", inicio=self.momento(12), fim=self.momento(13))
        b.tags.add(self.tag)
        titulos = lambda **p: sorted(e["title"] for e in eventos(self.lista(**p)) if e["extendedProps"]["tipo"] == "livre")
        self.assertEqual(titulos(), ["Almoço", "Cobrar fulano"])
        self.assertEqual(titulos(tags=str(cobranca.pk)), ["Cobrar fulano"])
        self.assertEqual(titulos(tags=f"{cobranca.pk},{self.tag.pk}"), ["Almoço", "Cobrar fulano"])
        self.assertEqual(titulos(tags=""), [])
        self.assertEqual(titulos(q="banco"), ["Cobrar fulano"])
        self.assertEqual(titulos(q="almo"), ["Almoço"])

    def test_evento_traz_nome_e_cor_da_tag_e_classe(self):
        e = self.criar_evento()
        e.tags.add(self.tag)
        ev = eventos(self.lista())[0]
        self.assertEqual(ev["extendedProps"]["tags"][0]["nome"], "Pessoal")
        self.assertIn("evento-tag-cinza", ev["classNames"])

    def test_periodo_fora_nao_traz_evento(self):
        self.criar_evento()
        self.assertEqual(eventos(self.lista(start="2031-01-01T00:00:00-03:00", end="2031-02-01T00:00:00-03:00")), [])


class AutomaticosTest(BaseCompromissoTest):
    def tipos(self, **p):
        return {e["id"]: e for e in eventos(self.lista(**p)) if e["extendedProps"]["tipo"] != "livre"}

    def test_regravacao_vip_turma_agendamento_e_cobranca_somente_leitura(self):
        from cadastros.models import Turma
        from regravacoes.models import RegistroRegravacao
        from vip_preparacao.models import RegistroVip
        from financeiro.models import Despesa, CategoriaDespesa
        rg = RegistroRegravacao.objects.create(cliente=self.cliente, placa="REG1A23", data_agendada=self.dia, criado_por=self.admin,
                                               marca="Fiat", modelo="Uno", numero_motor="X1", servico_motor=True, valor=100)
        vip = RegistroVip.objects.create(cliente=self.cliente, placa="VIP1A23", data_preparacao=self.dia, data_vip=self.dia + timedelta(days=1),
                                         data_devolucao=self.dia + timedelta(days=2), previsao_pagamento=self.dia + timedelta(days=3))
        turma = Turma.objects.create(nome="Turma A", data_inicio=self.dia, data_termino=self.dia + timedelta(days=1))
        ag = self.agendar()
        evs = self.tipos()
        self.assertIn(f"rg-{rg.pk}", evs)
        self.assertEqual({k for k in evs if str(k).startswith("vp-")}, {f"vp-{vip.pk}-{c}" for c in ("data_preparacao", "data_vip", "data_devolucao")})
        self.assertIn(f"vc-{vip.pk}", evs)
        self.assertEqual(len([k for k in evs if str(k).startswith("tu-")]), 2)
        self.assertIn(ag.pk, evs)
        for ev in evs.values():
            self.assertFalse(ev["extendedProps"]["editavel"])
            self.assertNotIn("editable", ev)
        self.assertEqual(evs[f"rg-{rg.pk}"]["extendedProps"]["tags"][0]["nome"], "Regravação")
        self.assertEqual(evs[f"vc-{vip.pk}"]["extendedProps"]["tags"][0]["nome"], "Cobrança")
        self.assertTrue(evs[f"rg-{rg.pk}"]["url"].startswith("/"))

    def test_turma_longa_mostra_so_inicio_e_termino_e_curta_mostra_cada_dia(self):
        from cadastros.models import Turma
        Turma.objects.create(nome="Longa", data_inicio=self.dia, data_termino=self.dia + timedelta(days=20))
        Turma.objects.create(nome="Curta", data_inicio=self.dia, data_termino=self.dia + timedelta(days=2), datas_curso="")
        Turma.objects.create(nome="Datas", data_inicio=self.dia, data_termino=self.dia + timedelta(days=30), datas_curso="08/01/2030, 09/01/2030")
        titulos = sorted(e["title"].split(" ·")[0] for e in self.tipos().values() if str(e["id"]).startswith("tu-"))
        self.assertEqual(titulos, ["Curso: Curta"] * 3 + ["Curso: Datas"] * 2 + ["Início da turma: Longa", "Término da turma: Longa"])

    def test_automatico_nao_e_alteravel_pelo_endpoint_de_compromissos(self):
        r = self.client.post(reverse("agenda_compromisso_mover"), {"pk": 99999, "dia_inteiro": "false", "inicio": "2030-01-01T10:00"})
        self.assertEqual(r.status_code, 404)

    def test_despesa_a_pagar_vira_cobranca_e_paga_some(self):
        from financeiro.models import CategoriaDespesa, Despesa
        cat = CategoriaDespesa.objects.first() or CategoriaDespesa.objects.create(nome="Teste")
        d = Despesa.objects.create(descricao="Aluguel", valor=10, vencimento=self.dia, categoria=cat, criado_por=self.admin)
        self.assertIn(f"ds-{d.pk}", self.tipos())
        Despesa.objects.filter(pk=d.pk).update(data_pagamento=self.dia)
        self.assertNotIn(f"ds-{d.pk}", self.tipos())

    def test_filtro_cobranca_liga_as_previsoes(self):
        from vip_preparacao.models import RegistroVip
        RegistroVip.objects.create(cliente=self.cliente, placa="VIP1A23", data_preparacao=self.dia, previsao_pagamento=self.dia)
        cobranca = TagAgenda.objects.get(codigo="cobranca")
        evs = self.tipos(tags=str(cobranca.pk))
        self.assertTrue(evs and all(e["extendedProps"]["tags"][0]["nome"] == "Cobrança" for e in evs.values()))


class PdfTest(BaseCompromissoTest):
    def test_pdf_do_dia_sem_dados_sensiveis_e_sem_cache(self):
        e = self.criar_evento(titulo="Reunião", cliente=self.cliente, placa="ABC1D23", observacao="segredo")
        e.tags.add(self.tag)
        r = self.client.get(reverse("agenda_pdf"), {"dia": "2030-01-07"})
        self.assertEqual((r.status_code, r["Cache-Control"], r["Content-Type"]), (200, "private, no-store", "application/pdf"))
        texto = " ".join(p.extract_text() for p in PdfReader(BytesIO(r.content)).pages)
        self.assertIn("Reunião", texto)
        self.assertIn("Pessoal", texto)
        self.assertIn("10:00", texto)
        for sensivel in ("ABC1D23", "segredo", self.cliente.nome):
            self.assertNotIn(sensivel, texto)

    def test_pdf_da_semana_e_vazio(self):
        self.assertEqual(self.client.get(reverse("agenda_pdf"), {"modo": "semana", "dia": "2030-01-09"}).status_code, 200)


class PermissaoTest(BaseCompromissoTest):
    URLS = ["agenda_compromisso_salvar", "agenda_compromisso_mover", "agenda_compromisso_excluir"]

    def test_funcionario_nao_acessa_nada_da_agenda_nova(self):
        from contas import permissoes
        self.client.force_login(self.func)
        with override_settings(ACESSO_POR_PERFIL=permissoes.ACESSO_POR_PERFIL):       # mapa real: o módulo está oculto
            for nome in self.URLS:
                self.assertEqual(self.client.post(reverse(nome), {"pk": 1}).status_code, 403, nome)
            for nome in ("agenda_tags", "agenda_pdf", "agenda_clientes", "agenda_eventos", "agenda_tag_nova"):
                self.assertEqual(self.client.get(reverse(nome)).status_code, 403, nome)

    def test_sem_login_vai_para_o_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("agenda_eventos")).status_code, 302)
        for nome in self.URLS:                       # endpoints JSON: recusam (403) em vez de redirecionar
            self.assertIn(self.client.post(reverse(nome), self.dados()).status_code, (302, 403))
        self.assertFalse(EventoAgenda.objects.exists())

    def test_permissao_fina_barra_mesmo_com_acesso_ao_modulo(self):
        from django.contrib.auth.models import Permission
        from django.test import override_settings
        from contas.permissoes import FUNCIONARIO
        self.func.user_permissions.clear()
        with override_settings(ACESSO_POR_PERFIL={"Administrador": "todos", FUNCIONARIO: ("agenda",)}):
            self.client.force_login(self.func)
            ev = self.criar_evento()
            # o Funcionário do grupo pode ver/criar/editar compromissos, mas não excluir nem mexer em tags
            self.assertEqual(self.client.post(reverse("agenda_compromisso_excluir"), {"pk": ev.pk}).status_code, 403)
            self.assertEqual(self.client.get(reverse("agenda_tag_nova")).status_code, 403)
            self.assertEqual(self.client.post(reverse("agenda_compromisso_salvar"), self.dados()).status_code, 200)

    def test_tela_so_mostra_botoes_permitidos(self):
        pagina = self.client.get(reverse("agenda_calendario"))
        self.assertContains(pagina, "Novo compromisso")
        self.assertContains(pagina, "PDF do dia")
        self.assertContains(pagina, 'data-pode-excluir="1"')
