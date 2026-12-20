"""
Etapa A de Cursos: máscaras (LGPD), datas, lista de presença e ofício de aprovados em PDF, comprovante de pagamento e
trava do certificado, situação do aluno, rotas antigas e permissões. Só dados FICTÍCIOS (CPFs gerados com dígitos válidos).
"""
import shutil
import tempfile
from datetime import date
from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader

from cadastros import comprovantes, cursos
from cadastros.dados_ficticios import _cpf
from cadastros.models import Aluno, ComprovanteAluno, EmissaoDocumento, HistoricoComprovante, Turma
from cadastros.tests.fabrica import criar_aluno, criar_turma, liberar_certificado, curso_de_teste
from cadastros.tests.test_certificados import imagem, pdf_valido
from contas.permissoes import ADMINISTRADOR, FUNCIONARIO
from regravacoes.models import ConfiguracaoEmpresa

S = Aluno.Situacao


def texto_paginas(conteudo):
    return [p.extract_text() for p in PdfReader(BytesIO(bytes(conteudo))).pages]


def mensagens(resposta):
    return " ".join(m.message for m in get_messages(resposta.wsgi_request))


class MascarasTest(TestCase):
    def test_cpf_oculta_tres_primeiros_e_dois_ultimos(self):
        for entrada in ("118.400.396-39", "11840039639", " 118 400 396 39 "):
            self.assertEqual(cursos.mascarar_cpf(entrada), "XXX.400.396-XX", entrada)

    def test_cpf_vazio_ou_malformado_nao_quebra_e_nao_vaza(self):
        self.assertEqual(cursos.mascarar_cpf(""), "")
        self.assertEqual(cursos.mascarar_cpf(None), "")
        self.assertEqual(cursos.mascarar_cpf("123"), "XXX.XXX.XXX-XX")
        self.assertEqual(cursos.mascarar_cpf("abc"), "")

    def test_identidade_troca_os_tres_ultimos_digitos(self):
        casos = {
            "MG-22.265-609": "MG-22.265-XXX",
            "328647888": "328647XXX",
            "3624395 SPTC ES": "3624XXX SPTC ES",
            "4827123": "4827XXX",
            "12": "XX",
        }
        for entrada, esperado in casos.items():
            self.assertEqual(cursos.mascarar_identidade(entrada), esperado, entrada)

    def test_identidade_mantem_o_orgao_uf_e_aceita_vazio(self):
        self.assertEqual(cursos.mascarar_identidade("1234567", "SSP/ES"), "1234XXX SSP/ES")
        self.assertEqual(cursos.mascarar_identidade("MG-22.265-609", "MG"), "MG-22.265-XXX")     # sem repetir a UF
        self.assertEqual(cursos.mascarar_identidade("", ""), "")
        self.assertEqual(cursos.mascarar_identidade(None), "")

    def test_identidade_completa_so_para_lista_de_candidatos(self):
        self.assertEqual(cursos.identidade_completa("1234567", "SSP/ES"), "1234567 SSP/ES")


