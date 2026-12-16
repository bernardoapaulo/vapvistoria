"""
Configurações do projeto VAP Vistoria.

Valores sensíveis (SECRET_KEY, banco de dados, DEBUG) vêm de variáveis de
ambiente, lidas do arquivo .env (que NÃO vai para o git).
"""
import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

# A Vercel define VERCEL=1 no build e na execução. Lá o disco é somente leitura e não guarda nada
# entre execuções, então o banco precisa ser externo (Postgres) e os envios de arquivo são temporários.
NA_VERCEL = bool(os.environ.get("VERCEL"))
# O Render define RENDER=true. É um servidor comum, mas o disco também é temporário (sem disco pago):
# o banco é externo (Neon) e os arquivos enviados precisam ir para o R2 (FOTOS_STORAGE=s3).
NA_RENDER = bool(os.environ.get("RENDER"))

SECRET_KEY = os.environ.get("SECRET_KEY", "")
DEBUG = os.environ.get("DEBUG", "False").lower() in ("1", "true", "sim")
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
# Domínio próprio na Vercel: acrescente-o em ALLOWED_HOSTS e em CSRF_TRUSTED_ORIGINS (https://seudominio.com.br).
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]
if NA_VERCEL:
    ALLOWED_HOSTS.append(".vercel.app")
    CSRF_TRUSTED_ORIGINS.append("https://*.vercel.app")
if NA_RENDER:
    endereco = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")      # ex.: vapvistoria.onrender.com
    if endereco:
        ALLOWED_HOSTS.append(endereco)
        CSRF_TRUSTED_ORIGINS.append(f"https://{endereco}")
    if os.environ.get("FOTOS_STORAGE", "").strip().lower() != "s3":
        raise RuntimeError("No Render o disco é temporário: defina FOTOS_STORAGE=s3 (Cloudflare R2), senão os arquivos "
                           "enviados se perdem a cada publicação. Veja o README, seção Render.")

if not SECRET_KEY:
    if DEBUG:
        # Apenas para desenvolvimento local; em produção a variável é obrigatória.
        SECRET_KEY = "chave-insegura-somente-desenvolvimento"
    else:
        # Diagnóstico: só os NOMES das variáveis (nunca os valores), para ver se a SECRET_KEY chegou ao build.
        parecidas = sorted(k for k in os.environ if any(t in k.upper() for t in ("SECRET", "DATABASE", "POSTGRES", "DEBUG")))
        raise RuntimeError(
            "Defina SECRET_KEY: no arquivo .env (veja .env.example) ou nas variáveis de ambiente da hospedagem "
            f"e publique de novo. Variáveis parecidas vistas agora: {parecidas or 'nenhuma'}."
        )

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Apps do projeto
    "contas",
    "cadastros",
    "servicos",
    "atendimentos",
    "agenda",
    "dashboard",
    "financeiro",
    "vip_preparacao",
    "regravacoes",
    "servicos_rapidos",
    "repasse",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "contas.historico_base.UsuarioAtualMiddleware",   # quem fez a mudança, para o histórico (inclusive fora das telas)
    "contas.acesso.AcessoPorModuloMiddleware",   # barra módulos ocultos do perfil (ver contas/permissoes.py)
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if NA_RENDER:
    # No Render não há CDN na frente: o WhiteNoise entrega o CSS, o JS e as imagens do sistema.
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "contas.acesso.contexto_acesso",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Banco: SQLite por padrão; defina DATABASE_URL (ex.: postgres://...) para trocar.
# A integração Postgres/Neon da Vercel pode chamar a variável de POSTGRES_URL em vez de DATABASE_URL.
URL_DO_BANCO = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""
if NA_VERCEL and not URL_DO_BANCO:
    raise RuntimeError("Na Vercel o SQLite não funciona (disco somente leitura). Crie um banco Postgres em Storage e conecte ao projeto (variável DATABASE_URL).")
if NA_RENDER and not URL_DO_BANCO:
    raise RuntimeError("No Render defina DATABASE_URL (o mesmo banco Postgres do Neon); o SQLite se perderia a cada publicação.")
DATABASES = {
    "default": dj_database_url.parse(
        URL_DO_BANCO or f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=0 if NA_VERCEL else 600,   # função sem servidor: não deixar conexões abertas
        conn_health_checks=True,                # o Neon encerra conexões paradas: confere antes de reutilizar
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
if NA_RENDER:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
    }

# Documentos enviados (fotos, certidões...). NÃO são servidos publicamente:
# o acesso é feito pela view protegida "aluno_documento".
MEDIA_ROOT = BASE_DIR / "media"

# Comprovantes de despesas: fora de static/media, só servidos pela view protegida.
ARQUIVOS_PRIVADOS_ROOT = BASE_DIR / "arquivos_privados"
if NA_VERCEL:
    # Único lugar gravável na Vercel; os arquivos somem quando a função é reciclada (use um armazenamento
    # externo, como S3 ou Vercel Blob, se isto virar um sistema de produção).
    MEDIA_ROOT = Path("/tmp/vap/media")
    ARQUIVOS_PRIVADOS_ROOT = Path("/tmp/vap/arquivos_privados")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Autenticação
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "login"

# Itens por página nas listagens
ITENS_POR_PAGINA = 15

# Segurança em produção (Vercel e Render servem sempre por HTTPS)
if (NA_VERCEL or NA_RENDER) and not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True

# Logs na saída padrão (no Render: aba Logs). Sem isto, com DEBUG=False o Django NÃO escreve o traceback dos erros 500.
# Nada de dados pessoais nem segredos nas mensagens (as do sistema trazem só números de registro e nomes de variáveis).
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simples": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simples"}},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "vap": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
