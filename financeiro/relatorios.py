"""
Relatórios em PDF do Financeiro: UM mecanismo para todas as abas e para o relatório geral.

Cada aba é uma `Aba` (colunas, blocos e a função que monta a seção). Os números vêm das MESMAS funções das telas
(financeiro/filtros.py, financeiro/services.py, dashboard/inicio.py, cadastros/cobranca.py): aqui só se escolhe o que
mostrar e se somam as linhas listadas. Nenhum relatório traz CPF, RG nem observações livres.
"""
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from django.db.models import Sum
from django.http import QueryDict
from django.utils import timezone

from dashboard import inicio, periodos
from servicos.models import TipoServico

from . import filtros, regras, repasse, services
from .dinheiro import ZERO, percentual, reais
from .models import ConfiguracaoRepasse, Despesa, FechamentoMes, FormaPagamento, Recebimento
from .relatorios_pdf import Aviso, Grafico, Secao, Tabela

LIMITE_LINHAS = 3000
LIMITE_MESES = 36


class ErroDeRelatorio(Exception):
    """Mensagem pronta para o usuário (limite, seleção vazia ou inválida)."""


@dataclass
class Pedido:
    params: QueryDict = field(default_factory=QueryDict)     # os filtros da tela
    ids: dict = None                                         # None = tudo do filtro; senão {"sel": [...], "sel_alunos": [...]}
    periodo: periodos.Periodo = None
    colunas: set = None                                      # None = todas
    blocos: set = None
    ocultar: bool = False
    geral: bool = False
    hoje: date = None
    linhas: int = 0
    sensivel: bool = False                                   # o PDF trouxe alguma coluna de dado pessoal
    filtros_texto: list = field(default_factory=list)
    periodo_texto: str = ""

    def __post_init__(self):
        self.hoje = self.hoje or timezone.localdate()

    def quer(self, bloco):
        return self.blocos is None or bloco in self.blocos

    def contar(self, n):
        self.linhas += n
        if self.linhas > LIMITE_LINHAS:
            raise ErroDeRelatorio(f"O relatório passaria de {LIMITE_LINHAS} linhas. Reduza o período ou os filtros.")

    def nome(self, texto):
        """Nome de cliente ou aluno; com "ocultar nomes", só as iniciais."""
        if not self.ocultar:
            return texto
        return " ".join(f"{p[0].upper()}." for p in texto.split() if p[0].isalpha() and len(p) > 2) or "—"


@dataclass(frozen=True)
class Coluna:
    chave: str
    titulo: str
    peso: float = 2
    direita: bool = False
    padrao: bool = True          # marcada por padrão na janela (e usada quando nada foi escolhido)
    sensivel: bool = False       # dado pessoal: só entra se a pessoa marcar na janela (nunca por padrão)


def tabela(pedido, titulo, colunas, linhas, totais=(), vazio="Nenhum registro.", escolher=False):
    """
    linhas: dicts {chave: texto}. totais: [(rótulo, {chave: texto})]. Com `escolher`, respeita as colunas marcadas
    (o total continua escrito mesmo que a coluna do valor tenha sido desmarcada).
    """
    padrao = [c for c in colunas if c.padrao]
    if not escolher:
        visiveis = list(colunas)
    elif pedido.colunas is None:
        visiveis = padrao
    else:
        visiveis = [c for c in colunas if c.chave in pedido.colunas] or padrao
    if any(c.sensivel for c in visiveis):
        pedido.sensivel = True
    chaves = [c.chave for c in visiveis]
    linhas_totais = []
    for rotulo, valores in totais:
        fora = [v for k, v in valores.items() if k not in chaves]
        linha = [valores.get(k, "") for k in chaves]
        livre = next((i for i, k in enumerate(chaves) if k not in valores), 0)
        linha[livre] = " ".join(x for x in (rotulo + (":" if fora else ""), " · ".join(fora), linha[livre]) if x)
        linhas_totais.append(linha)
    return Tabela(titulo, [(c.titulo, c.peso, c.direita) for c in visiveis],
                  [[l.get(k, "") for k in chaves] for l in linhas], linhas_totais, vazio,
                  tuple(i for i, l in enumerate(linhas) if l.get("_destaque")))


def placa_texto(placa):
    """Placa em maiúsculas: modelo antigo com hífen (ABC-1234), Mercosul sem (ABC1D23)."""
    p = (placa or "").upper().replace("-", "").replace(" ", "")
    if len(p) == 7 and p[:3].isalpha() and p[3:].isdigit():
        return f"{p[:3]}-{p[3:]}"
    return p or "—"


def dados_veiculo(a):
    """Placa, marca e modelo do veículo do atendimento (pelo vínculo existente); "—" quando não há (curso, aluno...)."""
    v = a.veiculo if a is not None and a.veiculo_id else None
    if v is None:
        return {"placa": "—", "marca": "—", "modelo": "—"}
    return {"placa": placa_texto(v.placa), "marca": v.marca or "—", "modelo": v.modelo or "—"}


COL_VEICULO = [Coluna("placa", "Placa", 2.2), Coluna("marca", "Marca", 2), Coluna("modelo", "Modelo", 2.4)]


