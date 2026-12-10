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

from servicos.models import TipoServico

from . import certificados
from .models import Aluno, Turma

# nome, status, dias desde o início (negativo = começa no futuro), duração em dias, vagas, instrutor, local, dias e horário
TURMAS = [
    ("Turma 01/2026", Turma.Status.CONCLUIDA, 120, 40, 12, "Instrutor Exemplo Alves", "Sala 1 (fictícia)", "Seg. a sex., 19h às 22h"),
    ("Turma 02/2026", Turma.Status.CONCLUIDA, 70, 30, 10, "Instrutora Modelo Lima", "Sala 2 (fictícia)", "Sáb., 8h às 17h"),
    ("Turma 03/2026", Turma.Status.EM_ANDAMENTO, 15, 45, 10, "Instrutor Exemplo Alves", "Sala 1 (fictícia)", "Ter. e qui., 19h às 22h"),
    ("Turma 04/2026", Turma.Status.PLANEJADA, -20, 40, 15, "Instrutora Modelo Lima", "Sala 2 (fictícia)", "Seg. a sex., 8h às 12h"),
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


def gerar_turmas_e_alunos(usuarios, alunos_base):
    """
    alunos_base: lista de dicts com os dados dos alunos fixos do popular_dados (nome, cpf, celular...).
    Cria as turmas (curso = primeiro tipo de serviço de capacitação), distribui os alunos e gera alguns certificados.
    Devolve quantos alunos novos foram criados.
    """
    hoje = timezone.localdate()
    curso = TipoServico.objects.filter(categoria="capacitacao").order_by("id").first()
    turmas = []
    for nome, status, desde, duracao, vagas, instrutor, local, dias in TURMAS:
        inicio = hoje - timedelta(days=desde)
        turma, _ = Turma.objects.get_or_create(nome=nome, defaults={
            "curso": curso, "curso_outro": "" if curso else "Capacitação veicular (exemplo)", "data_inicio": inicio,
            "data_termino": inicio + timedelta(days=duracao), "status": status, "vagas": vagas, "instrutor": instrutor,
            "local": local, "dias_horario": dias, "carga_horaria": 40, "criado_por": usuarios[0] if usuarios else None})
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
        defaults = {"endereco": rua, "numero": numero, "bairro": bairro, "cidade": cidade, "turma": turma, **dados}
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


# ---------- Cursos (Etapa A): tipo de curso, horários, situações, empresa, comprovantes e uma turma grande ----------
SITUACOES = ["aprovado", "aprovado", "aprovado", "inscrito", "reprovado", "ausente", "cancelado"]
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
    Completa os dados de Cursos: tipo de curso e horários nas turmas, empresa/identidade/situação nos alunos, comprovantes
    em parte dos alunos e uma turma grande (45 alunos) para testar paginação das listas em PDF.
    Idempotente: só preenche o que está em branco. Devolve quantos alunos novos foram criados.
    """
    from regravacoes.models import ConfiguracaoEmpresa

    from . import comprovantes
    from .models import ComprovanteAluno, TipoCurso

    cfg = ConfiguracaoEmpresa.obter()
    # Só o que é específico de Cursos; razão social, CNPJ e endereço de exemplo vêm de regravacoes/dados_ficticios.py.
    if not cfg.instrutor_nome:
        cfg.instrutor_nome = "Instrutor Exemplo Alves"
    cfg.save()

    tipos = [TipoCurso.FORMACAO, TipoCurso.RECICLAGEM, TipoCurso.AMBOS, TipoCurso.AMBOS]
    for i, turma in enumerate(Turma.objects.exclude(nome=NOME_TURMA_GRANDE).order_by("id")[:4]):
        mudou = False
        if not turma.tipo_curso:
            turma.tipo_curso, mudou = tipos[i % 4], True
        if not turma.horario_aulas:
            turma.horario_aulas, turma.horario_provas, mudou = "08:00 às 17:30", "17:40 às 18:30", True
        if not turma.datas_curso and turma.data_termino and i % 2 == 0:
            turma.datas_curso = f"{turma.data_inicio:%d/%m/%Y}, {turma.data_inicio + timedelta(days=1):%d/%m/%Y}"
            mudou = True
        if mudou:
            turma.save()

    usuario = usuarios[0] if usuarios else None
    criados = 0
    grande, _ = Turma.objects.get_or_create(nome=NOME_TURMA_GRANDE, defaults={
        "curso_outro": "Curso de Formação e Reciclagem (exemplo)", "tipo_curso": TipoCurso.AMBOS,
        "data_inicio": timezone.localdate() - timedelta(days=10), "data_termino": timezone.localdate() - timedelta(days=9),
        "status": Turma.Status.CONCLUIDA, "vagas": 50, "instrutor": "Instrutor Exemplo Alves", "local": "Auditório (fictício)",
        "horario_aulas": "08:00 às 17:30", "horario_provas": "17:40 às 18:30", "criado_por": usuario})
    for i in range(45):
        rua, numero, bairro, cidade = ENDERECOS[i % len(ENDERECOS)]
        nome = f"{NOMES[i % len(NOMES)]} {SOBRENOMES[(i // 3) % len(SOBRENOMES)]} Grande {i + 1:02d}"
        _, criado = Aluno.objects.get_or_create(nome=nome, defaults={
            "cpf": _cpf(f"{500000000 + i * 7727:09d}"), "celular": f"(27) 93333-{i:04d}", "data_nascimento": date(1980 + i % 20, 1 + i % 12, 1 + i % 27),
            "sexo": "F" if i % 2 else "M", "cep": f"{29000 + i:05d}-000", "endereco": rua, "numero": numero, "bairro": bairro,
            "cidade": cidade, "turma": grande})
        criados += criado

    # situação, empresa, identidade e comprovante: só onde ainda não foram definidos (alunos já ajustados não mudam)
    for i, aluno in enumerate(Aluno.objects.select_related("turma").order_by("id")):
        mudou = False
        if aluno.situacao == Aluno.Situacao.INSCRITO and aluno.turma.status == Turma.Status.CONCLUIDA:
            aluno.situacao, mudou = SITUACOES[i % len(SITUACOES)], True
        if not aluno.empresa and EMPRESAS[i % len(EMPRESAS)]:
            aluno.empresa, mudou = EMPRESAS[i % len(EMPRESAS)], True
        if not aluno.identidade:
            aluno.identidade, aluno.identidade_orgao, mudou = f"{1000000 + i * 37811 % 8999999}", ORGAOS[i % len(ORGAOS)], True
        if mudou:
            aluno.save()
        if aluno.turma.status == Turma.Status.CONCLUIDA and i % 3 != 1 and not ComprovanteAluno.objects.filter(aluno=aluno).exists():
            comprovantes.anexar(aluno, {"conteudo": _pdf_comprovante_exemplo(aluno), "content_type": "application/pdf",
                                        "nome_original": "comprovante-exemplo.pdf"}, usuario)
    return criados
