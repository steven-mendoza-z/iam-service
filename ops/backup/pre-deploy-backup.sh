#!/usr/bin/env bash
set -euo pipefail

backup_env_file="${1:-/etc/iam-service/backup-sys.env}"
[[ "$backup_env_file" =~ ^/etc/[A-Za-z0-9_./-]+$ && "$backup_env_file" != *..* ]] || {
  echo "Invalid backup-sys environment path." >&2
  exit 1
}
[[ -r "$backup_env_file" ]] || {
  echo "Backup-sys environment file is not readable: $backup_env_file" >&2
  exit 1
}

set -a
. "$backup_env_file"
set +a
/usr/local/bin/backup-sys backup --frequency pre-deploy