def aviso_sem_veiculo(atendimentos):
    """Serviço de veículo sem veículo ligado (cadastro antigo): o PDF mostra "—" e avisa quantos são."""
    sem = sum(1 for a in atendimentos if not a.veiculo_id and a.tipo_servico.categoria != TipoServico.Categoria.CAPACITACAO)
    return [Aviso(f"{sem} linha(s) de serviço de veículo sem veículo cadastrado (placa, marca e modelo mostram “—”).")] if sem else []


def data_br(d):
    return f"{d:%d/%m/%Y}" if d else "—"


def meses_entre(inicio_, fim):
    mes, lista = inicio_.replace(day=1), []
    while mes <= fim:
        lista.append(mes)
        mes = periodos.primeiro_dia_meses_atras(mes, -1)
        if len(lista) > LIMITE_MESES:
            raise ErroDeRelatorio(f"O período passa de {LIMITE_MESES} meses. Escolha um intervalo menor.")
    return lista


def aviso_meses_fechados(datas):
    fechados = regras.meses_fechados()
    achados = sorted({d.replace(day=1) for d in datas if d} & fechados)
    return [Aviso("Mês fechado: " + ", ".join(f"{m:%m/%Y}" for m in achados) + ".")] if achados else []


def anotar_filtros(pedido, form, ignorar=("ordem",)):
    """Escreve em texto os filtros aplicados na tela."""
    dados = getattr(form, "cleaned_data", {})
    for nome, campo in form.fields.items():
        valor = dados.get(nome)
        if not valor or nome in ignorar:
            continue
        rotulo = {"q": "Busca", "cliente": "Cliente", "de": "De", "ate": "Até", "faixa": "Faixa", "categoria": "Categoria",
                  "forma": "Forma", "situacao": "Situação", "atrasados": "Só atrasados"}.get(nome, nome)
        if nome == "q":
            if pedido.ocultar:
                continue
            texto = valor
        elif nome == "cliente":
            texto = pedido.nome(valor.nome)
        elif isinstance(valor, date):
            texto = data_br(valor)
        elif isinstance(valor, bool):
            texto = "sim"
        elif hasattr(campo, "choices") and not hasattr(campo, "queryset"):
            texto = dict(campo.choices).get(valor, valor)
        else:
            texto = str(valor)
        pedido.filtros_texto.append(f"{rotulo}: {texto}")


def periodo_das_datas(pedido, dados, rotulo="Todas as datas"):
    de, ate = dados.get("de"), dados.get("ate")
    if de or ate:
        pedido.periodo_texto = f"{data_br(de) if de else 'início'} a {data_br(ate) if ate else 'hoje'}"
    else:
        pedido.periodo_texto = rotulo


def selecionados(qs, ids, campo="pk"):
    """Só os registros escolhidos, todos obrigatoriamente dentro da lista filtrada (ID inexistente ou de outro tipo barra)."""
    achados = qs.filter(**{f"{campo}__in": ids})
    encontrados = set(achados.values_list(campo, flat=True))
    if encontrados != set(ids):
        raise ErroDeRelatorio("A seleção tem itens que não existem nesta lista. Atualize a página e selecione de novo.")
    return achados


def por_grupo(itens, chave, valor):
    """[(grupo, quantidade, total)] na ordem de aparição."""
    grupos = OrderedDict()
    for item in itens:
        quantidade, total = grupos.get(chave(item), (0, ZERO))
        grupos[chave(item)] = (quantidade + 1, total + valor(item))
    return [(k, q, t) for k, (q, t) in grupos.items()]


COL_GRUPO = [Coluna("grupo", "Grupo", 6), Coluna("qtd", "Quantidade", 2, True), Coluna("valor", "Total", 2.5, True)]


def tabela_grupos(pedido, titulo, cabecalho, grupos):
    colunas = [Coluna("grupo", cabecalho, 6), *COL_GRUPO[1:]]
    return tabela(pedido, titulo, colunas, [{"grupo": g, "qtd": str(q), "valor": reais(t)} for g, q, t in grupos])


def indicadores(pedido, titulo, pares):
    return tabela(pedido, titulo, [Coluna("i", "Indicador", 6), Coluna("v", "Valor", 3, True)],
                  [{"i": i, "v": v} for i, v in pares])


COL_LUCRO = [Coluna("nome", "Serviço", 6), Coluna("receita", "Faturamento", 2.4, True),
             Coluna("despesas", "Despesas diretas", 2.4, True), Coluna("lucro", "Lucro", 2.4, True), Coluna("margem", "Margem", 1.4, True)]


def tabela_lucro(pedido, linhas):
    pedido.contar(len(linhas))
    return tabela(pedido, "Lucro por serviço (competência)", COL_LUCRO, [
        {"nome": l["nome"], "receita": reais(l["receita"]), "despesas": reais(l["despesas"]), "lucro": reais(l["lucro"]),
         "margem": percentual(l["margem"])} for l in linhas], vazio="Sem serviços concluídos nem despesas diretas.")