class DatasTest(TestCase):
    def test_leitura_ignora_o_que_nao_e_data(self):
        self.assertEqual(cursos.ler_datas("27/11/2026, 26/11/2026, lixo, 26/11/2026"), [date(2026, 11, 26), date(2026, 11, 27)])

    def test_dias_por_extenso_e_periodo(self):
        d = [date(2026, 11, 26), date(2026, 11, 27)]
        self.assertEqual(cursos.dias_por_extenso(d), "26 e 27 de Novembro")
        self.assertEqual(cursos.periodo_curto(d), "26 e 27/11/2026")
        self.assertEqual(cursos.dias_por_extenso([date(2026, 11, 30), date(2026, 12, 1)]), "30 de Novembro e 1 de Dezembro")
        self.assertEqual(cursos.dias_por_extenso([date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27)]), "25, 26 e 27 de Novembro")
        self.assertEqual(cursos.data_por_extenso(date(2026, 11, 27)), "27 de Novembro de 2026")

    def test_sem_datas_informadas_usa_inicio_e_termino(self):
        t = Turma(nome="T", data_inicio=date(2026, 3, 2), data_termino=date(2026, 3, 4))
        self.assertEqual(cursos.datas_da_turma(t), [date(2026, 3, 2), date(2026, 3, 3), date(2026, 3, 4)])
        self.assertEqual(cursos.datas_da_turma(Turma(nome="T", data_inicio=date(2026, 3, 2))), [date(2026, 3, 2)])

    def test_texto_do_oficio_padrao_e_editado_sem_quebrar(self):
        lista = [curso_de_teste("Formação em Vistoria Veicular", 20, "CFVV"), curso_de_teste("Reciclagem em Vistoria Veicular", 10, "CRVV")]
        datas = [date(2026, 11, 26), date(2026, 11, 27)]
        texto = cursos.texto_do_oficio("", "Resolução 65/2022", lista, datas, "08:00 às 17:30", "17:40 às 18:30")
        for trecho in ("Resolução 65/2022", "26 e 27 de Novembro", "08:00 às 17:30", "17:40 às 18:30", "Curso de Formação em Vistoria Veicular", "Curso de Reciclagem em Vistoria Veicular"):
            self.assertIn(trecho, texto)
        sem_horarios = cursos.texto_do_oficio("", "Resolução 65/2022", lista, datas)
        self.assertNotIn("período de 0", sem_horarios)
        self.assertNotIn("provas", sem_horarios)
        self.assertEqual(cursos.texto_do_oficio("Aprovados em {dias}.", "x", lista, datas), "Aprovados em 26 e 27 de Novembro.")
        self.assertIn("{coisa}", cursos.texto_do_oficio("Olá {coisa} {dias}", "x", lista, datas))     # chave desconhecida fica como está
        self.assertIn("08:00", cursos.texto_do_oficio("quebrado { {dias}", "x", lista, datas, "08:00"))  # chave mal escrita: texto padrão


