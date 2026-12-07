"""
Onde ficam TODOS os arquivos enviados (fotos do Vip, anexos de Regravações, certificados e documentos dos alunos,
comprovantes de despesas). Escolhido por variável de ambiente: nada de código muda ao trocar.

- FOTOS_STORAGE=local (padrão): pastas locais, fora de static. Para desenvolvimento.
- FOTOS_STORAGE=s3: bucket PRIVADO compatível com S3 (Cloudflare R2, AWS S3...). Variáveis:
    FOTOS_S3_BUCKET, FOTOS_S3_ACCESS_KEY, FOTOS_S3_SECRET_KEY
    FOTOS_S3_ENDPOINT   R2: https://<ID_DA_CONTA>.r2.cloudflarestorage.com  (vazio na AWS)
    FOTOS_S3_REGION     R2: auto (padrão quando há endpoint)
  Os arquivos continuam saindo só pelas telas com login: o sistema lê do bucket e entrega; não há link público.

Em hospedagem com disco temporário (Vercel, Render sem disco persistente), use s3: arquivos locais se perdem.
Teste a configuração com:  python manage.py testar_armazenamento
"""
import os

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import FileSystemStorage

OBRIGATORIAS = ("FOTOS_S3_BUCKET", "FOTOS_S3_ACCESS_KEY", "FOTOS_S3_SECRET_KEY")


def usa_nuvem():
    return os.environ.get("FOTOS_STORAGE", "local").strip().lower() == "s3"


def _nuvem():
    faltando = [v for v in OBRIGATORIAS if not os.environ.get(v)]
    if faltando:      # só os NOMES das variáveis: os valores nunca aparecem em mensagens
        raise ImproperlyConfigured("FOTOS_STORAGE=s3, mas faltam as variáveis: " + ", ".join(faltando))
    from storages.backends.s3 import S3Storage  # import tardio: só é preciso quando há nuvem

    endpoint = os.environ.get("FOTOS_S3_ENDPOINT", "").strip().rstrip("/") or None
    return S3Storage(
        bucket_name=os.environ["FOTOS_S3_BUCKET"].strip(),
        endpoint_url=endpoint,
        access_key=os.environ["FOTOS_S3_ACCESS_KEY"].strip(),
        secret_key=os.environ["FOTOS_S3_SECRET_KEY"].strip(),
        region_name=os.environ.get("FOTOS_S3_REGION", "").strip() or ("auto" if endpoint else None),
        signature_version="s3v4",
        default_acl=None,            # bucket privado: nenhum arquivo fica público
        querystring_auth=True,
        file_overwrite=False,
    )


def armazenamento_fotos():
    """Fotos do Vip, anexos de Regravações e certificados (local: pasta privada `arquivos_privados/`)."""
    return _nuvem() if usa_nuvem() else FileSystemStorage(location=settings.ARQUIVOS_PRIVADOS_ROOT)


def armazenamento_documentos():
    """Documentos dos alunos (local: `media/`, como sempre foi, para não perder o que já está lá)."""
    return _nuvem() if usa_nuvem() else FileSystemStorage()
