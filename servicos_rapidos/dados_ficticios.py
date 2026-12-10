"""
Consultas e Vistorias Cautelares FICTÍCIAS: pagas e a receber (inclusive de meses anteriores e com previsão de
pagamento), e clientes devedores com vários serviços, para testar a página inicial, os devedores e o Financeiro.
Passam pelas mesmas regras da tela (`regras.registrar`), então geram recebimentos e histórico de verdade.
Usado pelo comando `popular_dados`. Nunca usa dados reais.
"""
from datetime import timedelta

from django.utils import timezone

from atendimentos.models import Atendimento
from cadastros.models import Cliente
from servicos.models import TipoServico

from . import regras
from .modulos import MODULOS

MARCA = "Dados fictícios (Consultas/Vistoria Cautelar)."

# (módulo, serviço, cliente, placa, dias atrás, pago?, forma, previsão (dias a partir de hoje) ou None)
PLANO = [
    ("consultas", "Consulta veicular completa", "Maria Fictícia da Silva", "ABC1234", 2, True, "pix", None),
    ("consultas", "Consulta veicular básica", "João Exemplo Pereira", "QWE5R67", 5, True, "dinheiro", None),
    ("consultas", "Consulta veicular completa", "Carla Teste Souza", "FGH3J45", 12, True, "cartao_debito", None),
    ("consultas", "Consulta veicular básica", "Roberto Imaginário Lima", "KLM7890", 20, True, "transferencia", None),
    ("vistoria_cautelar", "Vistoria cautelar - carro", "Paulo Modelo Andrade", "DEF4G56", 3, True, "cartao_credito", None),
    ("vistoria_cautelar", "Vistoria cautelar - moto", "Sérgio Inventado Martins", "JJJ3K45", 9, True, "pix", None),
    # A receber, do mês corrente (muita gente paga só no fim do mês)
    ("consultas", "Consulta veicular completa", "Locadora Fictícia Veículos", "EEE7F89", 1, False, "", None),
    ("consultas", "Consulta veicular básica", "Locadora Fictícia Veículos", "GGG0H12", 2, False, "", None),
    ("vistoria_cautelar", "Vistoria cautelar - carro", "Locadora Fictícia Veículos", "EEE7F89", 4, False, "", 10),
    # Devedores com vários serviços, de meses anteriores (atrasados), uns com previsão vencida e outros a vencer
    ("consultas", "Consulta veicular completa", "Transportes Imaginários Ltda", "RST8U90", 45, False, "", -10),
    ("consultas", "Consulta veicular completa", "Transportes Imaginários Ltda", "VWX2Y34", 47, False, "", None),
    ("vistoria_cautelar", "Vistoria cautelar - carro", "Transportes Imaginários Ltda", "RST8U90", 52, False, "", 15),
    ("vistoria_cautelar", "Vistoria cautelar - carro", "Marcos Teste Oliveira", "AAA1B23", 75, False, "", None),
    ("consultas", "Consulta veicular básica", "Juliana Exemplo Rocha", "CCC4D56", 38, False, "", None),
    ("vistoria_cautelar", "Vistoria cautelar - moto", "Fernanda Ficção Costa", "MNO1P23", 6, False, "", None),
]
SERVICOS_NOVOS = [("Consulta veicular completa", "consulta", "80.00"), ("Consulta veicular básica", "consulta", "40.00")]


def gerar_consultas_e_vistorias(usuarios, refazer=False):
    """Devolve quantos registros criou (0 se já existiam e refazer=False). Pode rodar várias vezes sem duplicar."""
    for nome, categoria, valor in SERVICOS_NOVOS:
        TipoServico.objects.get_or_create(nome=nome, defaults={"categoria": categoria, "valor_padrao": valor})
    ja_existem = Atendimento.objects.filter(observacoes=MARCA)
    if ja_existem.exists():
        if not refazer:
            return 0
        com_recebimentos = ja_existem.filter(recebimentos__isnull=False).exists()
        if com_recebimentos:
            from financeiro.models import Recebimento
            Recebimento.objects.filter(atendimento__in=ja_existem).delete()
        ja_existem.delete()
    admin, hoje = usuarios[0], timezone.localdate()
    clientes = {c.nome: c for c in Cliente.objects.all()}
    servicos = {s.nome: s for s in TipoServico.objects.all()}
    criados = 0
    for modulo, servico, nome, placa, dias, pago, forma, previsao in PLANO:
        if nome not in clientes or servico not in servicos:
            continue
        data = hoje - timedelta(days=dias)
        regras.registrar(
            MODULOS[modulo], cliente=clientes[nome], placa=placa, data=data, servico=servicos[servico],
            valor=servicos[servico].valor_padrao, pago=pago, forma=forma, data_recebimento=data if pago else None,
            previsao=(hoje + timedelta(days=previsao)) if previsao is not None and not pago else None,
            observacoes=MARCA, usuario=admin)
        criados += 1
    return criados


MARCAS_MODELOS = [("Fiat", "Uno Mille"), ("Volkswagen", "Gol"), ("Chevrolet", "Onix"), ("Hyundai", "HB20"), ("Ford", "Ka"),
                  ("Fiat", "Argo"), ("Toyota", "Corolla"), ("Honda", "Civic")]


def preencher_marca_modelo():
    """Consultas e vistorias cautelares fictícias com marca e modelo nos veículos (só onde estão em branco)."""
    from atendimentos.models import Atendimento
    from servicos.models import TipoServico

    veiculos = {}
    for a in (Atendimento.objects.filter(tipo_servico__categoria__in=[TipoServico.Categoria.CONSULTA, TipoServico.Categoria.VISTORIA])
              .select_related("veiculo").order_by("id")):
        if a.veiculo_id and not a.veiculo.marca and not a.veiculo.modelo:
            veiculos[a.veiculo_id] = a.veiculo
    for i, v in enumerate(veiculos.values()):
        v.marca, v.modelo = MARCAS_MODELOS[i % len(MARCAS_MODELOS)]
        v.save(update_fields=["marca", "modelo"])
    return len(veiculos)
