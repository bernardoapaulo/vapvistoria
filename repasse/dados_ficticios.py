"""
Pequenos reparos FICTÍCIOS para testar o Repasse Serviços: pagos e a receber, em meses diferentes, com um Vip misto
(pequeno reparo + limpeza), repasses feitos e pendentes. Passam pelas regras de verdade (recebimento -> divisão VAP x
terceirizada). Usado por `popular_dados`; nunca usa dados reais. Meses fechados são evitados (a regra os bloqueia).
"""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from atendimentos.models import Atendimento
from cadastros.models import Cliente, Veiculo
from financeiro import regras as financeiro
from financeiro import repasse
from financeiro.models import ConfiguracaoRepasse, RepasseRecebimento
from servicos.models import TipoServico
from vip_preparacao import regras as vip
from vip_preparacao.models import Cor, ItemServicoVip, RegistroVip

MARCA = "Dados fictícios (Repasse Serviços)."
EMPRESA = "Funilaria Terceirizada Exemplo Ltda"
SERVICOS = [("Reparo de farol", "150.00"), ("Pequeno reparo de lataria", "250.00"), ("Polimento técnico de farol", "99.99")]
# (cliente, placa, serviço, dias atrás, pago?, repassado?)
PLANO = [
    ("Maria Fictícia da Silva", "ABC1234", "Pequeno reparo de lataria", 4, True, False),
    ("João Exemplo Pereira", "QWE5R67", "Reparo de farol", 12, True, True),
    ("Carla Teste Souza", "FGH3J45", "Polimento técnico de farol", 26, True, True),       # R$ 99,99: centavos quebrados
    ("Roberto Imaginário Lima", "KLM7890", "Reparo de farol", 38, True, False),
    ("Paulo Modelo Andrade", "DEF4G56", "Pequeno reparo de lataria", 70, True, True),
    ("Locadora Fictícia Veículos", "EEE7F89", "Reparo de farol", 3, False, False),       # a receber
    ("Locadora Fictícia Veículos", "GGG0H12", "Pequeno reparo de lataria", 33, False, False),
    ("Transportes Imaginários Ltda", "RST8U90", "Polimento técnico de farol", 48, False, False),
]


def _data_aberta(dias_atras, hoje):
    """A data pedida, ou a mais próxima de hoje que caia num mês aberto."""
    data = hoje - timedelta(days=dias_atras)
    while financeiro.mes_fechado(data) and data < hoje:
        data += timedelta(days=15)
    return min(data, hoje)


def gerar_repasses(usuarios):
    """Devolve quantos pequenos reparos criou (0 se já existiam). Idempotente."""
    if Atendimento.objects.filter(observacoes=MARCA).exists():
        return 0
    admin, hoje = usuarios[0], timezone.localdate()
    config = ConfiguracaoRepasse.obter()
    if not config.empresa_nome:
        config.empresa_nome = EMPRESA
        config.save(update_fields=["empresa_nome"])
    for nome, valor in SERVICOS:
        TipoServico.objects.get_or_create(
            nome=nome, defaults={"categoria": TipoServico.Categoria.REPAROS, "valor_padrao": valor})
    servicos = {s.nome: s for s in TipoServico.objects.filter(nome__in=[n for n, _ in SERVICOS])}
    clientes = {c.nome: c for c in Cliente.objects.all()}
    criados = 0
    for nome, placa, servico, dias, pago, repassado in PLANO:
        if nome not in clientes:
            continue
        data = _data_aberta(dias, hoje)
        veiculo, _ = Veiculo.objects.get_or_create(placa=placa, defaults={"proprietario": clientes[nome]})
        s = servicos[servico]
        a = Atendimento.objects.create(
            cliente=clientes[nome], tipo_servico=s, veiculo=veiculo, data_atendimento=data, valor_cobrado=s.valor_padrao,
            status=Atendimento.Status.CONCLUIDO, observacoes=MARCA, registrado_por=admin)
        if pago:
            financeiro.registrar_recebimento(a, a.valor_final, data, "pix", "", admin)
        if repassado:
            parcela = RepasseRecebimento.objects.get(recebimento__atendimento=a)
            repasse.repassar([parcela.pk], max(data, min(data + timedelta(days=2), hoje)), "transferencia", admin)
        criados += 1

    # Atendimento misto: um Vip com pequeno reparo + limpeza (só o reparo é dividido; a limpeza é 100% VAP)
    cliente = clientes.get("Marcos Teste Oliveira") or next(iter(clientes.values()), None)
    if cliente is not None and not RegistroVip.objects.filter(placa="REP1A23").exists():
        r = RegistroVip.objects.create(
            cliente=cliente, placa="REP1A23", marca="Fiat", modelo="Argo", versao="Drive", cor=Cor.BRANCO, ano=2021,
            data_preparacao=hoje - timedelta(days=9), data_devolucao=hoje - timedelta(days=8),
            observacao=MARCA, criado_por=admin, alterado_por=admin)
        for nome in ("Reparo de farol", "Limpeza completa"):
            if nome in servicos or TipoServico.objects.filter(nome=nome).exists():
                s = servicos.get(nome) or TipoServico.objects.get(nome=nome)
                ItemServicoVip.objects.create(registro=r, servico=s, valor=s.valor_padrao)
        vip.recalcular_total(r)
        vip.registrar_criacao(r, admin)
        vip.concluir(r, None, "pix", _data_aberta(8, hoje), admin, False)
        criados += 1
    return criados


