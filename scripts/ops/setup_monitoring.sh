#!/usr/bin/env bash
# Instalação one-time do sistema de backup e healthcheck.
# Rodar na VM de produção como usuário com sudo.
#
# Pré-requisitos:
#   - gcloud e gsutil instalados e autenticados (gcloud auth login)
#   - .env configurado com GCS_BACKUP_BUCKET, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
#   - Bucket GCS ainda não criado (este script cria)
#
# Uso:
#   chmod +x scripts/ops/setup_monitoring.sh
#   ./scripts/ops/setup_monitoring.sh

set -euo pipefail

APP_DIR="/app/usebusao"
SCRIPTS_DIR="${APP_DIR}/scripts/ops"
VENV_PYTHON="${APP_DIR}/.venv/bin/python"
ENV_FILE="${APP_DIR}/.env"

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
info()  { echo -e "\033[1;34m[INFO]\033[0m $*"; }
ok()    { echo -e "\033[1;32m[ OK ]\033[0m $*"; }
warn()  { echo -e "\033[1;33m[WARN]\033[0m $*"; }
die()   { echo -e "\033[1;31m[ERR ]\033[0m $*" >&2; exit 1; }

# --------------------------------------------------------------------------
# 1. Verifica pré-requisitos
# --------------------------------------------------------------------------
info "Verificando pré-requisitos..."

[[ -f "${ENV_FILE}" ]]        || die ".env não encontrado em ${ENV_FILE}"
[[ -x "${VENV_PYTHON}" ]]     || die "Python do venv não encontrado em ${VENV_PYTHON}"
command -v gsutil >/dev/null  || die "gsutil não encontrado. Instale o Cloud SDK."
command -v gcloud >/dev/null  || die "gcloud não encontrado. Instale o Cloud SDK."

# Lê variáveis do .env
GCS_BUCKET=$(grep -E '^GCS_BACKUP_BUCKET=' "${ENV_FILE}" | cut -d= -f2 | tr -d '"' | tr -d "'")
GCS_REGION=$(grep -E '^GCS_BACKUP_REGION=' "${ENV_FILE}" | cut -d= -f2 | tr -d '"' | tr -d "'" || echo "us-central1")
RETENTION=$(grep -E '^GCS_BACKUP_RETENTION_DAYS=' "${ENV_FILE}" | cut -d= -f2 | tr -d '"' | tr -d "'" || echo "7")

[[ -n "${GCS_BUCKET}" ]] || die "GCS_BACKUP_BUCKET não definido no .env"
[[ -n "${GCS_REGION}" ]] || GCS_REGION="us-central1"
ok "Pré-requisitos OK"

# --------------------------------------------------------------------------
# 2. Cria bucket GCS com lifecycle de retenção
# --------------------------------------------------------------------------
info "Criando bucket gs://${GCS_BUCKET} em ${GCS_REGION}..."

if gsutil ls "gs://${GCS_BUCKET}" &>/dev/null; then
    warn "Bucket gs://${GCS_BUCKET} já existe, pulando criação."
else
    gsutil mb -l "${GCS_REGION}" -c STANDARD "gs://${GCS_BUCKET}"
    ok "Bucket criado."
fi

info "Configurando lifecycle (delete após ${RETENTION} dias)..."
LIFECYCLE_JSON=$(mktemp /tmp/gcs_lifecycle_XXXXXX.json)
cat > "${LIFECYCLE_JSON}" <<EOF
{
  "lifecycle": {
    "rule": [
      {
        "action": {"type": "Delete"},
        "condition": {"age": ${RETENTION}}
      }
    ]
  }
}
EOF
gsutil lifecycle set "${LIFECYCLE_JSON}" "gs://${GCS_BUCKET}"
rm -f "${LIFECYCLE_JSON}"
ok "Lifecycle configurado."

# --------------------------------------------------------------------------
# 3. Instala units systemd
# --------------------------------------------------------------------------
info "Instalando units systemd..."

for unit in usebusao-backup.service usebusao-backup.timer usebusao-healthcheck.service usebusao-healthcheck.timer; do
    src="${SCRIPTS_DIR}/${unit}"
    [[ -f "${src}" ]] || die "Arquivo não encontrado: ${src}"
    sudo cp "${src}" "/etc/systemd/system/${unit}"
    ok "Copiado: /etc/systemd/system/${unit}"
done

sudo systemctl daemon-reload
ok "systemd recarregado."

# --------------------------------------------------------------------------
# 4. Habilita e inicia timers
# --------------------------------------------------------------------------
info "Habilitando timers..."
sudo systemctl enable --now usebusao-backup.timer
sudo systemctl enable --now usebusao-healthcheck.timer
ok "Timers habilitados e ativos."

# --------------------------------------------------------------------------
# 5. Validação final
# --------------------------------------------------------------------------
info "Validando backup (--test)..."
"${VENV_PYTHON}" "${SCRIPTS_DIR}/backup_db.py" --test

info "Validando healthcheck (--test)..."
"${VENV_PYTHON}" "${SCRIPTS_DIR}/healthcheck.py" --test

echo ""
ok "=== Instalação concluída ==="
echo ""
echo "Timers ativos:"
systemctl list-timers usebusao-backup.timer usebusao-healthcheck.timer --no-pager
echo ""
echo "Próximos passos:"
echo "  - Verifique o Telegram: você deve ter recebido 2 mensagens de teste."
echo "  - Para disparar backup manual: sudo systemctl start usebusao-backup"
echo "  - Para ver logs: journalctl -u usebusao-backup -u usebusao-healthcheck -n 50"
