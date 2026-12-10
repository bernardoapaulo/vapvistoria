"""Padronização de textos livres que viram filtro (cidade e bairro): "serra", " SERRA " e "Serra" são a mesma coisa."""
import re
import unicodedata

MINUSCULAS = {"de", "da", "do", "das", "dos", "e", "di", "du"}


def padronizar_nome_proprio(valor):
    """Remove espaços extras e põe a primeira letra de cada palavra em maiúscula (de/da/do... ficam minúsculos)."""
    palavras = re.sub(r"\s+", " ", (valor or "").strip()).split(" ")
    saida = []
    for i, palavra in enumerate(p for p in palavras if p):
        baixa = palavra.lower()
        if i > 0 and baixa in MINUSCULAS:
            saida.append(baixa)
        else:
            saida.append("-".join(parte[:1].upper() + parte[1:] for parte in baixa.split("-")))
    return " ".join(saida)


def chave_de_comparacao(valor):
    """Texto sem acento, minúsculo e sem espaços repetidos: "São José" e "sao  jose" dão a mesma chave."""
    sem_acento = unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def padronizar_veiculo(valor):
    """Marca e modelo: espaços e maiúsculas padronizados ("FIAT" e " fiat " viram "Fiat"); palavras com número ficam
    em maiúsculas ("hb20" vira "HB20")."""
    palavras = padronizar_nome_proprio(valor).split(" ")
    return " ".join(p.upper() if any(c.isdigit() for c in p) else p for p in palavras if p)


def canonico(modelo, campo, valor, excluir_pk=None, padronizar=None):
    """
    Padroniza o valor e, se já existir no banco o mesmo texto (ignorando maiúsculas e acentos), usa a grafia que já
    existe, para o filtro não mostrar "Serra" e "serra" como cidades diferentes.
    """
    padronizar = padronizar or padronizar_nome_proprio
    valor = padronizar(valor)
    if not valor:
        return ""
    chave = chave_de_comparacao(valor)
    existentes = modelo.objects.exclude(**{campo: ""})
    if excluir_pk:
        existentes = existentes.exclude(pk=excluir_pk)
    candidatos = [e for e in existentes.values_list(campo, flat=True).distinct() if chave_de_comparacao(e) == chave]
    for existente in candidatos:
        if padronizar(existente) == existente:
            return existente
    return valor