# ---------- Seções ----------
def secao_resumo(pedido):
    periodo = pedido.periodo
    p = services.painel(periodo, pedido.hoje)
    el = []
    pedido.periodo_texto = f"{data_br(periodo.inicio)} a {data_br(periodo.fim)}"
    if pedido.quer("caixa"):
        el.append(indicadores(pedido, "Dinheiro no período (caixa)", [
            ("Recebido (receita da VAP)", reais(p["recebido"])), ("Despesas pagas", reais(p["pago"])),
            ("Resultado", reais(p["resultado"])), ("Margem", percentual(p["margem"])),
            ("Parte de terceiros (fora da receita)", reais(p["terceiros"]))]))
    if pedido.quer("contas"):
        el.append(indicadores(pedido, f"Contas e previsão (posição em {data_br(pedido.hoje)})", [
            ("A receber", reais(p["a_receber"])), ("A receber atrasado", reais(p["a_receber_atrasado"])),
            ("A pagar", reais(p["a_pagar"])), ("A pagar vencido", reais(p["a_pagar_vencido"])),
            ("Repasses a pagar", reais(p["a_repassar"])), ("Saldo previsto em 30 dias", reais(p["saldo_previsto"]))]))
    if pedido.quer("repasse"):
        r = p["repasse_servicos"]
        el.append(indicadores(pedido, "Repasse Serviços (pequenos reparos)", [
            ("VAP recebido no período", reais(r["vap_recebido"])), ("VAP a receber", reais(r["vap_a_receber"])),
            ("Repasse a pagar", reais(r["repasse_pendente"])), ("Repasse previsto (ainda não pago pelo cliente)", reais(r["repasse_previsto"])),
            ("Repassado no período", reais(r["repassado_periodo"])), ("Repassado no total", reais(r["repassado_total"]))]))
    if pedido.quer("conciliacao"):
        c = p["conciliacao"]
        el.append(indicadores(pedido, "Faturamento × dinheiro recebido", [
            ("Faturamento", reais(c["faturamento"])), ("Recebido", reais(c["recebido"])), ("Diferença", reais(c["diferenca"]))]))
    if pedido.quer("lucro"):
        el.append(tabela_lucro(pedido, p["margem_servico"]))
        el.append(Aviso(f"Despesas gerais do período (não distribuídas): {reais(p['despesas_gerais'])}."))
    if pedido.quer("grafico"):
        s = p["serie"]
        el.append(Grafico("Recebimentos × despesas pagas (últimos 12 meses)", [f"{m:%m/%y}" for m in s["meses"]],
                          [("Recebimentos", s["entradas"], "#2E8B57"), ("Despesas pagas", s["saidas"], "#B5443C")]))
    el += aviso_meses_fechados(meses_entre(periodo.inicio, periodo.fim))
    return Secao("Resumo", el)


COL_RECEBER = [Coluna("data", "Data", 2.1), Coluna("cliente", "Cliente", 3.4), *COL_VEICULO, Coluna("servico", "Serviço", 3.4),
               Coluna("valor", "Saldo", 2, True), Coluna("dias", "Dias em aberto", 1.5, True), Coluna("atraso", "Atraso", 1.6)]


def secao_receber(pedido):
    form, base, qs = filtros.receber(pedido.params, pedido.hoje)
    anotar_filtros(pedido, form)
    periodo_das_datas(pedido, form.cleaned_data if form.is_bound else {})
    if pedido.ids is not None:
        qs = selecionados(qs, pedido.ids.get("sel", []))
    pedido.contar(qs.count())
    itens = list(qs.select_related("veiculo"))
    total = sum((a.saldo for a in itens), ZERO)
    el = []
    if pedido.quer("faixas") and pedido.ids is None:
        faixas = services.faixas_a_receber(base, pedido.hoje)
        el.append(tabela(pedido, "Totais por faixa de atraso",
                         [Coluna("grupo", "Faixa", 6), *COL_GRUPO[1:]],
                         [{"grupo": f["rotulo"], "qtd": str(f["quantidade"]), "valor": reais(f["valor"])} for f in faixas],
                         [("Total a receber", {"valor": reais(sum((f["valor"] for f in faixas), ZERO))})]))
    if pedido.quer("detalhe"):
        el.append(tabela(pedido, "Detalhamento", COL_RECEBER, [
            {"data": data_br(a.data_atendimento), "cliente": pedido.nome(a.pessoa_nome), "servico": a.tipo_servico.nome,
             "valor": reais(a.saldo), "dias": str(a.dias_de_atraso), **dados_veiculo(a),
             "atraso": "Atrasado" if a.data_atendimento < pedido.hoje else "A vencer"} for a in itens], escolher=True))
        el += aviso_sem_veiculo(itens)
    if pedido.quer("por_cliente"):
        grupos = por_grupo(itens, lambda a: (a.cliente_id, a.aluno_id if not a.cliente_id else None, a.pessoa_nome),
                           lambda a: a.saldo)
        el.append(tabela_grupos(pedido, "Total por cliente", "Cliente", [(pedido.nome(k[2]), q, t) for k, q, t in grupos]))
    if pedido.quer("total"):
        el.append(indicadores(pedido, "Total geral", [
            ("Total dos selecionados" if pedido.ids is not None else "Total dos itens listados", reais(total))]))
    el += aviso_meses_fechados(a.data_atendimento for a in itens)
    return Secao("A receber", el, f"Posição em {data_br(pedido.hoje)}.")


COL_DEVEDORES = [Coluna("cliente", "Cliente ou aluno", 3.4), *COL_VEICULO, Coluna("servico", "Serviço ou curso", 3.4), Coluna("data", "Data", 2.1),
                 Coluna("valor", "Valor", 2, True), Coluna("dias", "Dias em aberto", 1.5, True), Coluna("atraso", "Atraso", 1.6)]


