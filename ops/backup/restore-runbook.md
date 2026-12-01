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
- Route failed `iam-backup.service` units to the host monitoring/alert channel.
- Perform a restore drill in a separate non-production environment before production use.
