from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone

from contas.historico_base import HistoricoBase
from vip_preparacao.armazenamento import armazenamento_documentos, armazenamento_fotos

from . import textos
from .validators import (
    CaminhoUpload,
    formatar_cep,
    formatar_cpf,
    mascarar_cpf_cnpj,
    normalizar_placa,
    validar_cep,
    validar_cpf,
    validar_cpf_cnpj,
    validar_documento,
    validar_foto,
    validar_placa,
)


class Cliente(models.Model):
    nome = models.CharField("nome", max_length=150)
    cpf_cnpj = models.CharField(
        "CPF/CNPJ", max_length=18, blank=True, validators=[validar_cpf_cnpj],
        help_text="Opcional. Pode digitar com ou sem pontos e traços.",
    )
    telefone = models.CharField("telefone", max_length=20, blank=True)
    whatsapp = models.CharField("WhatsApp", max_length=20, blank=True)
    email = models.EmailField("e-mail", blank=True)
    observacoes = models.TextField("observações", blank=True)
    data_cadastro = models.DateField("data de cadastro", default=date.today)

    class Meta:
        verbose_name = "cliente"
        verbose_name_plural = "clientes"
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("cliente_detalhe", args=[self.pk])

    @property
    def cpf_cnpj_mascarado(self):
        return mascarar_cpf_cnpj(self.cpf_cnpj)


class Origem(models.TextChoices):
    MANUAL = "manual", "Cadastro manual"
    IMPORTADO = "importado", "Importado"


class TipoCurso(models.TextChoices):
    FORMACAO = "formacao", "Formação"
    RECICLAGEM = "reciclagem", "Reciclagem"
    AMBOS = "ambos", "Formação e Reciclagem"


class Turma(models.Model):
    class Status(models.TextChoices):
        PLANEJADA = "planejada", "Planejada"
        EM_ANDAMENTO = "em_andamento", "Em andamento"
        CONCLUIDA = "concluida", "Concluída"
        CANCELADA = "cancelada", "Cancelada"

    nome = models.CharField(
        "nome/código", max_length=100, unique=True,
        error_messages={"unique": "Já existe uma turma com este nome."}, help_text="Ex.: Turma 01/2026.",
    )
    curso = models.ForeignKey(
        "servicos.TipoServico", verbose_name="curso (tipo de serviço)", null=True, blank=True,
        on_delete=models.PROTECT, related_name="turmas",
        limit_choices_to={"categoria": "capacitacao"},
        help_text="Escolha um tipo de serviço de Capacitação ou descreva o curso no campo abaixo.",
    )
    curso_outro = models.CharField("curso (texto livre)", max_length=120, blank=True)
    data_inicio = models.DateField("data de início")
    data_termino = models.DateField("data de término", null=True, blank=True)
    datas_aproximadas = models.BooleanField(
        "datas aproximadas", default=False, help_text="Marque para turmas antigas, cujas datas não são exatas.")
    dias_horario = models.CharField("dias e horário", max_length=150, blank=True, help_text="Ex.: Seg. a sex., 19h às 22h.")
    carga_horaria = models.PositiveSmallIntegerField("carga horária (horas)", null=True, blank=True)
    instrutor = models.CharField("instrutor", max_length=120, blank=True)
    local = models.CharField("local", max_length=150, blank=True)
    vagas = models.PositiveSmallIntegerField("número de vagas", null=True, blank=True)
    # Cursos: o que vai nas listas em PDF (todos opcionais; turmas antigas continuam como estavam).
    tipo_curso = models.CharField("tipo de curso", max_length=12, choices=TipoCurso.choices, blank=True)
    datas_curso = models.CharField(
        "datas do curso", max_length=200, blank=True,
        help_text="Dias de aula, separados por vírgula (ex.: 26/11/2026, 27/11/2026). Em branco: do início ao término.")
    horario_aulas = models.CharField("horário das aulas", max_length=40, blank=True, help_text="Ex.: 08:00 às 17:30.")
    horario_provas = models.CharField("horário das provas", max_length=40, blank=True, help_text="Ex.: 17:40 às 18:30.")
    status = models.CharField("status", max_length=14, choices=Status.choices, default=Status.PLANEJADA)
    observacoes = models.TextField("observações", blank=True)
    provisoria = models.BooleanField("turma provisória", default=False, editable=False)
    origem = models.CharField("origem", max_length=10, choices=Origem.choices, default=Origem.MANUAL, editable=False)
    importado_em = models.DateField("data da importação", null=True, blank=True, editable=False)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="criada por", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    criado_em = models.DateTimeField("criada em", auto_now_add=True)
    atualizado_em = models.DateTimeField("alterada em", auto_now=True)

    class Meta:
        verbose_name = "turma"
        verbose_name_plural = "turmas"
        ordering = ["-data_inicio", "nome"]
        permissions = [("emitir_documento_turma", "Pode emitir a lista de presença e a lista de aprovados em PDF")]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("turma_detalhe", args=[self.pk])

    @property
    def curso_nome(self):
        return self.curso.nome if self.curso_id else self.curso_outro

    @property
    def aviso_datas(self):
        """Texto de aviso (nunca bloqueia) quando o status escolhido não combina com as datas."""
        hoje = timezone.localdate()
        S = self.Status
        if self.status == S.EM_ANDAMENTO and self.data_inicio and self.data_inicio > hoje:
            return "Marcada como em andamento, mas a data de início ainda não chegou."
        if self.status == S.CONCLUIDA and self.data_termino and self.data_termino > hoje:
            return "Marcada como concluída, mas a data de término ainda não chegou."
        if self.status == S.PLANEJADA and self.data_inicio and self.data_inicio <= hoje:
            return "Marcada como planejada, mas a data de início já passou."
        return ""

    def clean(self):
        if self.data_inicio and self.data_termino and self.data_termino < self.data_inicio:
            raise ValidationError({"data_termino": "A data de término não pode ser anterior à data de início."})