class BaseCursosTest(TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp(prefix="cursos_")
        self.addCleanup(shutil.rmtree, self.pasta, ignore_errors=True)
        for modelo in (ComprovanteAluno,):
            armazenamento = modelo._meta.get_field("arquivo").storage
            for atributo in ("base_location", "location"):
                armazenamento.__dict__[atributo] = self.pasta
            self.addCleanup(lambda a=armazenamento: [a.__dict__.pop(k, None) for k in ("base_location", "location")])
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user("adm")
        self.admin.groups.add(Group.objects.get(name=ADMINISTRADOR))
        self.func = usuarios.create_user("func")
        self.func.groups.add(Group.objects.get(name=FUNCIONARIO))
        cfg = ConfiguracaoEmpresa.obter()
        cfg.razao_social, cfg.cnpj = "Empresa de Teste Ltda", "11.222.333/0001-81"
        cfg.endereco, cfg.cidade = "Rua de Teste, 1, Centro, Cidade Teste - UF", "Cidade Teste, UF"
        cfg.instrutor_nome, cfg.instrutor_cargo = "Instrutor de Teste", "Instrutor"
        cfg.save()
        self.formacao = curso_de_teste("Formação em Vistoria Veicular", 20, "CFVV")
        self.reciclagem = curso_de_teste("Reciclagem em Vistoria Veicular", 10, "CRVV")
        self.turma = criar_turma("Turma de Teste", data_inicio=date(2026, 11, 26), data_termino=date(2026, 11, 27))
        self.client.force_login(self.admin)

    def aluno(self, nome, i=1, turma=None, **extra):
        curso = self.formacao if i % 2 else self.reciclagem
        dados = {"cpf": _cpf(f"{400000000 + i * 1237:09d}"), "identidade": f"{2000000 + i * 111}", "identidade_orgao": "SSP/ES",
                 "curso": curso, "carga_horaria": curso.carga_horaria}
        dados.update(extra)
        return criar_aluno(nome, turma=turma or self.turma, **dados)


class ListaDeAprovadosTest(BaseCursosTest):
    def setUp(self):
        super().setUp()
        self.ap1 = self.aluno("Zeca Aprovado Teste", 1, situacao=S.APROVADO)
        self.ap2 = self.aluno("Ana Aprovada Teste", 2, situacao=S.APROVADO)
        self.rep = self.aluno("Bruno Reprovado Teste", 3, situacao=S.REPROVADO)
        self.ins = self.aluno("Carla Inscrita Teste", 4, situacao=S.INSCRITO)
        self.can = self.aluno("Davi Cancelado Teste", 5, situacao=S.CANCELADO)
        self.url = reverse("turma_oficio_aprovados", args=[self.turma.pk])

    def pdf(self, **parametros):
        resposta = self.client.get(self.url, parametros)
        self.assertEqual(resposta.status_code, 200, mensagens(resposta))
        return resposta

    def test_so_alunos_aprovados_entram_em_ordem_alfabetica(self):
        Aluno.objects.update(curso=self.formacao)           # no mesmo curso: uma só ordem alfabética
        texto = " ".join(texto_paginas(self.pdf().content))
        self.assertIn("Ana Aprovada Teste".upper() if "ANA" in texto else "Ana Aprovada Teste", texto)
        self.assertIn("Zeca Aprovado Teste", texto)
        for fora in ("Reprovado", "Inscrita", "Cancelado"):
            self.assertNotIn(fora, texto)
        self.assertLess(texto.index("Ana Aprovada"), texto.index("Zeca Aprovado"))

    def test_dados_chegam_mascarados_e_o_cpf_completo_nunca_entra_no_pdf(self):
        conteudo = self.pdf().content
        texto = " ".join(texto_paginas(conteudo))
        self.assertIn(cursos.mascarar_cpf(self.ap1.cpf), texto)
        self.assertIn("XXX", texto)
        completo = self.ap1.cpf
        self.assertNotIn(completo, texto)
        self.assertNotIn(completo.replace(".", "").replace("-", ""), texto)
        self.assertNotIn(self.ap1.identidade, texto)
        self.assertIn(cursos.mascarar_identidade(self.ap1.identidade, "SSP/ES"), texto)
        self.assertNotIn(self.ap1.cpf.encode(), conteudo)

    def test_conteudo_do_oficio(self):
        resposta = self.pdf(data="2026-11-27", horario_aulas="08:00 às 17:30", horario_provas="17:40 às 18:30")
        texto = " ".join(" ".join(texto_paginas(resposta.content)).split())     # o título quebra em 2 linhas
        for trecho in ("Empresa de Teste Ltda", "CNPJ: 11.222.333/0001-81", "Cidade Teste, UF 27 de Novembro de 2026",
                       "FORMAÇÃO EM VISTORIA VEICULAR E RECICLAGEM EM VISTORIA VEICULAR", "Resolução 65/2022",
                       "26 e 27 de Novembro", "08:00 às 17:30", "17:40 às 18:30", "26 e 27/11/2026", "CFVV", "CRVV",
                       "Nos termos,", "Pede deferimento.", "Instrutor de Teste"):
            self.assertIn(trecho, texto)

    def test_cabecalhos_sem_cache_e_registro_de_auditoria_sem_dados_pessoais(self):
        resposta = self.pdf()
        self.assertEqual(resposta["Cache-Control"], "private, no-store")
        self.assertEqual(resposta["Content-Type"], "application/pdf")
        emissao = EmissaoDocumento.objects.get()
        self.assertEqual((emissao.tipo, emissao.usuario, emissao.total_alunos, emissao.turma), ("aprovados", self.admin, 2, self.turma))
        registrado = f"{emissao.detalhe} {emissao.get_tipo_display()}"
        for pessoal in (self.ap1.cpf, self.ap1.nome, self.ap1.identidade):
            self.assertNotIn(pessoal, registrado)

    def test_sem_aprovados_avisa_e_nao_gera(self):
        Aluno.objects.filter(situacao=S.APROVADO).update(situacao=S.INSCRITO)
        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 302)
        self.assertIn("Nenhum aluno com a situação Aprovado", mensagens(resposta))
        self.assertEqual(EmissaoDocumento.objects.count(), 0)

    def test_sem_dados_da_empresa_avisa_o_que_falta(self):
        ConfiguracaoEmpresa.objects.update(razao_social="", instrutor_nome="")
        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 302)
        self.assertIn("razão social", mensagens(resposta))
        self.assertIn("instrutor", mensagens(resposta))

    def test_alunos_sem_identidade_ou_cpf_nao_quebram(self):
        Aluno.objects.filter(pk=self.ap1.pk).update(identidade="", identidade_orgao="", cpf=None)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_so_o_administrador_emite(self):
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        with override_settings(ACESSO_POR_PERFIL={ADMINISTRADOR: "todos", FUNCIONARIO: ("clientes", "cursos")}):
            self.assertEqual(self.client.get(self.url).status_code, 403)            # permissão fina continua barrando
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)                # sem login: vai para o login
        self.assertEqual(EmissaoDocumento.objects.count(), 0)

    def test_data_do_oficio_padrao_e_hoje(self):
        from django.utils import timezone
        texto = " ".join(texto_paginas(self.pdf().content))
        self.assertIn(cursos.data_por_extenso(timezone.localdate()), texto)


