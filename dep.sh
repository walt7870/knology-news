#!/usr/bin/env bash
set -Eeuo pipefail

REMOTE_HOST="${REMOTE_HOST:?Set REMOTE_HOST to your SSH deployment target}"
REMOTE_DIR="${REMOTE_DIR:-/opt/demo/knology_news}"
SERVICE_NAME="${SERVICE_NAME:-knology-news.service}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8882/knology-news/api/health}"
BACKUP_DIR="${BACKUP_DIR:-${REMOTE_DIR%/}_backups}"
KEEP_BACKUPS="${KEEP_BACKUPS:-5}"  # 每类快照保留最近几份，其余删除

# 复用同一条 SSH 连接：部分服务器会拒绝短时间内的多次新连接，中途断开会留下半部署状态。
CONTROL_DIR="$(mktemp -d /tmp/kn-dep.XXXXXX)"  # 短路径：macOS 套接字路径上限 104 字节
ssh() { command ssh -o ControlMaster=auto -o ControlPath="${CONTROL_DIR}/%h" -o ControlPersist=120 "$@"; }
cleanup() { command ssh -o ControlPath="${CONTROL_DIR}/%h" -O exit "${REMOTE_HOST}" 2>/dev/null || true; rm -rf "${CONTROL_DIR}"; }
trap cleanup EXIT

echo "==> Ensure remote directory: ${REMOTE_HOST}:${REMOTE_DIR}"
ssh "${REMOTE_HOST}" "mkdir -p '${REMOTE_DIR}'"

echo "==> Snapshot remote code and database to ${BACKUP_DIR}"
ssh "${REMOTE_HOST}" "set -e; mkdir -p '${BACKUP_DIR}'; \
  ts=\$(date +%Y%m%d-%H%M%S); \
  if [ -d '${REMOTE_DIR}/app' ]; then \
    tar -C '${REMOTE_DIR}' --exclude .venv --exclude __pycache__ --exclude logs --exclude '*.db' \
      -czf '${BACKUP_DIR}'/knology_news-\$ts.tar.gz .; \
  fi; \
  if [ -f '${REMOTE_DIR}/data.db' ]; then \
    ${REMOTE_DIR}/.venv/bin/python -c \"import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d)\" \
      '${REMOTE_DIR}/data.db' '${BACKUP_DIR}'/data-\$ts.db; \
  fi; \
  cd '${BACKUP_DIR}' && for pat in 'knology_news-2*.tar.gz' 'data-2*.db'; do \
    ls -1t \$pat 2>/dev/null | tail -n +\$((${KEEP_BACKUPS}+1)) | xargs -r rm -f --; \
  done"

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
  -e "ssh -o ControlMaster=auto -o ControlPath=${CONTROL_DIR}/%h" ./ "${REMOTE_HOST}:${REMOTE_DIR}/"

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
