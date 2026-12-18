"""
Relatórios em PDF de Consultas, Vistoria Cautelar, Vip/Preparação e Regravações.

É o MESMO mecanismo do Financeiro (janela, seleção, PDF, limite, auditoria): cada aba aqui é só a descrição das colunas
e dos blocos e a função que monta a seção. Os registros vêm da MESMA consulta da tela (`filtros.filtrar` de cada módulo),
então os totais do PDF são os da tela. Por padrão nenhum relatório traz proprietário, chassi, CPF/CNPJ, telefone nem
endereço: chassi e proprietário só entram se a pessoa marcar a coluna na janela (e a emissão fica anotada na auditoria).
"""
from collections import OrderedDict

from django.db.models import DecimalField, ExpressionWrapper, F, Sum

from regravacoes import filtros as filtros_regravacao
from regravacoes.models import RegistroRegravacao
from servicos_rapidos import filtros as filtros_rapidos
from servicos_rapidos.modulos import MODULOS
from vip_preparacao import filtros as filtros_vip
from vip_preparacao.forms import FiltroVipForm

from .dinheiro import ZERO, reais
from .relatorios import (
    COL_VEICULO, Aba, Coluna, Secao, aviso_sem_veiculo, data_br, dados_veiculo, indicadores, placa_texto, por_grupo,
    selecionados, tabela, tabela_grupos,
)

PERMISSAO = "financeiro.ver_financeiro"      # só quem vê o Financeiro (o Administrador) gera relatórios

T = ("total", "Total geral")
RESUMO = ("resumo", "Resumo no início")
DETALHE = ("detalhe", "Detalhamento")


def _filtro(pedido, rotulo, valor):
    if valor:
        pedido.filtros_texto.append(f"{rotulo}: {valor}")


def _datas(pedido, rotulo, de, ate):
    if de or ate:
        pedido.periodo_texto = f"{rotulo + ': ' if rotulo else ''}{data_br(de) if de else 'início'} a {data_br(ate) if ate else 'hoje'}"
    else:
        pedido.periodo_texto = "Todas as datas"


def _busca(pedido, termo):
    if termo and not pedido.ocultar:       # o termo digitado pode ser um nome: com "ocultar nomes" não vai para o PDF
        pedido.filtros_texto.append(f"Busca: {termo}")


def _selecao(pedido, qs):
    if pedido.ids is not None:
        qs = selecionados(qs, pedido.ids.get("sel", []))
    return qs


def _resumo(pedido, itens, chave, valor, titulo="Situação do pagamento", cabecalho="Situação"):
    return tabela_grupos(pedido, titulo, cabecalho, por_grupo(itens, chave, valor))


def _total(pedido, itens, valor):
    total = sum((valor(i) for i in itens), ZERO)
    rotulo = "Total dos selecionados" if pedido.ids is not None else "Total dos itens listados"
    return indicadores(pedido, "Total geral", [("Registros", str(len(itens))), (rotulo, reais(total))])


def _ultimo_recebimento(a):
    validos = [r for r in a.recebimentos.all() if not r.estornado]
    return max(validos, key=lambda r: (r.data, r.pk)) if validos else None


# ---------- Consultas e Vistoria Cautelar ----------
COL_RAPIDOS = [
    Coluna("data", "Data", 2.1), *COL_VEICULO, Coluna("cliente", "Cliente", 3), Coluna("servico", "Serviço", 3),
    Coluna("valor", "Valor", 2, True), Coluna("situacao", "Situação do serviço", 2, padrao=False),
    Coluna("pagamento", "Pagamento", 2.2), Coluna("forma", "Forma de pagamento", 2.2),
    Coluna("recebido_em", "Recebido em", 2.1), Coluna("previsao", "Previsão", 2.1),
]


def _pagamento(a):
    if a.saldo > 0:
        return f"Parcial (falta {reais(a.saldo)})" if a.situacao_pagamento == "parcial" else "A Receber"
    return "Pago"


def _situacao_pagamento_simples(a):
    return "Parcial" if a.saldo > 0 and a.situacao_pagamento == "parcial" else ("A Receber" if a.saldo > 0 else "Pago")