def secao_devedores(pedido):
    from cadastros import cobranca
    form, qs = filtros.devedores(pedido.params, pedido.hoje)
    anotar_filtros(pedido, form)
    periodo_das_datas(pedido, form.cleaned_data if form.is_bound else {})
    alunos = cobranca.linhas_de_devedores(pedido.hoje)
    if pedido.ids is not None:
        qs = selecionados(qs, pedido.ids.get("sel", []), "cliente_id")
        escolhidos = set(pedido.ids.get("sel_alunos", []))
        alunos = [l for l in alunos if l["aluno"].pk in escolhidos]
        if len(alunos) != len(escolhidos):
            raise ErroDeRelatorio("A seleção tem alunos que não estão devendo. Atualize a página e selecione de novo.")
    pedido.contar(qs.count() + len(alunos))
    clientes = inicio.preparar(list(qs), pedido.hoje)
    total = inicio.total_devido(clientes)
    mostrar_alunos = pedido.quer("alunos") and (pedido.ids is None or alunos)
    el = []
    if pedido.quer("clientes") and (pedido.ids is None or clientes):
        el.append(tabela(pedido, "Resumo por cliente", [
            Coluna("cliente", "Cliente", 4), Coluna("qtd", "Serviços", 1.4, True), Coluna("antigo", "Mais antigo", 2),
            Coluna("previsao", "Previsão", 1.8), Coluna("valor", "Total devido", 2, True), Coluna("atraso", "Situação", 1.6)], [
            {"cliente": pedido.nome(d["cliente__nome"]), "qtd": str(d["quantidade"]), "antigo": data_br(d["mais_antigo"]),
             "previsao": data_br(d["previsao"]), "valor": reais(d["total"]), "atraso": "Atrasado" if d["atrasado"] else "Em dia"}
            for d in clientes], [("Total devido", {"valor": reais(total)})], vazio="Nenhum cliente devendo."))
    if pedido.quer("detalhe") and (pedido.ids is None or clientes):
        pedido.contar(sum(len(d["servicos"]) for d in clientes))
        linhas = []
        for d in clientes:
            for a in d["servicos"]:
                linhas.append({"cliente": pedido.nome(d["cliente__nome"]), "servico": a.tipo_servico.nome,
                               "data": data_br(a.concluido_em), "valor": reais(a.saldo), "dias": str(a.dias_de_atraso), **dados_veiculo(a),
                               "atraso": "Atrasado" if a.atrasado else "Em dia"})
            if pedido.quer("subtotais") and d["servicos"]:
                linhas.append({"cliente": pedido.nome(d["cliente__nome"]), "servico": "Subtotal", "valor": reais(d["total"]), "_destaque": True})
        el.append(tabela(pedido, "Serviços concluídos e não pagos", COL_DEVEDORES, linhas, escolher=True,
                         vazio="Nenhum cliente devendo."))
        el += aviso_sem_veiculo(a for d in clientes for a in d["servicos"])
    total_alunos = cobranca.total_devido(alunos)
    if mostrar_alunos:
        el.append(tabela(pedido, "Alunos devendo curso", COL_DEVEDORES, [
            {"cliente": pedido.nome(l["aluno"].nome), "servico": l["aluno"].curso.nome if l["aluno"].curso_id else "—",
             "data": data_br(l["aluno"].data_cadastro), "valor": reais(l["valor"]), "dias": str(l["dias"]),
             "atraso": "Atrasado" if l["atrasado"] else "A Receber", "placa": "—", "marca": "—", "modelo": "—"} for l in alunos],
            [("Total devido em cursos", {"valor": reais(total_alunos)})], vazio="Nenhum aluno devendo curso.", escolher=True))
    if pedido.quer("total"):
        rotulo = " (selecionados)" if pedido.ids is not None else ""
        pares = [("Total devido por clientes" + rotulo, reais(total))]
        if mostrar_alunos:
            pares.append(("Total devido em cursos" + rotulo, reais(total_alunos)))
        el.append(indicadores(pedido, "Total geral", pares))
    return Secao("Devedores", el, f"Posição em {data_br(pedido.hoje)}.")


COL_PAGAR = [Coluna("data", "Vencimento", 1.6), Coluna("fornecedor", "Fornecedor", 3), Coluna("descricao", "Descrição", 4),
             Coluna("categoria", "Categoria", 2.6), Coluna("valor", "Valor", 2, True), Coluna("situacao", "Situação", 1.6)]


def secao_pagar(pedido):
    form, base, qs = filtros.pagar(pedido.params, pedido.hoje)
    anotar_filtros(pedido, form)
    pedido.periodo_texto = "Todas as datas"
    if pedido.ids is not None:
        qs = selecionados(qs, pedido.ids.get("sel", []))
    pedido.contar(qs.count())
    itens = list(qs)
    el = []
    if pedido.quer("faixas") and pedido.ids is None:
        faixas = services.faixas_a_pagar(base, pedido.hoje)
        el.append(tabela(pedido, "Totais por vencimento", [Coluna("grupo", "Faixa", 6), *COL_GRUPO[1:]],
                         [{"grupo": f["rotulo"], "qtd": str(f["quantidade"]), "valor": reais(f["valor"])} for f in faixas],
                         [("Total a pagar", {"valor": reais(sum((f["valor"] for f in faixas), ZERO))})]))
    if pedido.quer("detalhe"):
        el.append(tabela(pedido, "Detalhamento", COL_PAGAR, [
            {"data": data_br(d.vencimento), "fornecedor": d.fornecedor or "—", "descricao": d.descricao,
             "categoria": d.categoria.nome, "valor": reais(d.valor), "situacao": d.situacao_texto} for d in itens], escolher=True))
    if pedido.quer("por_categoria"):
        el.append(tabela_grupos(pedido, "Total por categoria", "Categoria",
                                por_grupo(itens, lambda d: d.categoria.nome, lambda d: d.valor)))
    if pedido.quer("total"):
        el.append(indicadores(pedido, "Total geral", [
            ("Total dos selecionados" if pedido.ids is not None else "Total dos itens listados",
             reais(sum((d.valor for d in itens), ZERO)))]))
    el += aviso_meses_fechados(d.vencimento for d in itens)
    return Secao("A pagar", el, f"Posição em {data_br(pedido.hoje)}.")