class ListaDePresencaTest(BaseCursosTest):
    def url(self, turma=None):
        return reverse("turma_lista_presenca", args=[(turma or self.turma).pk])

    def test_so_ativos_em_ordem_alfabetica_com_cpf_completo_e_empresa(self):
        self.aluno("Zeca Presente Teste", 1, empresa="Empresa Zeta Fictícia")
        self.aluno("Ana Presente Teste", 2, situacao=S.REPROVADO)           # reprovado e ausente continuam na lista
        self.aluno("Beto Ausente Teste", 3, situacao=S.AUSENTE)
        self.aluno("Davi Cancelado Teste", 4, situacao=S.CANCELADO)
        self.aluno("Érica Acento Teste", 5)
        resposta = self.client.get(self.url())
        self.assertEqual(resposta.status_code, 200)
        texto = " ".join(texto_paginas(resposta.content))
        self.assertNotIn("Cancelado", texto)
        self.assertIn("Lista de Presença (4)", texto)
        self.assertIn("Empresa Zeta Fictícia", texto)
        self.assertIn(Aluno.objects.get(nome__startswith="Zeca").cpf, texto)            # CPF completo (assinatura)
        ordem = [texto.index(n) for n in ("Ana Presente", "Beto Ausente", "Érica Acento", "Zeca Presente")]
        self.assertEqual(ordem, sorted(ordem))
        self.assertIn("Instrutor de Teste", texto)

    def test_turma_grande_repete_cabecalho_em_todas_as_paginas_e_numera(self):
        for i in range(45):
            self.aluno(f"Aluno Grande Teste {i + 1:02d}", i + 1)
        resposta = self.client.get(self.url(), {"dia": "2026-11-27"})
        paginas = texto_paginas(resposta.content)
        self.assertGreaterEqual(len(paginas), 2)
        for n, pagina in enumerate(paginas, 1):
            self.assertIn("Empresa de Teste Ltda", pagina, n)
            self.assertIn("CNPJ: 11.222.333/0001-81", pagina, n)
            self.assertIn("Rua de Teste, 1", pagina, n)
            self.assertIn("Lista de Presença (45)", pagina, n)
            self.assertIn("Turma de Teste · 27/11/2026", pagina, n)
            self.assertIn("RECICLAGEM EM VISTORIA VEICULAR", pagina, n)
            self.assertIn(f"Página {n} de {len(paginas)}", pagina, n)
            self.assertIn("Emitido em", pagina, n)
        corpo = " ".join(paginas)
        self.assertIn("Aluno Grande Teste 45", corpo)
        self.assertEqual(corpo.count("Instrutor de Teste"), 1)           # assinatura do instrutor só na última página
        self.assertIn("Instrutor de Teste", paginas[-1])

    def test_turma_de_um_aluno_e_turma_vazia(self):
        self.aluno("Aluno Unico Teste", 1)
        paginas = texto_paginas(self.client.get(self.url()).content)
        self.assertEqual(len(paginas), 1)
        self.assertIn("Lista de Presença (1)", paginas[0])
        vazia = criar_turma("Turma Vazia")
        self.assertEqual(self.client.get(self.url(vazia)).status_code, 200)

    def test_seletor_de_dia_vai_para_o_cabecalho_e_padrao_e_o_primeiro_dia(self):
        self.aluno("Aluno Unico Teste", 1)
        self.assertIn("26/11/2026 a 27/11/2026", " ".join(texto_paginas(self.client.get(self.url()).content)))   # período inteiro
        self.assertIn("27/11/2026", " ".join(texto_paginas(self.client.get(self.url(), {"dia": "2026-11-27"}).content)))
        pagina = self.client.get(reverse("turma_detalhe", args=[self.turma.pk]))
        self.assertContains(pagina, 'name="dia"')
        self.assertContains(pagina, "27/11/2026")

    def test_sem_cache_auditoria_e_permissao(self):
        self.aluno("Aluno Unico Teste", 1)
        resposta = self.client.get(self.url())
        self.assertEqual(resposta["Cache-Control"], "private, no-store")
        e = EmissaoDocumento.objects.get()
        self.assertEqual((e.tipo, e.usuario, e.total_alunos), ("presenca", self.admin, 1))
        self.assertNotIn("Aluno Unico", e.detalhe)
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_botoes_so_para_o_administrador_na_tela_da_turma(self):
        self.aluno("Aluno Unico Teste", 1, situacao=S.APROVADO)
        pagina = self.client.get(reverse("turma_detalhe", args=[self.turma.pk]))
        self.assertContains(pagina, "Lista de presença")
        self.assertContains(pagina, "Lista de aprovados")
        self.assertContains(self.client.get(reverse("turma_lista")), "Cursos · Turmas")
        self.client.force_login(self.func)
        with override_settings(ACESSO_POR_PERFIL={ADMINISTRADOR: "todos", FUNCIONARIO: ("clientes", "cursos")}):
            self.assertNotContains(self.client.get(reverse("turma_detalhe", args=[self.turma.pk])), "Lista de presença")


