"""Importação dos alunos antigos, fase 1 (leitura e planilhas de revisão). Tudo com dados FICTÍCIOS criados na hora."""
import csv
import hashlib
import os
import shutil
import tempfile
import zipfile
from datetime import date
from io import BytesIO, StringIO

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from reportlab.pdfgen import canvas

from cadastros.importacao import leitura as L
from cadastros.models import Aluno, Turma

CPF_A = "529.982.247-25"      # CPFs fictícios com dígitos verificadores válidos
CPF_B = "111.444.777-35"


def pptx(caminho, textos):
    corpo = "".join(f"<a:t>{t}</a:t>" for t in textos)
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("ppt/slides/slide1.xml", f"<p:sld>{corpo}</p:sld>")


def certificado(caminho, nome, cpf, periodo="26 a 27 de junho de 2025", carga="20", modalidade="FORMAÇÃO EM VISTORIA VEICULAR"):
    pptx(caminho, ["CERTIFICADO", nome, modalidade, "no período de", periodo, "com carga horária de", f"{carga}h.", "CPF:", cpf, "/ RG:", "123"])


def pdf(caminho, linhas):
    c = canvas.Canvas(caminho)
    y = 800
    for l in linhas:
        c.drawString(40, y, l)
        y -= 16
    c.save()


def certidao(caminho, nome, cpf, nascimento="10/05/1990", cidade="Cidade Modelo", bairro="Centro", rua="Rua Teste", numero="100",
             email="fulano@exemplo.com", celular="(27) 99999-0000"):
    pdf(caminho, ["Tribunal de Exemplo", f"Nome: {nome}", f"Data de Nascimento:{nascimento} CPF: {cpf}", "-- ENDEREÇO --",
                  f"Município: {cidade} Bairro: {bairro}", f"Logradouro: {rua} Número: {numero}", "Complemento: - Não informado - CEP: 29000-000",
                  "-- CONTATO --", f"Email: {email} Telefone Fixo: - Não informado -", f"Telefone Celular: {celular}"])


class LeituraTest(SimpleTestCase):
    def test_periodo_do_certificado_nas_variacoes_de_texto(self):
        self.assertEqual(L.periodo_do_certificado("no período de 26 a 27 de junho de 2025"), (date(2025, 6, 26), date(2025, 6, 27)))
        self.assertEqual(L.periodo_do_certificado("no período de  13 e 14 de Outubro de 2025"), (date(2025, 10, 13), date(2025, 10, 14)))
        self.assertEqual(L.periodo_do_certificado("no período de 30 de maio a 02 de junho de 2025"), (date(2025, 5, 30), date(2025, 6, 2)))
        self.assertEqual(L.periodo_do_certificado("sem período aqui"), (None, None))
        self.assertEqual(L.periodo_do_certificado("no período de 31 e 29 de fevereiro de 2025"), (None, None))   # data impossível: em branco

    def test_dias_deduzidos_do_nome_da_pasta(self):
        self.assertEqual(L.dias_da_pasta("TURMA 13 E 14", 2025, 10), (date(2025, 10, 13), date(2025, 10, 14)))
        self.assertEqual(L.dias_da_pasta("10 E 11 DE ABRIL", 2026, 4), (date(2026, 4, 10), date(2026, 4, 11)))
        self.assertEqual(L.dias_da_pasta("TURMA DE GUAÇU - ES - 18 julho", 2026, 7), (date(2026, 7, 18), date(2026, 7, 18)))
        self.assertEqual(L.dias_da_pasta("CURSO - POLÍCIA CIVIL - 02-09", 2026, 9), (date(2026, 9, 2), date(2026, 9, 2)))
        self.assertEqual(L.dias_da_pasta("Turma sem datas", 2026, 9), (None, None))
        self.assertEqual(L.dias_da_pasta("TURMA 40 E 41", 2026, 2), (None, None))                  # dia 40 não existe

    def test_cpf_so_valido(self):
        self.assertEqual(L.cpf_valido("52998224725"), CPF_A)
        self.assertEqual(L.cpf_valido("111.111.111-11"), "")
        self.assertEqual(L.cpf_valido("123"), "")

    def test_ignora_temporarios_e_copias(self):
        for nome in ("~$OFICIO.docx", "CNH (1).pdf", "CNH-e.pdf (2).pdf", "Foto(3).jpeg"):
            self.assertTrue(L.ignorar(nome), nome)
        for nome in ("CNH.pdf", "CERTIFICADO - 20H.pptx", "Certidão (nova).pdf"):
            self.assertFalse(L.ignorar(nome), nome)

    def test_logradouro_e_nome(self):
        self.assertEqual(L.separar_logradouro("RUA DAS FLORES, 120 - CENTRO")[:3], ("RUA DAS FLORES", "120", "CENTRO"))
        self.assertEqual(L.separar_logradouro("Avenida Teste S/N")[:2], ("Avenida Teste", "S/N"))
        self.assertEqual(L.nome_padrao("JOAO DA SILVA  JUNIOR"), "Joao da Silva Junior")
        self.assertEqual(L.nome_confere("JOAO DA SILVA", L.chave_de_comparacao("certificamos joao da silva")), 1.0)
        self.assertLess(L.nome_confere("JOAO DA SILVA", L.chave_de_comparacao("maria souza")), 0.6)