COL_REPASSES = [Coluna("data", "Recebido em", 2.1), *COL_VEICULO, Coluna("servico", "Serviço", 3.4),
                Coluna("recebido", "Valor recebido", 2, True), Coluna("vap", "VAP", 1.8, True),
                Coluna("valor", "A repassar", 1.8, True), Coluna("situacao", "Situação", 2.6)]


def secao_repasses(pedido):
    params = pedido.params
    if pedido.geral:
        params = QueryDict("situacao=a_repassar")
    form, situacao, qs = filtros.repasses(params)
    if not pedido.geral:
        pedido.filtros_texto.append("Situação: " + dict(form.fields["situacao"].choices)[situacao])
    termo = (getattr(form, "cleaned_data", {}).get("q") or "").strip()
    if termo and not pedido.ocultar:
        pedido.filtros_texto.append(f"Busca: {termo}")
    pedido.periodo_texto = "Todas as datas"
    if pedido.ids is not None:
        qs = selecionados(qs, pedido.ids.get("sel", []))
    pedido.contar(qs.count())
    itens = list(qs)
    empresa = ConfiguracaoRepasse.obter().empresa_nome
    el = []
    if pedido.quer("resumo") and pedido.ids is None:
        mes = repasse.parcelas_validas().filter(repassado_em__year=pedido.hoje.year, repassado_em__month=pedido.hoje.month)
        el.append(indicadores(pedido, "Situação dos repasses" + (f" · {empresa}" if empresa else ""), [
            ("A repassar", reais(repasse.total_a_repassar())),
            ("Repassado neste mês", reais(mes.aggregate(t=Sum("valor_repasse"))["t"] or ZERO))]))
    totais = {"recebido": reais(sum((p.recebimento.valor for p in itens), ZERO)),
              "vap": reais(sum((p.valor_vap for p in itens), ZERO)),
              "valor": reais(sum((p.valor_repasse for p in itens), ZERO))}
    if pedido.quer("detalhe"):
        linhas = []
        for p in itens:
            a = p.recebimento.atendimento
            linhas.append({
                "data": data_br(p.recebimento.data), **dados_veiculo(a),
                "servico": a.tipo_servico.nome, "recebido": reais(p.recebimento.valor), "vap": reais(p.valor_vap),
                "valor": reais(p.valor_repasse),
                "situacao": f"Repassado em {data_br(p.repassado_em)}" if p.repassado_em else "A repassar"})
        el.append(tabela(pedido, "Detalhamento", COL_REPASSES, linhas, escolher=True))
        el += aviso_sem_veiculo([p.recebimento.atendimento for p in itens])
    if pedido.quer("total"):
        el.append(indicadores(pedido, "Totais dos itens " + ("selecionados" if pedido.ids is not None else "listados"), [
            ("Valor recebido", totais["recebido"]), ("Parte da VAP", totais["vap"]), ("Parte a repassar", totais["valor"])]))
    el += aviso_meses_fechados(p.recebimento.data for p in itens)
    return Secao("Repasses", el, f"Posição em {data_br(pedido.hoje)}.")