class SituacaoDoAlunoTest(BaseCursosTest):
    def test_novo_aluno_comeca_como_inscrito_e_cadastros_antigos_ficam_inscritos(self):
        self.assertEqual(self.aluno("Aluno Novo Teste", 1).situacao, S.INSCRITO)

    def test_filtros_da_turma_por_situacao_e_comprovante(self):
        a = self.aluno("Ana Teste Filtro", 1, situacao=S.APROVADO)
        self.aluno("Beto Teste Filtro", 2, situacao=S.REPROVADO)
        liberar_certificado(a)
        url = reverse("turma_detalhe", args=[self.turma.pk])
        r = self.client.get(url, {"situacao": "aprovado"})
        self.assertEqual([x.nome for x in r.context["alunos"]], ["Ana Teste Filtro"])
        self.assertContains(r, "Mostrando 1 de 2")
        r = self.client.get(url, {"comprovante": "pendente"})
        self.assertEqual([x.nome for x in r.context["alunos"]], ["Beto Teste Filtro"])
        self.assertContains(r, "Pendente")                                   # texto, não só cor
        r = self.client.get(url, {"comprovante": "anexado"})
        self.assertEqual([x.nome for x in r.context["alunos"]], ["Ana Teste Filtro"])

    def test_formulario_do_aluno_traz_identidade_empresa_e_situacao(self):
        pagina = self.client.get(reverse("aluno_novo"))
        for campo in ("identidade", "identidade_orgao", "empresa", "situacao"):
            self.assertContains(pagina, f'name="{campo}"')