class ComandoDeExtracaoTest(TestCase):
    def setUp(self):
        self.raiz = tempfile.mkdtemp(prefix="origem_")
        self.saida = tempfile.mkdtemp(prefix="saida_")
        self.addCleanup(shutil.rmtree, self.raiz, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.saida, ignore_errors=True)
        base = os.path.join(self.raiz, "2025", "6 - JUNHO", "TURMA 26 E 27")
        self.alunos = {}
        for mod, pasta_mod in (("FORMACAO", "FORMAÇÃO"), ("RECICLAGEM", "RECICLAGEM")):
            os.makedirs(os.path.join(base, pasta_mod), exist_ok=True)
        self.criar(base, "FORMAÇÃO", "MARIA EXEMPLO SANTOS", CPF_A, completo=True)
        self.criar(base, "RECICLAGEM", "JOSE TESTE LIMA", CPF_B, completo=False, carga="10", modalidade="RECICLAGEM EM VISTORIA VEICULAR")
        self.criar(base, "RECICLAGEM", "MARIA EXEMPLO SANTOS", CPF_A, completo=False, carga="10", modalidade="RECICLAGEM EM VISTORIA VEICULAR")  # repetida
        # lixo que deve ser ignorado
        open(os.path.join(base, "~$OFICIO.docx"), "wb").write(b"x")
        open(os.path.join(base, "FORMAÇÃO", "MARIA EXEMPLO SANTOS", "CNH (1).pdf"), "wb").write(b"x")

    def criar(self, base, pasta_mod, nome, cpf, completo, **cert):
        pasta = os.path.join(base, pasta_mod, nome)
        os.makedirs(pasta, exist_ok=True)
        certificado(os.path.join(pasta, "CERTIFICADO - 20H.pptx"), nome.title(), cpf, **cert)
        if completo:
            certidao(os.path.join(pasta, "Emissão de Certidão Negativa.pdf"), nome.title(), cpf)

    def rodar(self):
        saida = StringIO()
        call_command("extrair_alunos_antigos", self.raiz, saida=self.saida, stdout=saida)
        lerc = lambda n: list(csv.DictReader(open(os.path.join(self.saida, n), encoding="utf-8-sig"), delimiter=";"))
        return saida.getvalue(), lerc("revisao_alunos.csv"), lerc("revisao_turmas.csv")

    def hash_origem(self):
        h = {}
        for r, _, fs in os.walk(self.raiz):
            for f in fs:
                p = os.path.join(r, f)
                h[p] = (hashlib.md5(open(p, "rb").read()).hexdigest(), os.path.getmtime(p))
        return h, sorted(os.listdir(self.raiz))

    def test_nao_grava_no_banco_e_nao_altera_a_origem(self):
        antes = self.hash_origem()
        self.rodar()
        self.assertEqual((Aluno.objects.count(), Turma.objects.count()), (0, 0))
        self.assertEqual(self.hash_origem(), antes)

    def test_planilhas_com_campos_extraidos_e_datas_dos_certificados(self):
        _, alunos, turmas = self.rodar()
        self.assertEqual(len(alunos), 3)
        maria = [a for a in alunos if a["modalidade"] == "Formação"][0]
        self.assertEqual((maria["nome"], maria["cpf"], maria["data_nascimento"], maria["cidade"], maria["bairro"], maria["rua"], maria["numero"], maria["cep"]),
                         ("Maria Exemplo Santos", CPF_A, "10/05/1990", "Cidade Modelo", "Centro", "Rua Teste", "100", "29000-000"))
        self.assertEqual((maria["email"], maria["celular"], maria["carga_horaria"]), ("fulano@exemplo.com", "(27) 99999-0000", "20"))
        self.assertEqual((maria["periodo_inicio"], maria["periodo_fim"], maria["certificado_formato"]), ("26/06/2025", "27/06/2025", "pptx"))
        self.assertEqual(len(turmas), 2)                                                      # uma por modalidade
        formacao = [t for t in turmas if t["modalidade"] == "Formação"][0]
        self.assertEqual((formacao["data_inicio"], formacao["data_termino"], formacao["origem_das_datas"]), ("26/06/2025", "27/06/2025", "certificados dos alunos"))
        self.assertEqual(formacao["status_sugerido"], "Concluída")
        self.assertEqual(formacao["turma_sugerida"], "Turma 26 e 27 (06/2025) - Formação")

    def test_campos_ausentes_ficam_em_branco_e_marcados(self):
        _, alunos, _ = self.rodar()
        jose = [a for a in alunos if a["nome"] == "Jose Teste Lima"][0]
        self.assertEqual((jose["data_nascimento"], jose["celular"], jose["email"], jose["cidade"]), ("", "", "", ""))
        self.assertIn("campo faltando", jose["situacao"])
        self.assertIn("faltando:", jose["observacoes"])
        self.assertEqual(jose["cpf"], CPF_B)                                                  # o CPF do certificado vale

    def test_duplicado_e_agrupado_sem_juntar_ninguem(self):
        _, alunos, _ = self.rodar()
        marias = [a for a in alunos if a["cpf"] == CPF_A]
        self.assertEqual(len(marias), 2)
        self.assertTrue(all("possível duplicado" in a["situacao"] for a in marias))
        self.assertEqual(len({a["pessoa_grupo"] for a in marias}), 1)
        self.assertEqual([a["situacao"] for a in alunos if a["cpf"] == CPF_B][0].count("duplicado"), 0)

    def test_ignorados_nao_viram_alunos_e_aparecem_na_contagem(self):
        saida, alunos, _ = self.rodar()
        self.assertIn("Arquivos ignorados (temporários e cópias): 2", saida)
        self.assertEqual(sum(int(a["outros_arquivos"]) for a in alunos), 1)                   # só a certidão da Maria (CNH (1) ignorada)

    def test_nome_divergente_e_cpf_conflitante(self):
        base = os.path.join(self.raiz, "2025", "6 - JUNHO", "TURMA 26 E 27", "FORMAÇÃO", "PEDRO SEM RELACAO")
        os.makedirs(base)
        certificado(os.path.join(base, "CERTIFICADO - 20H.pptx"), "Outra Pessoa Totalmente Diferente", CPF_B)
        certidao(os.path.join(base, "Certidão Negativa.pdf"), "Pedro Sem Relacao", CPF_A)
        _, alunos, _ = self.rodar()
        pedro = [a for a in alunos if a["nome"] == "Pedro Sem Relacao"][0]
        self.assertIn("nome divergente", pedro["situacao"])
        self.assertIn("CPF conflitante", pedro["situacao"])
        self.assertEqual(pedro["cpf"], "")                                                    # na dúvida, em branco

    def test_sem_datas_no_certificado_usa_o_nome_da_pasta_e_pede_confirmacao(self):
        for r, _, fs in os.walk(self.raiz):
            for f in fs:
                if f.endswith(".pptx"):
                    os.remove(os.path.join(r, f))
        _, _, turmas = self.rodar()
        t = [t for t in turmas if t["modalidade"] == "Formação"][0]
        self.assertEqual((t["data_inicio"], t["data_termino"]), ("26/06/2025", "27/06/2025"))
        self.assertIn("conferir", t["origem_das_datas"])
        self.assertIn("datas a confirmar", t["situacao"])

    def test_relatorio_e_saida_nao_trazem_dados_sensiveis(self):
        saida, _, _ = self.rodar()
        relatorio = open(os.path.join(self.saida, "relatorio_extracao.txt"), encoding="utf-8").read()
        for texto in (saida, relatorio):
            for proibido in (CPF_A, CPF_B, "529982247", "Maria", "Jose", "Exemplo", "fulano@"):
                self.assertNotIn(proibido, texto)

    def test_pasta_inexistente(self):
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            call_command("extrair_alunos_antigos", os.path.join(self.raiz, "nao-existe"), saida=self.saida)

    def test_texto_que_parece_formula_e_neutralizado_no_csv(self):
        base = os.path.join(self.raiz, "2025", "6 - JUNHO", "TURMA 26 E 27", "FORMAÇÃO", "=CMD TESTE")
        os.makedirs(base)
        _, alunos, _ = self.rodar()
        self.assertTrue(any(a["nome"].startswith("'=") for a in alunos) or any("Cmd" in a["nome"] for a in alunos))