def secao_fluxo(pedido):
    periodo = pedido.periodo
    if pedido.geral:
        agrupar = "mes" if periodo.dias > 62 else "dia"
    else:
        agrupar = "mes" if pedido.params.get("agrupar") == "mes" else "dia"
    meses_entre(periodo.inicio, periodo.fim)
    fluxo = services.fluxo_de_caixa(periodo, agrupar)
    pedido.periodo_texto = f"{data_br(periodo.inicio)} a {data_br(periodo.fim)}"
    pedido.contar(len(fluxo["linhas"]))
    formato = "%m/%Y" if agrupar == "mes" else "%d/%m/%Y"
    el = []
    if pedido.quer("tabela"):
        colunas = [Coluna("data", "Mês" if agrupar == "mes" else "Dia", 2), Coluna("entradas", "Entradas", 2, True),
                   Coluna("saidas", "Saídas", 2, True), Coluna("repasses", "Dos quais repasses", 2, True),
                   Coluna("saldo", "Saldo", 2, True), Coluna("acumulado", "Saldo acumulado", 2, True)]
        el.append(tabela(pedido, "Entradas e saídas realizadas", colunas, [
            {"data": l["data"].strftime(formato), **{k: reais(l[k]) for k in ("entradas", "saidas", "repasses", "saldo", "acumulado")}}
            for l in fluxo["linhas"]], [("Total", {
                "entradas": reais(fluxo["total_entradas"]), "saidas": reais(fluxo["total_saidas"]),
                "repasses": reais(fluxo["total_repasses"]), "saldo": reais(fluxo["saldo"])})], escolher=True))
    if pedido.quer("projecao"):
        p = services.projecao_30_dias(pedido.hoje)
        el.append(tabela(pedido, f"Projeção dos próximos 30 dias (posição em {data_br(pedido.hoje)})", [
            Coluna("faixa", "Faixa", 5), Coluna("entradas", "A receber", 2, True), Coluna("saidas", "A pagar", 2, True),
            Coluna("acumulado", "Saldo acumulado previsto", 2.6, True)], [
            {"faixa": l["rotulo"], "entradas": reais(l["entradas"]), "saidas": reais(l["saidas"]), "acumulado": reais(l["acumulado"])}
            for l in p["linhas"]]))
    if pedido.quer("grafico") and 0 < len(fluxo["linhas"]) <= 31:
        curto = "%m/%y" if agrupar == "mes" else "%d/%m"
        el.append(Grafico("Entradas × saídas", [l["data"].strftime(curto) for l in fluxo["linhas"]], [
            ("Entradas", [l["entradas"] for l in fluxo["linhas"]], "#2E8B57"),
            ("Saídas", [l["saidas"] for l in fluxo["linhas"]], "#B5443C")]))
    el += aviso_meses_fechados(meses_entre(periodo.inicio, periodo.fim))
    return Secao("Fluxo de caixa", el)


COL_RECEBIMENTOS = [Coluna("data", "Data", 2.1), Coluna("cliente", "Cliente", 3.4), *COL_VEICULO, Coluna("servico", "Serviço", 3.4),
                    Coluna("forma", "Forma", 2.2), Coluna("valor", "Valor", 2, True), Coluna("situacao", "Situação", 1.5)]


def secao_recebimentos(pedido):
    base = Recebimento.objects.select_related("atendimento__cliente", "atendimento__aluno", "atendimento__tipo_servico", "atendimento__veiculo")
    termo = pedido.params.get("q", "")
    form, qs = filtros.recebimentos(filtros.buscar(base, termo, filtros.CAMPOS_BUSCA_RECEBIMENTO), pedido.params)
    if termo.strip() and not pedido.ocultar:
        pedido.filtros_texto.append(f"Busca: {termo.strip()}")
    anotar_filtros(pedido, form)
    periodo_das_datas(pedido, getattr(form, "cleaned_data", {}))
    if pedido.ids is not None:
        qs = selecionados(qs, pedido.ids.get("sel", []))
    pedido.contar(qs.count())
    itens = list(qs)
    validos = [r for r in itens if not r.estornado]
    total = sum((r.valor for r in validos), ZERO)
    el = []
    if pedido.quer("detalhe"):
        el.append(tabela(pedido, "Detalhamento", COL_RECEBIMENTOS, [
            {"data": data_br(r.data), "cliente": pedido.nome(r.atendimento.pessoa_nome), "servico": r.atendimento.tipo_servico.nome,
             "forma": r.get_forma_display(), "valor": reais(r.valor), "situacao": "Estornado" if r.estornado else "Válido",
             **dados_veiculo(r.atendimento)}
            for r in itens], [("Total dos recebimentos válidos", {"valor": reais(total)})], escolher=True))
        el += aviso_sem_veiculo([r.atendimento for r in itens])
    if pedido.quer("por_categoria"):
        categorias = dict(TipoServico.Categoria.choices)
        el.append(tabela_grupos(pedido, "Total por categoria de serviço (válidos)", "Categoria", por_grupo(
            validos, lambda r: categorias[r.atendimento.tipo_servico.categoria], lambda r: r.valor)))
    if pedido.quer("por_forma"):
        el.append(tabela_grupos(pedido, "Total por forma de pagamento (válidos)", "Forma",
                                por_grupo(validos, lambda r: r.get_forma_display(), lambda r: r.valor)))
    if pedido.quer("total"):
        el.append(indicadores(pedido, "Total geral", [("Total dos recebimentos válidos", reais(total))]))
    el += aviso_meses_fechados(r.data for r in itens)
    return Secao("Recebimentos", el)


COL_DESPESAS = [Coluna("data", "Vencimento", 1.6), Coluna("descricao", "Descrição", 4), Coluna("categoria", "Categoria", 2.6),
                Coluna("servico", "Serviço", 3), Coluna("forma", "Forma", 2), Coluna("valor", "Valor", 2, True),
                Coluna("situacao", "Situação", 1.5)]