class Aluno(models.Model):
    class Situacao(models.TextChoices):
        INSCRITO = "inscrito", "Inscrito"
        APROVADO = "aprovado", "Aprovado"
        REPROVADO = "reprovado", "Reprovado"
        AUSENTE = "ausente", "Ausente"
        CANCELADO = "cancelado", "Cancelado"
        INTERESSADO = "interessado", "Interessado"      # ainda não confirmado: fora das listas e sem certificado

    class Sexo(models.TextChoices):
        FEMININO = "F", "Feminino"
        MASCULINO = "M", "Masculino"

    # Campos dos documentos enviados: (nome do campo, rótulo exibido)
    DOCUMENTOS = [
        ("foto", "Foto do aluno"),
        ("antecedentes_criminais", "Antecedentes criminais"),
        ("certidao_negativa", "Certidão negativa"),
        ("conclusao_ensino_medio", "Conclusão do ensino médio"),
        ("documento_identificacao", "CPF, RG ou CNH"),
    ]

    nome = models.CharField("nome", max_length=150)
    # Obrigatório em cadastros novos; nulo apenas para alunos antigos (anteriores a esta versão).
    cpf = models.CharField(
        "CPF", max_length=14, unique=True, null=True, validators=[validar_cpf],
        error_messages={"unique": "Já existe um aluno cadastrado com este CPF."},
        help_text="Pode digitar com ou sem pontos e traço.",
    )
    identidade = models.CharField("identidade (RG)", max_length=30, blank=True, help_text="Número do RG, como está no documento.")
    identidade_orgao = models.CharField("órgão emissor/UF", max_length=20, blank=True, help_text="Ex.: SSP/ES.")
    empresa = models.CharField("empresa em que trabalha", max_length=120, blank=True)
    # O curso é do aluno (a turma pode misturar cursos). Obrigatório no formulário; vazio só em cadastros antigos.
    curso = models.ForeignKey(
        "servicos.TipoServico", verbose_name="curso", null=True, blank=True, on_delete=models.PROTECT,
        related_name="alunos_do_curso", limit_choices_to={"categoria": "capacitacao"})
    carga_horaria = models.PositiveSmallIntegerField("carga horária (horas)", null=True, blank=True)
    situacao = models.CharField("situação na turma", max_length=12, choices=Situacao.choices, default="inscrito")
    email = models.EmailField("e-mail", blank=True)
    data_nascimento = models.DateField("data de nascimento", null=True)
    sexo = models.CharField("sexo", max_length=1, choices=Sexo.choices, default="")
    celular = models.CharField("celular", max_length=20)
    # "endereco" guarda a rua/logradouro (só o rótulo mudou; os dados continuam os mesmos).
    endereco = models.CharField("rua/logradouro", max_length=255, default="")
    cep = models.CharField("CEP", max_length=9, default="", validators=[validar_cep])
    observacoes = models.TextField("observações", blank=True)
    data_cadastro = models.DateField("data de cadastro", default=date.today)
    numero = models.CharField("número", max_length=15, blank=True, help_text="Número da residência (ex.: 120 ou S/N).")
    bairro = models.CharField("bairro", max_length=80, blank=True)
    cidade = models.CharField("cidade", max_length=80, blank=True)
    turma = models.ForeignKey(
        "cadastros.Turma", verbose_name="turma", on_delete=models.PROTECT, related_name="alunos",
        help_text="Todo aluno pertence a uma turma.",
    )
    # Preparação para a importação dos alunos antigos (a importação em si ainda não existe).
    origem = models.CharField("origem do cadastro", max_length=10, choices=Origem.choices, default=Origem.MANUAL, editable=False)
    importado_em = models.DateField("data da importação", null=True, blank=True, editable=False)

    # Cobrança do curso. O valor é COPIADO do curso no cadastro (mudar o preço do serviço depois não altera o aluno).
    # Só o Administrador altera. Zero (cortesia) não gera recebimento nem devedor.
    valor_curso = models.DecimalField(
        "valor do curso (R$)", max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.00"), "O valor não pode ser negativo.")],
        help_text="Vem do curso. Altere só para dar desconto; zero = cortesia (sem cobrança).")
    # Alunos que já existiam antes da cobrança no sistema ficam FALSE (a migração só cria a coluna com esse padrão do banco):
    # foram pagos e controlados fora do sistema. Cadastros novos nascem TRUE.
    cobranca_ativa = models.BooleanField(
        "cobrar no sistema", default=True, db_default=False,
        help_text="Desmarcado = histórico: o curso foi pago e controlado fora do sistema (não vira devedor nem recebimento).")
    # O serviço de capacitação que carrega o recebimento deste aluno (criado só quando o pagamento é registrado).
    atendimento_curso = models.OneToOneField(
        "atendimentos.Atendimento", verbose_name="atendimento do curso", null=True, blank=True, editable=False,
        on_delete=models.SET_NULL, related_name="aluno_do_curso")

    # Documentos (PDF, JPG ou PNG, até 5 MB). Opcionais: podem ser anexados depois.
    foto = models.FileField(
        "foto do aluno", upload_to=CaminhoUpload("fotos"), storage=armazenamento_documentos, blank=True, validators=[validar_foto],
        help_text="JPG ou PNG, até 5 MB.",
    )
    antecedentes_criminais = models.FileField(
        "antecedentes criminais", upload_to=CaminhoUpload("antecedentes"), storage=armazenamento_documentos, blank=True,
        validators=[validar_documento], help_text="PDF, JPG ou PNG, até 5 MB.",
    )
    certidao_negativa = models.FileField(
        "certidão negativa", upload_to=CaminhoUpload("certidoes"), storage=armazenamento_documentos, blank=True,
        validators=[validar_documento], help_text="PDF, JPG ou PNG, até 5 MB.",
    )
    conclusao_ensino_medio = models.FileField(
        "conclusão do ensino médio", upload_to=CaminhoUpload("ensino_medio"), storage=armazenamento_documentos, blank=True,
        validators=[validar_documento], help_text="PDF, JPG ou PNG, até 5 MB.",
    )
    documento_identificacao = models.FileField(
        "CPF, RG ou CNH", upload_to=CaminhoUpload("identificacao"), storage=armazenamento_documentos, blank=True,
        validators=[validar_documento], help_text="PDF, JPG ou PNG, até 5 MB.",
    )

    class Meta:
        verbose_name = "aluno"
        verbose_name_plural = "alunos"
        ordering = ["nome"]
        permissions = [
            ("anexar_certificado", "Pode anexar, trocar e remover certificados de alunos"),
            ("baixar_certificado", "Pode baixar certificados de alunos"),
            ("exportar_alunos", "Pode exportar a lista de alunos em CSV"),
            ("anexar_comprovante", "Pode anexar, trocar, remover e baixar o comprovante de pagamento do aluno"),
            ("ver_historico_aluno", "Pode ver o histórico de movimentações do aluno"),
        ]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("aluno_detalhe", args=[self.pk])

    @property
    def ativo_na_turma(self):
        return self.situacao != self.Situacao.CANCELADO

    @property
    def identidade_mascarada(self):
        from .cursos import mascarar_identidade
        return mascarar_identidade(self.identidade, self.identidade_orgao) if self.identidade else ""

    @property
    def tem_comprovante(self):
        return hasattr(self, "comprovante")

    @property
    def cpf_mascarado(self):
        return mascarar_cpf_cnpj(self.cpf) if self.cpf else ""

    @property
    def pagamento_curso(self):
        """Chave da situação do pagamento do curso: "pago", "a_receber" ou "sem_cobranca" (ver cadastros/cobranca.py)."""
        from . import cobranca
        return cobranca.situacao(self)

    @property
    def pagamento_curso_texto(self):
        from . import cobranca
        return cobranca.TEXTOS[cobranca.situacao(self)]

    @property
    def situacao_documentos(self):
        """Lista de (campo, rótulo, enviado?) para mostrar o que falta anexar."""
        return [(campo, rotulo, bool(getattr(self, campo))) for campo, rotulo in self.DOCUMENTOS]

    def clean(self):
        # Guarda CPF e CEP sempre formatados (evita duplicidade por máscara diferente).
        # Cidade e bairro: padronizados e sem duplicar grafias ("Serra" e "serra").
        self.cidade = textos.canonico(Aluno, "cidade", self.cidade, self.pk)
        self.bairro = textos.canonico(Aluno, "bairro", self.bairro, self.pk)
        self.numero = (self.numero or "").strip()
        if self.cpf:
            self.cpf = formatar_cpf(self.cpf)
        if self.cep:
            self.cep = formatar_cep(self.cep)

    def save(self, *args, **kwargs):
        # Cadastro novo com cobrança: o valor do curso é copiado do serviço (vale para tela, importação e comandos).
        if self._state.adding and self.cobranca_ativa and self.valor_curso is None and self.curso_id:
            self.valor_curso = self.curso.valor_padrao
        super().save(*args, **kwargs)