class ComprovanteTest(BaseCursosTest):
    def setUp(self):
        super().setUp()
        self.a = self.aluno("Maria Comprovante Teste", 1, situacao=S.APROVADO)

    def enviar(self, conteudo, nome="comprovante.pdf", tipo="application/pdf", aluno=None):
        return self.client.post(reverse("aluno_comprovante_anexar", args=[(aluno or self.a).pk]),
                                {"arquivo": SimpleUploadedFile(nome, conteudo, content_type=tipo)}, follow=True)

    def test_aceita_pdf_jpg_e_png(self):
        self.assertContains(self.enviar(pdf_valido()), "Comprovante anexado")
        self.assertEqual(ComprovanteAluno.objects.get().content_type, "application/pdf")
        self.enviar(imagem("JPEG"), "c.jpg", "image/jpeg")
        self.assertEqual(ComprovanteAluno.objects.get().content_type, "image/jpeg")           # trocou (um por aluno)
        outro = self.aluno("Outra Pessoa Teste", 2)
        self.enviar(imagem("PNG"), "c.png", "image/png", aluno=outro)
        self.assertEqual(ComprovanteAluno.objects.count(), 2)

    def test_rejeita_conteudo_invalido_mesmo_com_extensao_enganosa(self):
        for conteudo, nome in ((b"MZ\x90\x00 programa", "virus.pdf"), (b"texto qualquer", "comp.pdf"),
                               (b"GIF89a" + b"0" * 20, "c.png"), (b"PK\x03\x04 docx", "c.pdf"), (b"%PDF-1.4 quebrado sem fim", "c.pdf")):
            self.assertContains(self.enviar(conteudo, nome), "Envie o comprovante em PDF, JPEG ou PNG")
        self.assertFalse(ComprovanteAluno.objects.exists())

    def test_rejeita_arquivo_acima_do_limite(self):
        with mock_limite(100):
            self.assertContains(self.enviar(pdf_valido()), "Arquivo muito grande")
        self.assertFalse(ComprovanteAluno.objects.exists())

    def test_foto_perde_os_metadados_exif(self):
        from PIL import Image
        imagem_exif = Image.new("RGB", (40, 30), "white")
        exif = Image.Exif()
        exif[0x010F] = "Camera Ficticia"
        saida = BytesIO()
        imagem_exif.save(saida, "JPEG", exif=exif)
        self.assertIn(b"Camera Ficticia", saida.getvalue())
        self.enviar(saida.getvalue(), "foto.jpg", "image/jpeg")
        guardado = ComprovanteAluno.objects.get().arquivo.open("rb").read()
        self.assertNotIn(b"Camera Ficticia", guardado)

    def test_nome_do_arquivo_nao_e_adivinhavel(self):
        self.enviar(pdf_valido(), "comprovante-da-maria.pdf")
        nome = ComprovanteAluno.objects.get().arquivo.name
        self.assertNotIn("maria", nome.lower())
        self.assertRegex(nome, r"^comprovantes/\d{4}/\d{2}/[0-9a-f]{32}\.pdf$")

    def test_download_protegido_por_login_e_permissao_e_sem_cache(self):
        self.enviar(pdf_valido())
        url = reverse("aluno_comprovante_baixar", args=[self.a.pk])
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta["Cache-Control"], "private, no-store")
        self.assertTrue(b"".join(resposta.streaming_content).startswith(b"%PDF-"))
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("aluno_comprovante_anexar", args=[self.a.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("aluno_comprovante_remover", args=[self.a.pk])).status_code, 403)
        self.client.logout()
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        self.assertFalse(ComprovanteAluno.objects.get().arquivo.url.startswith("http"))      # nenhum link público

    def test_historico_registra_anexou_trocou_baixou_e_removeu(self):
        self.enviar(pdf_valido("um"))
        self.enviar(pdf_valido("dois"))
        self.client.get(reverse("aluno_comprovante_baixar", args=[self.a.pk]))
        self.client.post(reverse("aluno_comprovante_remover", args=[self.a.pk]))
        acoes = list(HistoricoComprovante.objects.order_by("id").values_list("acao", "usuario__username"))
        self.assertEqual(acoes, [("anexado", "adm"), ("trocado", "adm"), ("baixado", "adm"), ("removido", "adm")])
        self.assertFalse(ComprovanteAluno.objects.exists())

    def test_trocar_apaga_o_arquivo_antigo_do_armazenamento(self):
        self.enviar(pdf_valido("um"))
        antigo = ComprovanteAluno.objects.get().arquivo.name
        storage = ComprovanteAluno._meta.get_field("arquivo").storage
        self.assertTrue(storage.exists(antigo))
        with self.captureOnCommitCallbacks(execute=True):
            self.enviar(pdf_valido("dois"))
        self.assertFalse(storage.exists(antigo))


def mock_limite(bytes_):
    from unittest import mock
    return mock.patch.object(comprovantes, "limite_bytes", lambda: bytes_)