def secao_despesas(pedido):
    base = Despesa.objects.select_related("categoria", "tipo_servico")
    termo = pedido.params.get("q", "")
    form, qs = filtros.despesas(filtros.buscar(base, termo, filtros.CAMPOS_BUSCA_DESPESA), pedido.params, pedido.hoje)
    if termo.strip() and not pedido.ocultar:
        pedido.filtros_texto.append(f"Busca: {termo.strip()}")
    anotar_filtros(pedido, form)
    periodo_das_datas(pedido, getattr(form, "cleaned_data", {}))
    if pedido.ids is not None:
        qs = selecionados(qs, pedido.ids.get("sel", []))
    pedido.contar(qs.count())
    itens = list(qs)
    total = sum((d.valor for d in itens), ZERO)
    formas = dict(FormaPagamento.choices)
    el = []
    if pedido.quer("detalhe"):
        el.append(tabela(pedido, "Detalhamento", COL_DESPESAS, [
            {"data": data_br(d.vencimento), "descricao": d.descricao, "categoria": d.categoria.nome,
             "servico": d.tipo_servico.nome if d.tipo_servico_id else "Geral", "forma": formas.get(d.forma_pagamento, "—"),
             "valor": reais(d.valor), "situacao": d.situacao_texto} for d in itens],
            [("Total", {"valor": reais(total)})], escolher=True))
    if pedido.quer("por_categoria"):
        el.append(tabela_grupos(pedido, "Total por categoria", "Categoria",
                                por_grupo(itens, lambda d: d.categoria.nome, lambda d: d.valor)))
    if pedido.quer("total"):
        el.append(indicadores(pedido, "Total geral", [("Total das despesas listadas", reais(total))]))
    el += aviso_meses_fechados(d.data_lancamento for d in itens)
    return Secao("Despesas", el, "Por data de vencimento.")


def secao_categorias(pedido):
    periodo = pedido.periodo
    pares = services.despesas_por_categoria(periodo)
    total = sum((v for _, v in pares), ZERO)
    pedido.periodo_texto = f"{data_br(periodo.inicio)} a {data_br(periodo.fim)}"
    pedido.contar(len(pares))
    colunas = [Coluna("nome", "Categoria", 6), Coluna("valor", "Total pago", 2.5, True), Coluna("pct", "% do total", 1.5, True)]
    el = [tabela(pedido, "Despesas pagas por categoria", colunas,
                 [{"nome": n, "valor": reais(v), "pct": percentual(v * 100 / total)} for n, v in pares],
                 [("Total", {"valor": reais(total)})] if pares else [], escolher=True)]
    el += aviso_meses_fechados(meses_entre(periodo.inicio, periodo.fim))
    return Secao("Categorias", el, "Despesas pagas, pela data do pagamento.")


def mes_do_pedido(params, hoje):
    try:
        d = datetime.strptime(params.get("mes", ""), "%Y-%m").date()
        if 2000 <= d.year <= 2100:
            return d
    except ValueError:
        pass
    return hoje.replace(day=1)


def secao_resultado(pedido):
    if pedido.geral:
        meses = meses_entre(pedido.periodo.inicio, pedido.periodo.fim)
    else:
        meses = [mes_do_pedido(pedido.params, pedido.hoje)]
        pedido.periodo_texto = f"{meses[0]:%m/%Y}"
    el = []
    for mes in meses:
        r = services.relatorio_mensal(mes.year, mes.month)
        estado = "Mês fechado" if regras.mes_fechado(mes) else "Mês aberto: os números ainda podem mudar"
        el.append(Aviso(f"{mes:%m/%Y} · {estado}"))
        if pedido.quer("receitas"):
            el.append(tabela(pedido, "Receitas por categoria de serviço",
                             [Coluna("c", "Categoria", 6), Coluna("v", "Recebido", 3, True)],
                             [{"c": c, "v": reais(v)} for c, v in r["receitas"]],
                             [("Total da receita (VAP)", {"v": reais(r["recebido"])})]))
        if pedido.quer("despesas"):
            el.append(tabela(pedido, "Despesas pagas por categoria",
                             [Coluna("c", "Categoria", 6), Coluna("v", "Pago", 3, True)],
                             [{"c": c, "v": reais(v)} for c, v in r["despesas"]],
                             [("Total de despesas pagas", {"v": reais(r["pago"])})], vazio="Nenhuma despesa paga neste mês."))
        if pedido.quer("resultado"):
            el.append(indicadores(pedido, "Resultado", [
                ("Receita (VAP)", reais(r["recebido"])), ("Despesas pagas", reais(r["pago"])),
                ("Resultado", reais(r["resultado"])), ("Margem", percentual(r["margem"]))]))
        if pedido.quer("lucro"):
            el.append(tabela_lucro(pedido, r["margem_servico"]))
    return Secao("Resultado do mês", el, "Regime de caixa.")


def secao_meses(pedido):
    atual = pedido.hoje.replace(day=1)
    if pedido.geral:
        meses = list(reversed(meses_entre(pedido.periodo.inicio, pedido.periodo.fim)))
    else:
        meses = [periodos.primeiro_dia_meses_atras(atual, i) for i in range(24)]
        pedido.periodo_texto = f"{meses[-1]:%m/%Y} a {meses[0]:%m/%Y}"
    registros = {f.mes: f for f in FechamentoMes.objects.all()}
    pedido.contar(len(meses))
    linhas = []
    for mes in meses:
        r = services.resultado_do_periodo(services.periodo_do_mes(mes.year, mes.month))
        f = registros.get(mes)
        situacao = "Mês fechado" if f and f.fechado else ("Reaberto" if f else "Aberto")
        linhas.append({"mes": f"{mes:%m/%Y}", "situacao": situacao, "recebido": reais(r["recebido"]),
                       "pago": reais(r["pago"]), "resultado": reais(r["resultado"])})
    colunas = [Coluna("mes", "Mês", 1.6), Coluna("situacao", "Situação", 2.2), Coluna("recebido", "Recebido", 2, True),
               Coluna("pago", "Despesas pagas", 2, True), Coluna("resultado", "Resultado", 2, True)]
    return Secao("Meses", [tabela(pedido, "Fechamento de meses", colunas, linhas, escolher=True)])