@receiver(post_delete, sender=Aluno)
def apagar_documentos_do_aluno(sender, instance, **kwargs):
    """Ao excluir o aluno, remove também os arquivos (LGPD: não guardar o que não é mais necessário)."""
    for campo, _ in Aluno.DOCUMENTOS:
        arquivo = getattr(instance, campo)
        if arquivo:
            arquivo.delete(save=False)


class CertificadoAluno(models.Model):
    """Arquivo do certificado do aluno (anexado pela equipe; o sistema não gera certificados)."""
    aluno = models.OneToOneField(Aluno, on_delete=models.CASCADE, related_name="certificado")
    # Nome aleatório, fora de qualquer pasta pública; só a view protegida entrega o arquivo (LGPD).
    arquivo = models.FileField("arquivo", upload_to="certificados/%Y/%m/", storage=armazenamento_fotos)
    nome_original = models.CharField("nome do arquivo enviado", max_length=150, blank=True)
    content_type = models.CharField(max_length=30)
    tamanho = models.PositiveIntegerField(default=0)
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    enviado_em = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "certificado de aluno"
        verbose_name_plural = "certificados de alunos"

    def __str__(self):
        return f"Certificado de {self.aluno}"

    @property
    def extensao(self):
        return "pdf" if self.content_type == "application/pdf" else "jpg"