class TravaDoCertificadoTest(BaseCursosTest):
    def setUp(self):
        super().setUp()
        self.a = self.aluno("Maria Certificado Teste", 1, situacao=S.APROVADO)
        self.url = reverse("aluno_certificado_baixar", args=[self.a.pk])
        self.client.post(reverse("aluno_certificado_anexar", args=[self.a.pk]),
                         {"arquivo": SimpleUploadedFile("c.pdf", pdf_valido(), content_type="application/pdf")})
        self.assertTrue(hasattr(Aluno.objects.get(pk=self.a.pk), "certificado"))

    def anexar_comprovante(self):
        self.client.post(reverse("aluno_comprovante_anexar", args=[self.a.pk]),
                         {"arquivo": SimpleUploadedFile("p.pdf", pdf_valido(), content_type="application/pdf")})

    def test_sem_comprovante_botao_desativado_com_explicacao_e_url_direta_bloqueada(self):
        pagina = self.client.get(reverse("aluno_detalhe", args=[self.a.pk]))
        self.assertContains(pagina, "Falta comprovante de pagamento.")
        self.assertContains(pagina, "disabled")
        self.assertNotContains(pagina, f'href="{self.url}"')
        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 403)
        self.assertIn("Falta comprovante", resposta.content.decode())
        turma = self.client.get(reverse("turma_detalhe", args=[self.turma.pk]))
        self.assertContains(turma, "Falta comprovante de pagamento.")
        self.assertNotContains(turma, f'href="{self.url}"')

    def test_com_comprovante_e_aprovado_libera_e_ao_remover_bloqueia_de_novo(self):
        self.anexar_comprovante()
        pagina = self.client.get(reverse("aluno_detalhe", args=[self.a.pk]))
        self.assertContains(pagina, f'href="{self.url}"')
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.post(reverse("aluno_comprovante_remover", args=[self.a.pk]))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertContains(self.client.get(reverse("aluno_detalhe", args=[self.a.pk])), "Falta comprovante")

    def test_com_a_exigencia_ligada_exige_aprovado_e_avisa_o_que_falta(self):
        cfg = ConfiguracaoEmpresa.obter()
        cfg.exigir_aprovado_certificado = True
        cfg.save()
        self.anexar_comprovante()
        Aluno.objects.filter(pk=self.a.pk).update(situacao=S.REPROVADO)
        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 403)
        self.assertIn("Não aprovado", resposta.content.decode())
        self.assertNotIn("comprovante", resposta.content.decode().lower())          # só falta a aprovação
        Aluno.objects.filter(pk=self.a.pk).update(situacao=S.INSCRITO)
        self.client.post(reverse("aluno_comprovante_remover", args=[self.a.pk]))
        texto = self.client.get(self.url).content.decode()
        self.assertIn("comprovante", texto)
        self.assertIn("Não aprovado", texto)                                              # faltam os dois requisitos

    def test_bloqueio_nao_gera_historico_de_download(self):
        from cadastros.models import HistoricoCertificado
        self.client.get(self.url)
        self.assertFalse(HistoricoCertificado.objects.filter(acao="baixado").exists())


class CursosRotasEPermissoesTest(BaseCursosTest):
    def test_rotas_antigas_redirecionam_com_busca_e_filtros(self):
        turma_url = reverse("turma_lista")
        self.assertEqual(turma_url, "/cursos/turmas/")
        r = self.client.get("/alunos/turmas/?q=teste&status=planejada")
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r["Location"], "/cursos/turmas/?q=teste&status=planejada")
        r = self.client.get("/alunos/", follow=True)
        self.assertEqual(r.redirect_chain[0][1], 301)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get(f"/alunos/turmas/{self.turma.pk}/").status_code, 301)

    def test_menu_e_titulos_chamam_cursos_com_sub_abas(self):
        pagina = self.client.get(reverse("turma_lista"))
        self.assertContains(pagina, '<span class="menu__rotulo">Cursos</span>', html=False)
        self.assertNotContains(pagina, '<span class="menu__rotulo">Alunos</span>', html=False)
        self.assertContains(pagina, 'aria-label="Seções de Cursos"')
        self.assertContains(pagina, "Nova turma")
        aluno = self.client.get(reverse("aluno_lista"))
        self.assertContains(aluno, "Novo aluno")
        self.assertContains(aluno, "Cursos · Alunos")

    def test_funcionario_continua_sem_acesso_a_cursos_nem_as_rotas_antigas(self):
        self.client.force_login(self.func)
        for caminho in ("/cursos/turmas/", "/cursos/", "/alunos/", "/alunos/turmas/"):
            self.assertEqual(self.client.get(caminho).status_code, 403, caminho)
        self.assertNotContains(self.client.get(reverse("vip_lista")), '<span class="menu__rotulo">Cursos</span>', html=False)

    def test_migracao_nao_alterou_dados_existentes(self):
        a = self.aluno("Aluno Antigo Teste", 1)
        a.refresh_from_db()
        self.assertEqual((a.empresa, a.situacao), ("", "inscrito"))
        self.assertEqual(ConfiguracaoEmpresa.obter().texto_resolucao, "Resolução 65/2022")

    def test_empresa_traz_os_campos_de_cursos_e_so_o_administrador_edita(self):
        pagina = self.client.get(reverse("empresa"))
        for campo in ("instrutor_nome", "instrutor_cargo", "texto_resolucao", "texto_oficio"):
            self.assertContains(pagina, f'name="{campo}"')
        self.client.force_login(self.func)
        self.assertEqual(self.client.get(reverse("empresa")).status_code, 403)
