# GitHub-managed production configuration design

## Goal

Make the GitHub `Production` environment the management source for all production configuration and secrets used by IAM, Docker Compose, and backup-sys. A deploy should install or refresh the runtime files on the VM automatically, so an operator does not need to create or edit those files by hand.

The VM and Docker still need the values at runtime. The workflow will transfer them to the VM and write the files required by Compose there. This design does not claim that runtime secrets never exist on the server.

## Current behavior

`.github/workflows/deploy-production.yml` connects to the VM over SSH and executes Compose with `/etc/iam-service/compose.env`. The Compose file expects separate files for the PostgreSQL password, Django secret key, JWT private key, OAuth encryption key, SMTP password, Google client secret, and gateway event secret. The JWT public key directory is also mounted from the VM. Backup-sys reads a separately managed `/etc/iam-service/backup-sys.env`.

The deployment documentation currently instructs operators to prepare those files on the VM. GitHub currently contains only connection settings and the Let's Encrypt email.

## Proposed behavior

Store production inputs in the protected GitHub Actions environment named `Production`. Use GitHub **Variables** for non-sensitive configuration and **Secrets** for credentials and private key material. Keep the existing SSH settings in that same environment.

Before running Compose, the deploy job will validate its required inputs, prepare a temporary bundle on the GitHub runner, transfer it over the already verified SSH connection, and install the files on the VM with restrictive permissions. Secret values must not be printed in logs. The bundle will contain:

- `/etc/iam-service/compose.env`, populated with the Compose interpolation values.
- `/etc/iam-service/secrets/*`, containing the secret files referenced by the Compose configuration.
- `/etc/iam-service/jwt-public/*`, containing the public JWT key material used by the mounted public-key directory.
- `/etc/iam-service/backup-sys.env`, populated with backup-sys configuration and R2 credentials.

Compose deployment, pre-deploy backup, migration, restart, and readiness checks will then use these managed files. Directory and file permissions will be restricted during installation. Deployment must stop before mutating the runtime if required inputs are missing or invalid. Existing backup and migration failure behavior remains in place.

## GitHub environment inputs

### Variables

Existing deployment variables remain: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_PORT`, `DEPLOY_PATH`, `DEPLOY_SSH_KNOWN_HOSTS`, and `DEPLOY_LETSENCRYPT_EMAIL`.

Add variables for the non-sensitive Compose and application configuration:

- `POSTGRES_DB`, `POSTGRES_USER`
- `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`
- `IAM_PUBLIC_HOST`, `NGINX_PROXY_NETWORK`
- `IAM_JWT_ISSUER`, `IAM_JWT_ACTIVE_KID`, and `IAM_JWT_PUBLIC_KEYS_JSON`, a JSON object mapping every retained `kid` to its public PEM. This supports key overlap during rotation; filenames on the VM will be `<kid>.pem`.
- `IAM_GATEWAY_EVENT_TIMEOUT_SECONDS`
- `IAM_GOOGLE_CLIENT_ID`, `IAM_GOOGLE_CALLBACK_URL`
- `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_USE_TLS`, `EMAIL_USE_SSL`, `EMAIL_TIMEOUT`, `DEFAULT_FROM_EMAIL`
- `SECURE_HSTS_SECONDS`
- `BACKUP_EXECUTION_MODE`, `BACKUP_PROJECT`, `BACKUP_DATABASES`, `BACKUP_DB_IAM_SERVICE`, `BACKUP_DB_IAM_NAME`, `BACKUP_DB_IAM_USER`, `BACKUP_DB_IAM_PASSWORD_ENV`, `BACKUP_DIR`, `BACKUP_STORAGE_PROVIDER`, `BACKUP_STORAGE_BUCKET`, `BACKUP_STORAGE_PREFIX`, `R2_ENDPOINT_URL`, `BACKUP_COMPOSE_DIRECTORY`, `BACKUP_COMPOSE_FILE`, and `BACKUP_COMPOSE_ENV_FILE`.
- `IAM_GATEWAY_EVENT_URLS` is present in the current example but is not consumed by the application or Compose configuration. The implementation should identify this explicitly and not silently treat it as an active runtime setting.

### Secrets

Keep `DEPLOY_SSH_PRIVATE_KEY` and add the runtime secret inputs:

- `POSTGRES_PASSWORD`
- `DJANGO_SECRET_KEY`
- `IAM_JWT_PRIVATE_KEY`
- `IAM_OAUTH_ENCRYPTION_KEY`
- `IAM_GATEWAY_EVENT_SECRET`
- `EMAIL_HOST_PASSWORD`
- `IAM_GOOGLE_CLIENT_SECRET`
- `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` for backup-sys R2 access.

The backup process reads the PostgreSQL password from the Compose environment as it does today; do not create a second copy of that credential in GitHub.

## Validation and failure handling

The workflow will require all values needed by the current production settings, Compose file, and backup-sys configuration. It will validate required non-empty values and relevant formats before writing or transferring the bundle, including host/email/port/boolean inputs, HTTPS callback and issuer URLs, and minimum secret requirements already enforced by Django. Validation errors may name the missing setting but must not reveal its value.

If validation or transfer fails, the deployment does not run. If a backup or migration fails, preserve the existing stop conditions. The workflow must not echo secret payloads or place them in command-line arguments. The temporary runner bundle must be removed even when a step fails.

## Documentation and rollout

Update `docs/deployment.md` to remove manual secret provisioning from the standard deployment steps, list every required GitHub Production variable and secret, explain key setup/rotation inputs, and state that the workflow writes runtime files on the VM. Keep the VM access, Docker privilege, backup recovery, and key recovery guidance.

Operators must populate all new GitHub environment values before the first deployment after this change. The implementation will not invent or migrate credentials from an existing VM automatically; existing values must be copied into GitHub by an authorized operator. Once configured, subsequent deployments refresh the VM files from GitHub. For JWT rotation, `IAM_JWT_PUBLIC_KEYS_JSON` must contain both old and new public keys until the old tokens have expired and consumers have refreshed their JWKS cache; after switching `IAM_JWT_ACTIVE_KID` and `IAM_JWT_PRIVATE_KEY`, remove the old public key only when the existing rotation procedure allows it.

## Scope

This change covers production configuration synchronization through GitHub Actions, its workflow, and deployment documentation. It does not change application settings semantics, the deployment host, the backup provider, or the database and migration strategy.
