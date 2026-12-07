# Restore runbook

## Before restoring

1. Page the service owner and announce IAM maintenance. A restore replaces the target database.
2. Stop the IAM web service and confirm the target Compose project, database alias, and selected backup timestamp.
3. Confirm R2 credentials, the backup-sys environment file, and free disk space. Preserve a copy of the current database if it is accessible.
4. Select a restore point and record its timestamp, frequency, and object name in the incident notes.

## Restore

Run as the trusted deployment account on the Linux VM from `/etc/iam-service/backup-sys.env`:

```sh
set -a
. /etc/iam-service/backup-sys.env
set +a
backup-sys restore --frequency daily --timestamp YYYYMMDDTHHMMSSZ --database iam
```

Do not run against production until the selected timestamp and target database have been independently checked. The restore operation replaces the selected database.

## Verify and recover service

1. Start IAM and check `/health/live` and `/health/ready`.
2. Run Django migrations only if the restored database predates the deployed schema and the release procedure calls for it.
3. Verify platform lookup, password login, refresh rotation, JWKS access, and audit writes with a controlled operational account.
4. Record start/end times and calculate RTO. Record the newest recoverable timestamp and calculate RPO.
5. Keep the pre-restore database copy until service owners approve cleanup.

## Environment setup required before production

- Add a Cloudflare R2 bucket lifecycle rule expiring objects after 30 days.
- Set real R2 account, bucket, credentials, and IAM VM paths in protected environment files.
- Install a released, immutable backup-sys binary version; do not deploy an untagged development build.
- Configure the protected GitHub Environment secret `BACKUP_ALERT_WEBHOOK_URL` with an HTTPS endpoint that accepts Slack-compatible JSON `{ "text": "..." }` messages. Install `ops/backup/backup-sys-alert` as `/usr/local/libexec/backup-sys-alert` and `ops/backup/backup-sys-alert@.service` in `/etc/systemd/system/`; run `systemctl daemon-reload`. Both central and per-platform timer units and backup service units use `OnFailure` to invoke this notifier. It reads the webhook from the protected `backup-sys.env` and never includes the URL in the message or journal output.
- Perform a restore drill in a separate non-production environment before production use, then repeat it quarterly and after material changes to backup configuration.

## Recovery drill

Use a non-production IAM instance with isolated PostgreSQL storage and a distinct `BACKUP_PROJECT`/R2 prefix. Never point the drill at the production database. Record the operator, environment, start time, selected backup, and results in the recovery exercise record.

1. Confirm the daily timer succeeded and identify the newest complete set in R2. Record the UTC timestamp and the `iam` database alias.
2. Stop the non-production web and worker services. Preserve the current drill database volume or take a separate dump so the drill can be reset.
3. From the drill's protected backup environment, restore the known timestamp:

   ```sh
   set -a
   . /etc/purpleblue/iam/DRILL_INSTANCE/backup-sys.env
   set +a
   backup-sys restore --frequency daily --timestamp YYYYMMDDTHHMMSSZ --database iam
   ```

4. Start the drill services and verify readiness, login with a controlled test tenant, tenant isolation, JWKS access, representative records, and audit writes. Do not use production credentials for this check.
5. Record restore start/end timestamps, the recovered backup timestamp, validation results, and any operator intervention. Calculate RTO from restore start to verified readiness and RPO from the incident reference time to the recovered backup timestamp.
6. Recreate or reset the drill database from its saved state, verify that the daily timer and failure alert remain active, and retain the exercise record with the normal operational evidence.

Treat a failed restore, missing object, incomplete set, or failed data check as a recovery incident. Open a corrective task before relying on that backup path for production recovery.
