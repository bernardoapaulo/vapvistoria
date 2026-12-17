"""
Dados FICTÍCIOS de turmas e alunos (nomes, CPFs e endereços inventados). Usado pelo `popular_dados`.
4 turmas (concluídas, em andamento e planejada) com vários alunos cada; alguns alunos têm um certificado de exemplo
gerado por código (PDF simples marcado como fictício). Nunca usa dados reais. Pode rodar várias vezes sem duplicar.
"""
from datetime import date, timedelta
from io import BytesIO

from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from . import catalogo_cursos as catalogo
from . import certificados
from .models import Aluno, Turma

# nome, status, dias desde o início (negativo = começa no futuro), duração em dias, vagas, instrutor
TURMAS = [
    ("Turma 01/2026", Turma.Status.CONCLUIDA, 120, 1, 12, "Instrutor Exemplo Alves"),
    ("Turma 02/2026", Turma.Status.CONCLUIDA, 70, 2, 10, "Instrutora Modelo Lima"),
    ("Turma 03/2026", Turma.Status.EM_ANDAMENTO, 1, 3, 10, "Instrutor Exemplo Alves"),
    ("Turma 04/2026", Turma.Status.PLANEJADA, -20, 1, 15, "Instrutora Modelo Lima"),
]

# nome, número, bairro, cidade (as cidades e bairros repetem de propósito: servem para testar os filtros)
ENDERECOS = [
    ("Rua Exemplo", "100", "Bairro Teste", "Cidade Modelo"), ("Avenida Imaginária", "250", "Centro", "Cidade Modelo"),
    ("Travessa Fictícia", "45", "Vila Teste", "Cidade Modelo"), ("Rua Inventada", "12", "Centro", "Cidade Modelo"),
    ("Alameda Teste", "300", "Jardim Modelo", "Vila Imaginária"), ("Rua Exemplo", "77", "Vila Fictícia", "Vila Imaginária"),
    ("Rua das Flores Fictícias", "8", "Centro", "Vila Imaginária"), ("Avenida Teste", "S/N", "Jardim Modelo", "Cidade Modelo"),
]

SOBRENOMES = ["Exemplo", "Fictício", "Modelo", "Teste", "Imaginário", "Inventado", "Amostra", "Simulado"]
NOMES = ["Pedro", "Ana", "Lucas", "Marina", "Rafael", "Beatriz", "Carlos", "Julia", "Bruno", "Camila", "Diego", "Larissa",
         "Felipe", "Patrícia", "Gustavo", "Renata", "Tiago", "Vanessa"]


def _cpf(base):
    digitos = [int(c) for c in base]
    for tamanho in (9, 10):
        soma = sum(d * (tamanho + 1 - i) for i, d in enumerate(digitos[:tamanho]))
        digitos.append((soma * 10 % 11) % 10)
    d = "".join(map(str, digitos))
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"


def pdf_certificado_exemplo(aluno, turma):
    saida = BytesIO()
    c = canvas.Canvas(saida, pagesize=A4)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(72, 760, "CERTIFICADO FICTÍCIO DE EXEMPLO")
    c.setFont("Helvetica", 13)
    c.drawString(72, 725, f"Aluno: {aluno.nome}")
    c.drawString(72, 705, f"Turma: {turma.nome}")
    c.drawString(72, 680, "Gerado por código para testes. Não é um documento real.")
    c.save()
    return saida.getvalue()


def _cursos_ficticios():
    """Formação e Reciclagem (a turma pode misturar os dois)."""
    cursos = [catalogo.obter_curso(catalogo.FORMACAO), catalogo.obter_curso(catalogo.RECICLAGEM)]
    catalogo.obter_curso(catalogo.CAUTELAR)        # existe no cadastro, sem valor, carga nem conteúdo (o Administrador preenche)
    return cursos


