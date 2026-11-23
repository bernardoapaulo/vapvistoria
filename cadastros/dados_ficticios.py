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