@receiver(post_delete, sender=CertificadoAluno)
def apagar_arquivo_do_certificado(sender, instance, **kwargs):
    try:
        if instance.arquivo:
            instance.arquivo.storage.delete(instance.arquivo.name)
    except Exception:       # arquivo já ausente (disco temporário): nada a fazer
        pass


class HistoricoCertificado(models.Model):
    class Acao(models.TextChoices):
        ANEXADO = "anexado", "Anexado"
        TROCADO = "trocado", "Trocado"
        REMOVIDO = "removido", "Removido"
        BAIXADO = "baixado", "Baixado"

    aluno = models.ForeignKey(Aluno, on_delete=models.CASCADE, related_name="historico_certificado")
    acao = models.CharField("ação", max_length=10, choices=Acao.choices)
    detalhe = models.CharField("detalhe", max_length=200, blank=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="usuário", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+")
    data_hora = models.DateTimeField("data e hora", default=timezone.now)

    class Meta:
        verbose_name = "histórico de certificado"
        verbose_name_plural = "históricos de certificados"
        ordering = ["-data_hora", "-id"]


class ComprovanteAluno(models.Model):
    """Comprovante de pagamento do curso (PDF, JPG ou PNG). Só a view protegida entrega o arquivo (LGPD)."""
    aluno = models.OneToOneField(Aluno, on_delete=models.CASCADE, related_name="comprovante")
    arquivo = models.FileField("arquivo", upload_to="comprovantes/%Y/%m/", storage=armazenamento_fotos)
    nome_original = models.CharField("nome do arquivo enviado", max_length=150, blank=True)
    content_type = models.CharField(max_length=30)
    tamanho = models.PositiveIntegerField(default=0)
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    enviado_em = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "comprovante de pagamento"
        verbose_name_plural = "comprovantes de pagamento"

    def __str__(self):
        return f"Comprovante de {self.aluno}"

    @property
    def extensao(self):
        return "pdf" if self.content_type == "application/pdf" else "jpg"


@receiver(post_delete, sender=ComprovanteAluno)
def apagar_arquivo_do_comprovante(sender, instance, **kwargs):
    try:
        if instance.arquivo:
            instance.arquivo.storage.delete(instance.arquivo.name)
    except Exception:
        pass


class HistoricoComprovante(models.Model):
    class Acao(models.TextChoices):
        ANEXADO = "anexado", "Anexado"
        TROCADO = "trocado", "Trocado"
        REMOVIDO = "removido", "Removido"
        BAIXADO = "baixado", "Baixado"

    aluno = models.ForeignKey(Aluno, on_delete=models.CASCADE, related_name="historico_comprovante")
    acao = models.CharField("ação", max_length=10, choices=Acao.choices)
    detalhe = models.CharField("detalhe", max_length=200, blank=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="usuário", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+")
    data_hora = models.DateTimeField("data e hora", default=timezone.now)

    class Meta:
        verbose_name = "histórico de comprovante"
        verbose_name_plural = "históricos de comprovantes"
        ordering = ["-data_hora", "-id"]


class HistoricoAluno(HistoricoBase):
    """
    Linha do tempo do aluno (a mesma base do Vip/Preparação). Só se acrescenta e acompanha o aluno entre turmas.
    NUNCA guarda CPF nem RG (só "CPF alterado"), nem nome de arquivo.
    """

    class Tipo(models.TextChoices):
        INICIO = "inicio", "Histórico iniciado"
        CADASTRO = "cadastro", "Cadastro"
        IMPORTACAO = "importacao", "Importação"
        EDICAO = "edicao", "Edição"
        SITUACAO = "situacao", "Situação na turma"
        TURMA = "turma", "Turma"
        COMPROVANTE = "comprovante", "Comprovante"
        PAGAMENTO = "pagamento", "Pagamento"
        CERTIFICADO = "certificado", "Certificado"
        LISTA = "lista", "Lista da turma"

    aluno = models.ForeignKey(Aluno, on_delete=models.CASCADE, related_name="historico")
    tipo = models.CharField("tipo", max_length=12, choices=Tipo.choices)

    class Meta(HistoricoBase.Meta):
        abstract = False
        verbose_name = "histórico do aluno"
        verbose_name_plural = "históricos dos alunos"
        indexes = [models.Index(fields=["aluno", "-data_hora"])]


class EmissaoDocumento(models.Model):
    """Quem emitiu qual documento da turma e quando. Nunca guarda CPF, identidade nem nomes de alunos."""
    class Tipo(models.TextChoices):
        PRESENCA = "presenca", "Lista de presença"
        APROVADOS = "aprovados", "Lista de aprovados"

    turma = models.ForeignKey(Turma, on_delete=models.CASCADE, related_name="emissoes")
    tipo = models.CharField("documento", max_length=10, choices=Tipo.choices)
    detalhe = models.CharField("detalhe", max_length=120, blank=True)
    total_alunos = models.PositiveSmallIntegerField("alunos na lista", default=0)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="emitido por", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+")
    data_hora = models.DateTimeField("data e hora", default=timezone.now)

    class Meta:
        verbose_name = "emissão de documento"
        verbose_name_plural = "emissões de documentos"
        ordering = ["-data_hora", "-id"]


class Veiculo(models.Model):
    placa = models.CharField(
        "placa", max_length=8, unique=True, validators=[validar_placa],
        error_messages={"unique": "Já existe um veículo cadastrado com esta placa."},
    )
    marca = models.CharField("marca", max_length=60, blank=True)
    modelo = models.CharField("modelo", max_length=80, blank=True)
    ano = models.PositiveSmallIntegerField(
        "ano", null=True, blank=True,
        validators=[
            MinValueValidator(1950, "Informe um ano a partir de 1950."),
            MaxValueValidator(date.today().year + 1, "O ano não pode estar tão no futuro."),
        ],
    )
    cor = models.CharField("cor", max_length=30, blank=True)
    chassi = models.CharField("chassi", max_length=17, blank=True)
    proprietario = models.ForeignKey(
        Cliente, verbose_name="proprietário", on_delete=models.PROTECT,
        related_name="veiculos",
    )
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        verbose_name = "veículo"
        verbose_name_plural = "veículos"
        ordering = ["placa"]

    def __str__(self):
        return f"{self.placa} - {self.marca} {self.modelo}".strip(" -") if (self.marca or self.modelo) else self.placa

    def get_absolute_url(self):
        return reverse("veiculo_detalhe", args=[self.pk])

    def clean(self):
        # Guarda a placa sempre em maiúsculas e sem hífen/espaços.
        self.placa = normalizar_placa(self.placa)
        self.chassi = (self.chassi or "").strip().upper()
        if self.chassi and len(self.chassi) != 17:
            raise ValidationError({"chassi": "O chassi deve ter 17 caracteres."})

    def save(self, *args, **kwargs):
        self.placa = normalizar_placa(self.placa)
        super().save(*args, **kwargs)


class CertificadoEmitido(models.Model):
    """Registro de cada certificado gerado pelo sistema: aluno, número (por ano), quem e quando. O PDF não é guardado."""
    aluno = models.ForeignKey(Aluno, on_delete=models.CASCADE, related_name="certificados_emitidos")
    ano = models.PositiveSmallIntegerField("ano")
    sequencia = models.PositiveIntegerField("número sequencial")
    data_certificado = models.DateField("data impressa no certificado")
    com_numero = models.BooleanField("número impresso", default=True)
    com_verso = models.BooleanField("com conteúdo programático", default=False)
    emitido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    emitido_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "certificado emitido"
        verbose_name_plural = "certificados emitidos"
        ordering = ["-emitido_em", "-id"]

    @property
    def numero(self):
        return f"{self.ano}/{self.sequencia:04d}"