def gerar_turmas_e_alunos(usuarios, alunos_base):
    """
    alunos_base: lista de dicts com os dados dos alunos fixos do popular_dados (nome, cpf, celular...).
    Cria as turmas, distribui os alunos (cada um com o seu curso e carga horária) e gera alguns certificados.
    Devolve quantos alunos novos foram criados.
    """
    hoje = timezone.localdate()
    cursos = _cursos_ficticios()
    turmas = []
    for nome, status, desde, duracao, vagas, instrutor in TURMAS:
        inicio = hoje - timedelta(days=desde)
        turma, _ = Turma.objects.get_or_create(nome=nome, defaults={
            "data_inicio": inicio, "data_termino": inicio + timedelta(days=duracao), "status": status, "vagas": vagas,
            "instrutor": instrutor, "criado_por": usuarios[0] if usuarios else None})
        turmas.append(turma)

    # alunos fixos (já com turma indicada) + alunos extras gerados, para cada turma ter vários
    pedidos = list(alunos_base)
    for i in range(len(pedidos), 14):
        pedidos.append({
            "nome": f"{NOMES[i % len(NOMES)]} {SOBRENOMES[i % len(SOBRENOMES)]} {i + 1:02d}", "cpf": _cpf(f"{300000000 + i * 7919:09d}"),
            "celular": f"(11) 92222-{i:04d}", "email": "", "data_nascimento": date(1985 + i % 15, 1 + i % 12, 1 + i % 27),
            "sexo": "F" if i % 2 else "M", "cep": f"{7000 + i:05d}-000", "turma": turmas[i % len(turmas)].nome,
        })
    criados = 0
    por_nome = {t.nome: t for t in turmas}
    for i, dados in enumerate(pedidos):
        rua, numero, bairro, cidade = ENDERECOS[i % len(ENDERECOS)]
        dados = dict(dados)
        turma = por_nome[dados.pop("turma", turmas[i % len(turmas)].nome)]
        nome = dados.pop("nome")
        curso = cursos[i % 3 % 2]                      # turmas misturadas: formação e reciclagem
        defaults = {"endereco": rua, "numero": numero, "bairro": bairro, "cidade": cidade, "turma": turma,
                    "curso": curso, "carga_horaria": curso.carga_horaria + (4 if i % 7 == 0 else 0), **dados}
        aluno, criado = Aluno.objects.get_or_create(nome=nome, defaults=defaults)
        if criado:
            criados += 1
        elif not aluno.turma_id:
            aluno.turma = turma
            aluno.save()
        # certificado de exemplo para parte dos alunos das turmas concluídas
        if aluno.turma.status == Turma.Status.CONCLUIDA and i % 3 != 2 and not hasattr(aluno, "certificado"):
            conteudo = pdf_certificado_exemplo(aluno, aluno.turma)
            certificados.anexar(aluno, {"conteudo": conteudo, "content_type": "application/pdf",
                                        "nome_original": "certificado-exemplo.pdf"}, usuarios[0] if usuarios else None)
    return criados


# ---------- Situações (inclui Interessado), empresa, comprovantes, alunos sem curso e uma turma grande ----------
SITUACOES = ["aprovado", "aprovado", "aprovado", "inscrito", "reprovado", "ausente", "cancelado", "interessado"]
EMPRESAS = ["Master Vistorias Exemplo", "Alfa Vistoria Fictícia Ltda", "", "", "Authentica Car (fictícia)", "", "BR Vistoria Modelo"]
ORGAOS = ["SSP/ES", "SSP/MG", "SPTC/ES", "SSP/SP", ""]
NOME_TURMA_GRANDE = "Turma 05/2026 (grande, fictícia)"


def _pdf_comprovante_exemplo(aluno):
    saida = BytesIO()
    c = canvas.Canvas(saida, pagesize=A4)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 760, "COMPROVANTE FICTÍCIO DE EXEMPLO")
    c.setFont("Helvetica", 12)
    c.drawString(72, 725, f"Aluno: {aluno.nome}")
    c.drawString(72, 705, "Gerado por código para testes. Não é um documento real.")
    c.save()
    return saida.getvalue()