# ---------- Ciclo do serviço: Situação (concluído...) x Pagamento (A Receber / Pago) ----------
MARCA_CICLO = "Dados fictícios (ciclo do serviço)."


def gerar_ciclo(usuarios):
    """
    Cenários do ciclo novo, pelas regras de verdade (nada é gravado direto):
    - concluído e pago; concluído e A Receber (do mês e de meses anteriores = atrasado); pago ANTES de concluir;
    - pequenos reparos de várias placas, uma delas com três serviços (um pago, dois a receber);
    - regravação paga antes de concluir. Idempotente. Devolve quantos registros criou.
    """
    from atendimentos import ciclo
    from regravacoes.models import RegistroRegravacao
    admin, hoje = usuarios[0], timezone.localdate()
    clientes = list(Cliente.objects.order_by("id")[:6])
    if len(clientes) < 3:
        return 0
    consulta = TipoServico.objects.filter(categoria=TipoServico.Categoria.CONSULTA).first()
    vistoria = TipoServico.objects.filter(categoria=TipoServico.Categoria.VISTORIA).first()
    reparos = list(TipoServico.objects.filter(categoria=TipoServico.Categoria.REPAROS))
    criados = 0
    ja_tem = Atendimento.objects.filter(observacoes=MARCA_CICLO).exists()

    def novo(cliente, placa, servico, dias, status=Atendimento.Status.EM_ANDAMENTO):
        data = _data_aberta(dias, hoje)
        veiculo, _ = Veiculo.objects.get_or_create(placa=placa, defaults={"proprietario": cliente})
        a = Atendimento.objects.create(
            cliente=cliente, tipo_servico=servico, veiculo=veiculo, data_atendimento=data, valor_cobrado=servico.valor_padrao,
            status=status, observacoes=MARCA_CICLO, registrado_por=admin)
        return a, data

    if vistoria and not ja_tem:
        a, d = novo(clientes[0], "CIC1A01", vistoria, 5)                      # concluído e pago
        ciclo.concluir([a], admin, d)
        ciclo.pagar([a], "pix", d, admin)
        a, d = novo(clientes[1], "CIC1A02", vistoria, 2)                      # concluído, A Receber (mês atual)
        ciclo.concluir([a], admin, d)
        a, d = novo(clientes[1], "CIC1A03", vistoria, 45)                     # concluído, A Receber (mês anterior: atrasado)
        ciclo.concluir([a], admin, d)
        a, d = novo(clientes[2], "CIC1A04", vistoria, 1)                      # pago ANTES de concluir
        ciclo.pagar([a], "dinheiro", d, admin)
        criados += 4
    if consulta and not ja_tem:
        a, d = novo(clientes[2], "CIC2A05", consulta, 70)                     # consulta antiga, A Receber (atrasada)
        ciclo.concluir([a], admin, d)
        criados += 1
    if len(reparos) >= 2 and not ja_tem:
        # Várias placas de pequenos reparos; CIC3A06 tem três serviços (um pago, dois a receber)
        plano = [("CIC3A06", reparos[0], 20, True), ("CIC3A06", reparos[1], 14, False), ("CIC3A06", reparos[0], 3, False),
                 ("CIC3A07", reparos[1], 9, True), ("CIC3A08", reparos[0], 6, False)]
        for placa, servico, dias, pago in plano:
            a, d = novo(clientes[3 % len(clientes)], placa, servico, dias)
            ciclo.concluir([a], admin, d)
            if pago:
                ciclo.pagar([a], "pix", d, admin)
            criados += 1
    # Regravação paga antes de ser concluída (o recebimento entra ao concluir)
    if not RegistroRegravacao.objects.filter(placa="CIC9A99").exists():
        r = RegistroRegravacao.objects.create(
            cliente=clientes[0], placa="CIC9A99", marca="Fiat", modelo="Uno Fictício", ano_modelo="2011/2012", cor="branco",
            chassi="9BD00000000000999", servico_chassi=True, valor=Decimal("400.00"), observacao=MARCA_CICLO,
            criado_por=admin, alterado_por=admin)
        from regravacoes import regras as regras_regravacao
        regras_regravacao.registrar_criacao(r, admin)
        regras_regravacao.pagar(r, "pix", _data_aberta(1, hoje), admin)
        criados += 1
    return criados