# ---------- Catálogo das abas ----------
@dataclass(frozen=True)
class Aba:
    chave: str
    titulo: str
    montar: object
    url: str                          # nome da rota da tela
    blocos: tuple
    colunas: list = ()
    selecionavel: bool = False
    pede_periodo: bool = False        # a tela não tem período: a janela pergunta
    permissao: str = ""
    ver: str = ""                     # permissão de ver a lista de origem (relatórios dos outros módulos)
    rotulo: str = "Gerar PDF"         # texto do botão da aba
    origem: str = ""                  # módulo de origem; vazio = Financeiro

    @property
    def tem_sensivel(self):
        return any(c.sensivel for c in self.colunas)


T = ("total", "Total geral")
ABAS = OrderedDict((a.chave, a) for a in [
    Aba("resumo", "Resumo", secao_resumo, "financeiro", (
        ("caixa", "Dinheiro no período"), ("contas", "Contas e previsão"), ("repasse", "Repasse Serviços"),
        ("conciliacao", "Faturamento × recebido"), ("lucro", "Lucro por serviço"), ("grafico", "Gráfico"))),
    Aba("receber", "A receber", secao_receber, "contas_receber", (
        ("faixas", "Totais por atraso"), ("detalhe", "Detalhamento"), ("por_cliente", "Total por cliente"), T),
        COL_RECEBER, True),
    Aba("devedores", "Devedores", secao_devedores, "devedores", (
        ("clientes", "Resumo por cliente"), ("detalhe", "Serviços em aberto"), ("subtotais", "Subtotais por cliente"),
        ("alunos", "Alunos devendo curso"), T), COL_DEVEDORES, True),
    Aba("pagar", "A pagar", secao_pagar, "contas_pagar", (
        ("faixas", "Totais por vencimento"), ("detalhe", "Detalhamento"), ("por_categoria", "Total por categoria"), T),
        COL_PAGAR, True),
    Aba("repasses", "Repasses", secao_repasses, "repasses_a_pagar", (
        ("resumo", "Situação dos repasses"), ("detalhe", "Detalhamento"), ("total", "Totais")),
        COL_REPASSES, True, permissao="financeiro.registrar_repasse"),
    Aba("fluxo", "Fluxo de caixa", secao_fluxo, "fluxo_caixa", (
        ("tabela", "Entradas e saídas"), ("projecao", "Projeção de 30 dias"), ("grafico", "Gráfico"))),
    Aba("recebimentos", "Recebimentos", secao_recebimentos, "recebimento_lista", (
        ("detalhe", "Detalhamento"), ("por_categoria", "Total por categoria"), ("por_forma", "Total por forma"), T),
        COL_RECEBIMENTOS, True),
    Aba("despesas", "Despesas", secao_despesas, "despesa_lista", (
        ("detalhe", "Detalhamento"), ("por_categoria", "Total por categoria"), T), COL_DESPESAS, True),
    Aba("categorias", "Categorias", secao_categorias, "categoria_despesa_lista", (), pede_periodo=True),
    Aba("resultado", "Resultado do mês", secao_resultado, "relatorio_mensal", (
        ("receitas", "Receitas"), ("despesas", "Despesas"), ("resultado", "Resultado"), ("lucro", "Lucro por serviço"))),
    Aba("meses", "Meses", secao_meses, "meses", ()),
])


def periodo_do_formulario(dados, hoje=None):
    """Período pedido no relatório geral (ou na janela de Categorias): mês, intervalo de datas ou ano."""
    hoje = hoje or timezone.localdate()
    tipo = dados.get("tipo_periodo") or "mes"
    try:
        if tipo == "ano":
            ano = int(dados.get("ano") or hoje.year)
            if not 2000 <= ano <= 2100:
                raise ValueError
            return periodos.Periodo(periodos.PERSONALIZADO, date(ano, 1, 1), date(ano, 12, 31))
        if tipo == "intervalo":
            de, ate = date.fromisoformat(dados.get("de", "")), date.fromisoformat(dados.get("ate", ""))
            if not (2000 <= min(de, ate).year and max(de, ate).year <= 2100):
                raise ValueError
            return periodos.Periodo(periodos.PERSONALIZADO, min(de, ate), max(de, ate))
        mes = mes_do_pedido(dados, hoje)
        return periodos.Periodo(periodos.PERSONALIZADO, mes, periodos.primeiro_dia_meses_atras(mes, -1) - timedelta(days=1))
    except (ValueError, TypeError):
        raise ErroDeRelatorio("Período inválido. Informe o mês, as duas datas ou o ano.")


def aba(chave):
    """A aba do Financeiro ou de outro módulo (Consultas, Vistoria Cautelar, Vip/Preparação, Regravações)."""
    return ABAS.get(chave) or relatorios_modulos.ABAS_MODULOS.get(chave)


def montar(chaves, pedido):
    """[Secao] na ordem das abas."""
    todas = OrderedDict([*ABAS.items(), *relatorios_modulos.ABAS_MODULOS.items()])
    return [a.montar(pedido) for c, a in todas.items() if c in chaves]


from . import relatorios_modulos  # noqa: E402  (registra as abas dos outros módulos; depende das definições acima)
