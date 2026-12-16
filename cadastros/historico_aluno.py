"""
Histórico do aluno (linha do tempo). Os sinais abaixo gravam o cadastro e cada edição POR QUALQUER CAMINHO (tela, importação,
comandos); quem fez a mudança vem de `contas.historico_base.usuario_atual` (sem usuário = "sistema").

LGPD: CPF e RG NUNCA entram com o valor: só "CPF alterado" / "RG alterado". Contato, endereço e observações também só dizem que
mudaram. Valores aparecem apenas para o que a gestão do curso precisa ver (nome, curso, carga horária, valor, empresa, situação,
turma e cobrança). Nome de arquivo nunca é gravado.
"""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from contas.historico_base import usuario_atual
from financeiro.dinheiro import reais

from .models import Aluno, HistoricoAluno, Origem

Tipo = HistoricoAluno.Tipo

# (campo, rótulo) cujo valor anterior e novo aparecem no histórico
COM_VALORES = [("nome", "Nome"), ("carga_horaria", "Carga horária"), ("empresa", "Empresa")]
# campos sensíveis: só "alterado", sem valores
SO_AVISO = [
    ("cpf", "CPF"), ("identidade", "RG"), ("identidade_orgao", "RG (órgão emissor)"), ("data_nascimento", "Data de nascimento"),
    ("sexo", "Sexo"), ("celular", "Celular"), ("email", "E-mail"), ("endereco", "Endereço"), ("numero", "Número"),
    ("bairro", "Bairro"), ("cidade", "Cidade"), ("cep", "CEP"), ("observacoes", "Observações"),
]
CAMPOS_VIGIADOS = (
    [c for c, _ in COM_VALORES] + [c for c, _ in SO_AVISO]
    + ["curso_id", "situacao", "turma_id", "valor_curso", "cobranca_ativa"])


def registrar(aluno, tipo, texto, usuario=None, anterior=""):
    """Acrescenta uma linha à linha do tempo do aluno."""
    return HistoricoAluno.objects.create(
        aluno=aluno, tipo=tipo, valor_anterior=(anterior or "")[:300], valor_novo=(texto or "")[:300],
        usuario=usuario or usuario_atual())


def _nome_do_curso(pk):
    from servicos.models import TipoServico
    return TipoServico.objects.filter(pk=pk).values_list("nome", flat=True).first() if pk else "sem curso"


def _nome_da_turma(pk):
    from .models import Turma
    return Turma.objects.filter(pk=pk).values_list("nome", flat=True).first() or "—" if pk else "—"


def _texto(valor):
    return "—" if valor in (None, "") else str(valor)


def _situacao(chave):
    return dict(Aluno.Situacao.choices).get(chave, chave)


def _reais(valor):
    return reais(valor) if valor is not None else "—"


@receiver(pre_save, sender=Aluno)
def _guardar_antes(sender, instance, raw=False, **kwargs):
    instance._antes = None
    if raw or instance._state.adding or not instance.pk:
        return
    instance._antes = Aluno.objects.filter(pk=instance.pk).values(*CAMPOS_VIGIADOS).first()


@receiver(post_save, sender=Aluno)
def _gravar_historico(sender, instance, created, raw=False, update_fields=None, **kwargs):
    if raw:
        return
    if created:
        turma = instance.turma.nome
        if instance.origem == Origem.IMPORTADO:
            registrar(instance, Tipo.IMPORTACAO, f"Importado para a turma {turma}"
                      + (f" em {instance.importado_em:%d/%m/%Y}" if instance.importado_em else ""))
        else:
            registrar(instance, Tipo.CADASTRO, f"Cadastrado na turma {turma}")
        return
    antes = getattr(instance, "_antes", None)
    if not antes:
        return
    campos = set(update_fields) if update_fields else None

    def mudou(campo):
        atual = getattr(instance, campo)
        return (campos is None or campo in campos or campo.removesuffix("_id") in campos) and antes[campo] != atual

    for campo, rotulo in COM_VALORES:
        if mudou(campo):
            registrar(instance, Tipo.EDICAO, f"{rotulo}: {_texto(antes[campo])} → {_texto(getattr(instance, campo))}")
    if mudou("curso_id"):
        registrar(instance, Tipo.EDICAO, f"Curso: {_nome_do_curso(antes['curso_id'])} → {_nome_do_curso(instance.curso_id)}")
    if mudou("valor_curso"):
        registrar(instance, Tipo.EDICAO, f"Valor do curso: {_reais(antes['valor_curso'])} → {_reais(instance.valor_curso)}")
    if mudou("cobranca_ativa"):
        registrar(instance, Tipo.EDICAO, "Cobrança no sistema: " + ("ligada" if instance.cobranca_ativa else "desligada (histórico)"))
    if mudou("situacao"):
        registrar(instance, Tipo.SITUACAO, f"{_situacao(antes['situacao'])} → {_situacao(instance.situacao)}")
    if mudou("turma_id"):
        registrar(instance, Tipo.TURMA, f"{_nome_da_turma(antes['turma_id'])} → {instance.turma.nome}")
    for campo, rotulo in SO_AVISO:
        if mudou(campo):
            registrar(instance, Tipo.EDICAO, f"{rotulo} alterado")


def registrar_varios(alunos, tipo, texto, usuario=None):
    """Mesma linha para vários alunos de uma vez (ex.: listas da turma)."""
    usuario = usuario or usuario_atual()
    HistoricoAluno.objects.bulk_create(
        [HistoricoAluno(aluno=a, tipo=tipo, valor_anterior="", valor_novo=texto[:300], usuario=usuario) for a in alunos])
