#!/usr/bin/env bash
set -Eeuo pipefail

REMOTE_HOST="${REMOTE_HOST:?Set REMOTE_HOST to your SSH deployment target}"
REMOTE_DIR="${REMOTE_DIR:-/opt/demo/knology_news}"
SERVICE_NAME="${SERVICE_NAME:-knology-news.service}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8882/knology-news/api/health}"

echo "==> Ensure remote directory: ${REMOTE_HOST}:${REMOTE_DIR}"
ssh "${REMOTE_HOST}" "mkdir -p '${REMOTE_DIR}'"

echo "==> Sync project files"
rsync -az --delete \
  --exclude '.git' \
  --exclude '.github' \
  --exclude '.cursor' \
  --exclude '.idea' \
  --exclude '.vscode' \
  --exclude '.venv' \
  --exclude '.env' \
  --exclude '.env.*' \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  --exclude '*.pyo' \
  --exclude '*.log' \
  --exclude '*.db' \
  --exclude '.DS_Store' \
  -e ssh ./ "${REMOTE_HOST}:${REMOTE_DIR}/"

echo "==> Prepare Python environment and validate imports"
ssh "${REMOTE_HOST}" "cd '${REMOTE_DIR}' && \
  rm -rf .cursor .DS_Store && \
  find . -type d -name __pycache__ -prune -exec rm -rf {} + && \
  if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; fi && \
  .venv/bin/python -m pip install -r requirements.txt && \
  .venv/bin/python -m compileall -q app main.py update_data.py"

echo "==> Restart service"
ssh "${REMOTE_HOST}" "systemctl restart '${SERVICE_NAME}'"

echo "==> Health check"
ssh "${REMOTE_HOST}" "for i in \$(seq 1 20); do \
  if curl -fsS '${HEALTH_URL}' >/dev/null; then \
    systemctl is-active --quiet '${SERVICE_NAME}' && exit 0; \
  fi; \
  sleep 1; \
done; \
systemctl status '${SERVICE_NAME}' --no-pager -l; \
journalctl -u '${SERVICE_NAME}' -n 80 --no-pager; \
exit 1"

echo "==> Reload nginx"
ssh "${REMOTE_HOST}" "nginx -t && nginx -s reload"

echo "Deploy finished."
