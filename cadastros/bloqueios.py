"""Mensagem específica para exclusão barrada (ProtectedError): o que está ligado, quantos são e onde ver."""
from django.urls import NoReverseMatch, reverse

LIMITE_DE_LINKS = 10


def _juntar(partes):
    return " e ".join([", ".join(partes[:-1]), partes[-1]]) if len(partes) > 1 else partes[0]


def descrever(objeto, protegidos):
    """Devolve (mensagem, links). `protegidos`: ProtectedError.protected_objects."""
    grupos, links = {}, []
    for item in protegidos:
        arquivado = getattr(item, "excluido_em", None) is not None
        grupos.setdefault((type(item), arquivado), []).append(item)
    partes = []
    for (modelo, arquivado), itens in sorted(grupos.items(), key=lambda g: str(g[0][0]._meta.verbose_name)):
        meta = modelo._meta
        nome = meta.verbose_name if len(itens) == 1 else meta.verbose_name_plural
        sufixo = f" (excluído{'s' if len(itens) > 1 else ''}, guardado{'s' if len(itens) > 1 else ''} em Excluídos)" if arquivado else ""
        partes.append(f"{len(itens)} {nome}{sufixo}")
        for item in sorted(itens, key=lambda i: i.pk)[:LIMITE_DE_LINKS]:
            try:
                url = reverse("excluidos") if arquivado else item.get_absolute_url()
            except (AttributeError, NoReverseMatch):
                url = ""
            links.append((str(item), url))
    if not partes:
        return f"Não é possível excluir {objeto}: há registros vinculados.", []
    return f"Não é possível excluir {objeto}. Vinculado a: {_juntar(partes)}.", links[:LIMITE_DE_LINKS]
