#!/usr/bin/env bash
# Build no Render: dependências, arquivos estáticos e, por fim, build.py (testa o R2, migra o banco).
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
python build.py
