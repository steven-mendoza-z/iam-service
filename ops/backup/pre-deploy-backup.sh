#!/usr/bin/env bash
set -euo pipefail

set -a
. /etc/iam-service/backup-sys.env
set +a
/usr/local/bin/backup-sys backup --frequency pre-deploy