def _secao_rapidos(slug):
    modulo = MODULOS[slug]

    def montar(pedido):
        form, qs = filtros_rapidos.filtrar(modulo, pedido.params)
        c = form.cleaned_data if form.is_valid() else {}
        _busca(pedido, c.get("q"))
        _filtro(pedido, "Pagamento", {"pago": "Pago", "a_receber": "A Receber"}.get(c.get("pagamento")))
        _filtro(pedido, "Situação", {"concluido": "Concluído", "andamento": "Em andamento"}.get(c.get("situacao")))
        _filtro(pedido, "Cliente", pedido.nome(c["cliente"].nome) if c.get("cliente") else "")
        _datas(pedido, "", c.get("de"), c.get("ate"))
        qs = _selecao(pedido, qs)
        pedido.contar(qs.count())
        itens = list(qs.prefetch_related("recebimentos"))
        el = []
        if pedido.quer("resumo"):
            el.append(_resumo(pedido, itens, _situacao_pagamento_simples, lambda a: a.valor_final))
        if pedido.quer("detalhe"):
            linhas = []
            for a in itens:
                r = _ultimo_recebimento(a)
                linhas.append({
                    "data": data_br(a.data_atendimento), **dados_veiculo(a), "cliente": pedido.nome(a.pessoa_nome),
                    "servico": a.tipo_servico.nome, "valor": reais(a.valor_final), "situacao": a.get_status_display(),
                    "pagamento": _pagamento(a), "forma": r.get_forma_display() if r else "—",
                    "recebido_em": data_br(r.data) if r else "—",
                    "previsao": data_br(a.previsao_pagamento) if a.saldo > 0 else "—"})
            el.append(tabela(pedido, "Detalhamento", COL_RAPIDOS, linhas, [
                ("Total", {"valor": reais(sum((a.valor_final for a in itens), ZERO))})], escolher=True))
            el += aviso_sem_veiculo(itens)
        if pedido.quer("total"):
            el.append(_total(pedido, itens, lambda a: a.valor_final))
        return Secao(modulo.titulo, el)
    return montar


def total_rapidos(modulo, params):
    """(quantidade, total) do filtro atual: o que a tela mostra acima da lista."""
    _, qs = filtros_rapidos.filtrar(modulo, params)
    r = qs.aggregate(t=Sum(ExpressionWrapper(F("valor_cobrado") - F("desconto"),
                                             output_field=DecimalField(max_digits=12, decimal_places=2))))
    return qs.count(), r["t"] or ZERO


# ---------- Vip/Preparação ----------
COL_VIP = [
    Coluna("placa", "Placa", 1.6), Coluna("marca", "Marca", 2), Coluna("modelo", "Modelo", 2.4),
    Coluna("cliente", "Cliente", 3.2), Coluna("servicos", "Serviço(s)", 3.6), Coluna("preparacao", "Preparação", 2.2),
    Coluna("vip", "VIP", 2.1), Coluna("devolucao", "Devolução", 2.2), Coluna("valor", "Valor", 2, True),
    Coluna("situacao", "Serviço", 1.9), Coluna("pagamento", "Pagamento", 1.8), Coluna("nota", "Nota fiscal", 1.8),
    Coluna("chassi", "Chassi", 3, padrao=False, sensivel=True),
]


def secao_vip(pedido):
    hoje = pedido.hoje
    form, qs, termo, status, etapa = filtros_vip.filtrar(pedido.params, hoje)
    c = form.cleaned_data if form.is_valid() else {}
    _busca(pedido, termo)
    _filtro(pedido, "Status", dict(filtros_vip.Status.choices).get(status, "Todos"))
    _filtro(pedido, "Pagamento", {"pago": "Pago", "a_receber": "A Receber"}.get(pedido.params.get("pagamento")))
    _filtro(pedido, "Etapa", dict(filtros_vip.Etapa.choices).get(etapa))
    _filtro(pedido, "Cliente", pedido.nome(c["cliente"].nome) if c.get("cliente") else "")
    _filtro(pedido, "Serviço", c["servico"].nome if c.get("servico") else "")
    campo = dict(FiltroVipForm.CAMPOS_DATA).get(c.get("campo_data") or "data_preparacao")
    _datas(pedido, campo, c.get("de"), c.get("ate"))
    qs = _selecao(pedido, qs)
    pedido.contar(qs.count())
    itens = list(qs)
    el = []
    if pedido.quer("resumo"):
        el.append(_resumo(pedido, itens, lambda r: r.pagamento_texto, lambda r: r.valor))
        el.append(_resumo(pedido, itens, lambda r: r.get_status_display(), lambda r: r.valor,
                          "Situação do serviço", "Situação"))
    if pedido.quer("detalhe"):
        el.append(tabela(pedido, "Detalhamento", COL_VIP, [{
            "placa": placa_texto(r.placa), "marca": r.marca or "—", "modelo": r.modelo or "—",
            "cliente": pedido.nome(r.cliente.nome), "servicos": r.servicos_texto or "—",
            "preparacao": data_br(r.data_preparacao), "vip": data_br(r.data_vip), "devolucao": data_br(r.data_devolucao),
            "valor": reais(r.valor), "situacao": r.get_status_display(), "pagamento": r.pagamento_texto,
            "nota": r.nota_fiscal or "—", "chassi": r.chassi or "—"} for r in itens],
            [("Total", {"valor": reais(sum((r.valor for r in itens), ZERO))})], escolher=True))
    if pedido.quer("total"):
        el.append(_total(pedido, itens, lambda r: r.valor))
    return Secao("Vip/Preparação", el)


def total_vip(qs):
    r = qs.aggregate(t=Sum("valor"))
    return qs.count(), r["t"] or ZERO


