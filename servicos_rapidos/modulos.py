"""
Os dois módulos "Consultas" e "Vistoria Cautelar" são o MESMO código com configurações diferentes (aqui).

Cada registro é um `Atendimento` (já CONCLUÍDO) da categoria do módulo: assim o Dashboard, o Financeiro, o histórico e os
devedores funcionam sem duplicar regra. Para criar um terceiro módulo parecido, acrescente uma entrada em MODULOS,
a rota em config/urls.py e o nome dele na central de acesso (contas/acesso.py).
"""
from dataclasses import dataclass

from servicos.models import TipoServico


@dataclass(frozen=True)
class Modulo:
    slug: str          # prefixo dos nomes de URL (consultas_lista, vistoria_cautelar_novo...)
    acesso: str        # nome do módulo na central de acesso (contas/acesso.py)
    categoria: str     # categoria dos Serviços cadastrados que o módulo usa
    titulo: str        # "Consultas"
    singular: str      # "Consulta"
    icone: str


MODULOS = {
    "consultas": Modulo("consultas", "consultas", TipoServico.Categoria.CONSULTA,
                        "Consultas", "Consulta", "search"),
    "vistoria_cautelar": Modulo("vistoria_cautelar", "vistoria_cautelar", TipoServico.Categoria.VISTORIA,
                                "Vistoria Cautelar", "Vistoria cautelar", "shield-check"),
}


def modulo_da_categoria(categoria):
    return next((m for m in MODULOS.values() if m.categoria == categoria), None)