def gerar_cursos_etapa_a(usuarios):
    """
    Completa os dados de Cursos: dados da empresa para o certificado, empresa/identidade/situação nos alunos,
    comprovantes em parte deles, alguns interessados e sem curso, e uma turma grande (45 alunos) para a paginação das
    listas em PDF. Idempotente: só preenche o que está em branco. Devolve quantos alunos novos foram criados.
    """
    from regravacoes.models import ConfiguracaoEmpresa

    from . import comprovantes
    from .models import ComprovanteAluno

    cfg = ConfiguracaoEmpresa.obter()
    # Só o que é específico de Cursos; razão social, CNPJ e endereço de exemplo vêm de regravacoes/dados_ficticios.py.
    for campo, valor in (("instrutor_nome", "Instrutor Exemplo Alves"), ("instrutor_qualificacao", "Esp. (exemplo)"),
                         ("nome_centro", "Centro de Capacitação Fictício Exemplo Ltda"), ("email", "contato@exemplo.com")):
        if not getattr(cfg, campo):
            setattr(cfg, campo, valor)
    cfg.save()
    cursos = _cursos_ficticios()

    usuario = usuarios[0] if usuarios else None
    criados = 0
    grande, _ = Turma.objects.get_or_create(nome=NOME_TURMA_GRANDE, defaults={
        "data_inicio": timezone.localdate() - timedelta(days=10), "data_termino": timezone.localdate() - timedelta(days=9),
        "status": Turma.Status.CONCLUIDA, "vagas": 50, "instrutor": "Instrutor Exemplo Alves", "criado_por": usuario})
    for i in range(45):
        rua, numero, bairro, cidade = ENDERECOS[i % len(ENDERECOS)]
        nome = f"{NOMES[i % len(NOMES)]} {SOBRENOMES[(i // 3) % len(SOBRENOMES)]} Grande {i + 1:02d}"
        _, criado = Aluno.objects.get_or_create(nome=nome, defaults={
            "cpf": _cpf(f"{500000000 + i * 7727:09d}"), "celular": f"(27) 93333-{i:04d}", "data_nascimento": date(1980 + i % 20, 1 + i % 12, 1 + i % 27),
            "sexo": "F" if i % 2 else "M", "cep": f"{29000 + i:05d}-000", "endereco": rua, "numero": numero, "bairro": bairro,
            "cidade": cidade, "turma": grande, "curso": cursos[i % 2], "carga_horaria": cursos[i % 2].carga_horaria})
        criados += criado

    # situação, empresa, identidade e comprovante: só onde ainda não foram definidos (alunos já ajustados não mudam)
    ficticios = Aluno.objects.filter(turma__nome__in=[t[0] for t in TURMAS] + [NOME_TURMA_GRANDE], origem="manual")
    for i, aluno in enumerate(ficticios.select_related("turma").order_by("id")):
        mudou = False
        if aluno.situacao == Aluno.Situacao.INSCRITO and aluno.turma.status == Turma.Status.CONCLUIDA:
            aluno.situacao, mudou = SITUACOES[i % len(SITUACOES)], True
        if not aluno.empresa and EMPRESAS[i % len(EMPRESAS)]:
            aluno.empresa, mudou = EMPRESAS[i % len(EMPRESAS)], True
        if not aluno.identidade:
            aluno.identidade, aluno.identidade_orgao, mudou = f"{1000000 + i * 37811 % 8999999}", ORGAOS[i % len(ORGAOS)], True
        if i % 11 == 10 and aluno.curso_id and not hasattr(aluno, "certificado"):
            aluno.curso, aluno.carga_horaria, mudou = None, None, True        # "sem curso", para completar
        if mudou:
            aluno.save()
        if aluno.turma.status == Turma.Status.CONCLUIDA and i % 3 != 1 and not ComprovanteAluno.objects.filter(aluno=aluno).exists():
            comprovantes.anexar(aluno, {"conteudo": _pdf_comprovante_exemplo(aluno), "content_type": "application/pdf",
                                        "nome_original": "comprovante-exemplo.pdf"}, usuario)
    _cobranca_ficticia(usuario)
    return criados


def _cobranca_ficticia(usuario):
    """
    Cobrança dos cursos nos alunos FICTÍCIOS: valores diferentes (inclusive cortesia e desconto), alunos "antigos" sem cobrança
    (histórico), alunos que pagaram (comprovante + recebimento) e alunos devedores (sem comprovante), e algumas edições para o
    histórico do aluno ter vários eventos. Idempotente: quem já tem pagamento registrado não é mexido.
    """
    from decimal import Decimal

    from django.core.exceptions import ValidationError

    from contas.historico_base import como_usuario
    from financeiro.models import FormaPagamento

    from . import cobranca

    for curso, preco in zip(_cursos_ficticios(), (Decimal("450.00"), Decimal("250.00"))):
        if not curso.valor_padrao:
            curso.valor_padrao = preco
            curso.save(update_fields=["valor_padrao"])
    formas = list(FormaPagamento.values)
    ficticios = (Aluno.objects.filter(turma__nome__in=[t[0] for t in TURMAS] + [NOME_TURMA_GRANDE], origem="manual")
                 .select_related("turma", "curso", "atendimento_curso").order_by("id"))
    hoje = timezone.localdate()
    with como_usuario(usuario):
        for i, aluno in enumerate(ficticios):
            if aluno.atendimento_curso_id:
                continue
            mudou = False
            if i % 5 == 0:                                   # "aluno antigo": curso pago e controlado fora do sistema
                mudou = aluno.cobranca_ativa
                aluno.cobranca_ativa = False
            elif aluno.cobranca_ativa and aluno.curso_id:
                if aluno.valor_curso is None or aluno.valor_curso == 0 and i % 9 != 4:
                    aluno.valor_curso, mudou = aluno.curso.valor_padrao, True
                if i % 9 == 4:                               # cortesia
                    aluno.valor_curso, mudou = Decimal("0.00"), True
                elif i % 7 == 3 and aluno.valor_curso:        # desconto de 20%
                    aluno.valor_curso, mudou = (aluno.valor_curso * Decimal("0.80")).quantize(Decimal("0.01")), True
            if i % 4 == 1 and aluno.empresa:                 # mais um evento no histórico
                aluno.observacoes, mudou = (aluno.observacoes or "") + " ", True
            if mudou:
                aluno.save()
            if (aluno.cobranca_ativa and aluno.curso_id and (aluno.valor_curso or 0) > 0 and aluno.tem_comprovante
                    and aluno.situacao in cobranca.SITUACOES_DEVEDORAS):
                try:
                    cobranca.registrar_pagamento(
                        aluno, usuario, forma=formas[i % len(formas)], data=hoje - timedelta(days=i % 9), valor=aluno.valor_curso)
                except ValidationError:
                    pass                                     # mês fechado nos dados de exemplo: fica como devedor