# ---------- Regravações ----------
COL_REGRAVACAO = [
    Coluna("agendada", "Agendada", 2.3), Coluna("concluida", "Concluída", 2.3), *COL_VEICULO,
    Coluna("ano", "Ano/modelo", 2.3), Coluna("parceiro", "Parceiro (cidade)", 2.9), Coluna("cliente", "Cliente indicado", 2.9),
    Coluna("tecnico", "Técnico", 2.1), Coluna("servico", "Serviço", 1.8), Coluna("valor", "Valor", 2, True),
    Coluna("status", "Status", 2), Coluna("recebimento", "Pagamento", 2.5), Coluna("recebido_em", "Recebido em", 2.3),
    Coluna("forma", "Forma de pagamento", 2, padrao=False),
    Coluna("chassi", "Chassi", 3.6, padrao=False, sensivel=True),
    Coluna("proprietario", "Proprietário", 3, padrao=False, sensivel=True),
]


def secao_regravacoes(pedido):
    form, qs, termo = filtros_regravacao.filtrar(pedido.params)
    c = form.cleaned_data if form.is_valid() else {}
    g = pedido.params
    status_label = dict(filtros_regravacao.Status.choices)
    _busca(pedido, termo)
    _filtro(pedido, "Status", status_label.get(g.get("status")))
    _filtro(pedido, "Parceiro", c["parceiro"].nome if c.get("parceiro") else "")
    _filtro(pedido, "Técnico", c["tecnico"].nome if c.get("tecnico") else "")
    _filtro(pedido, "Serviço", {"motor": "Só motor", "chassi": "Só chassi", "ambos": "Motor e chassi"}.get(g.get("servico")))
    _filtro(pedido, "Pagamento", dict(filtros_regravacao.Situacao.choices).get(g.get("recebimento")))
    campo = dict(form.CAMPOS_DATA).get(c.get("campo_data") or "criado_em")
    _datas(pedido, campo, c.get("de"), c.get("ate"))
    qs = _selecao(pedido, qs)
    pedido.contar(qs.count())
    itens = list(qs)

    def valor(r):
        return r.valor or ZERO
    el = []
    if pedido.quer("resumo"):
        el.append(_resumo(pedido, itens, lambda r: r.get_recebimento_situacao_display(), valor, "Recebimento", "Situação"))
        el.append(_resumo(pedido, itens, lambda r: r.status_texto, valor, "Status da regravação", "Status"))
    if pedido.quer("detalhe"):
        formas = dict(RegistroRegravacao._meta.get_field("forma_pagamento").choices)
        el.append(tabela(pedido, "Detalhamento", COL_REGRAVACAO, [{
            "agendada": data_br(r.data_agendada), "concluida": data_br(r.data_concluida),
            "placa": placa_texto(r.placa), "marca": r.marca or "—", "modelo": r.modelo or "—", "ano": r.ano_modelo or "—",
            "parceiro": (f"{r.parceiro.nome} ({r.parceiro.cidade})" if r.parceiro.cidade else r.parceiro.nome) if r.parceiro_id else "—",
            "cliente": pedido.nome(r.cliente.nome), "tecnico": r.tecnico.nome if r.tecnico_id else "—",
            "servico": r.servicos_texto, "valor": reais(r.valor) if r.valor is not None else "—",
            "status": r.status_texto, "recebimento": r.get_recebimento_situacao_display(),
            "recebido_em": data_br(r.data_recebimento), "forma": formas.get(r.forma_pagamento, "—"),
            "chassi": r.chassi or "—", "proprietario": pedido.nome(r.nome_proprietario) if r.nome_proprietario else "—"}
            for r in itens], [("Total", {"valor": reais(sum((valor(r) for r in itens), ZERO))})], escolher=True))
    if pedido.quer("total"):
        el.append(_total(pedido, itens, valor))
    return Secao("Regravações", el)


def total_regravacoes(qs):
    r = qs.aggregate(t=Sum("valor"))
    return qs.count(), r["t"] or ZERO


# ---------- Catálogo ----------
BLOCOS = (RESUMO, DETALHE, T)
ABAS_MODULOS = OrderedDict((a.chave, a) for a in [
    Aba("consultas", "Consultas", _secao_rapidos("consultas"), "consultas_lista", BLOCOS, COL_RAPIDOS, True,
        permissao=PERMISSAO, ver="atendimentos.view_atendimento", rotulo="Gerar relatório", origem="Consultas"),
    Aba("vistoria_cautelar", "Vistoria Cautelar", _secao_rapidos("vistoria_cautelar"), "vistoria_cautelar_lista", BLOCOS,
        COL_RAPIDOS, True, permissao=PERMISSAO, ver="atendimentos.view_atendimento", rotulo="Gerar relatório",
        origem="Vistoria Cautelar"),
    Aba("vip", "Vip/Preparação", secao_vip, "vip_lista", BLOCOS, COL_VIP, True, permissao=PERMISSAO,
        ver="vip_preparacao.view_registrovip", rotulo="Gerar relatório", origem="Vip/Preparação"),
    Aba("regravacoes", "Regravações", secao_regravacoes, "regravacao_lista", BLOCOS, COL_REGRAVACAO, True,
        permissao=PERMISSAO, ver="regravacoes.view_registroregravacao", rotulo="Gerar relatório", origem="Regravações"),
])
