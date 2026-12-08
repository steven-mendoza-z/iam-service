# Despliegue del MVP

## Local

El desarrollo local corre Django directamente sobre SQLite, sin Docker:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
$env:DJANGO_SETTINGS_MODULE = "config.settings.local"
python manage.py migrate
python manage.py runserver
```

## VM Linux

1. Instalar Docker Compose, Git, `curl` y el binario backup-sys desde una release inmutable. Crear `/srv/iam-service`, clonar el repositorio allí y configurar `origin` para este repositorio. El usuario SSH definido en GitHub necesita acceso a Docker y debe ser `iam-deploy`, porque el servicio systemd de backup corre como ese usuario. Docker concede privilegios equivalentes a root.
2. Instalar `ops/backup/iam-backup.service`, `iam-backup.timer`, `backup-sys-alert@.service` y `backup-sys-alert`. Configurar el secreto `BACKUP_ALERT_WEBHOOK_URL` en GitHub; el workflow lo instala dentro del archivo protegido de backup. Las unidades usan `OnFailure` para enviar una alerta HTTPS compatible con `{\"text\": ...}` cuando falla una ejecución programada. El workflow creará y actualizará `/etc/iam-service/compose.env`, `backup-sys.env`, los archivos de secreto y las claves públicas JWT en cada despliegue. No se deben editar esos archivos manualmente.
3. El DNS público debe apuntar al Nginx compartido del ambiente, que enruta al Gateway. IAM no configura `VIRTUAL_HOST`, no publica puertos del host y no despliega Nginx. Se conecta a la red privada `APP_BACKEND_NETWORK` compartida con el Gateway para que este atienda API y JWKS; PostgreSQL sigue aislado y sin puertos publicados.
4. Aplicar lifecycle de 30 días al bucket R2. No marcar backups como operativos hasta confirmar una subida y recuperación reales.
5. Validar SMTP en staging mediante `POST /api/v1/platform/email-templates/{purpose}/test-deliveries` con credencial de plataforma que tenga `platform:templates:write`; verificar recepción, remitente verificado y logs sin contenido sensible.
6. El workflow ejecuta el job `pre-deploy-backup` antes del job de despliegue. El despliegue depende de su éxito; el mismo lock de `BACKUP_LOCK_FILE` serializa los backups y la migración. En una operación manual en el host, construir y desplegar después del respaldo bloqueante. Se detiene el web antes de migrar para evitar tráfico durante un cambio de esquema; planificar una ventana breve de mantenimiento:

```sh
docker compose --env-file /etc/iam-service/compose.env -f docker-compose.production.yml build
docker compose --env-file /etc/iam-service/compose.env -f docker-compose.production.yml up -d db
ops/backup/pre-deploy-backup.sh
docker compose --env-file /etc/iam-service/compose.env -f docker-compose.production.yml stop web
docker compose --env-file /etc/iam-service/compose.env -f docker-compose.production.yml run --rm web python manage.py migrate --noinput
docker compose --env-file /etc/iam-service/compose.env -f docker-compose.production.yml up -d web
```

El script de respaldo devuelve error y, por `set -e`, detiene el paso siguiente si el respaldo falla. Si la migración falla, web permanecerá detenido para evitar servir tráfico con esquema incompatible; revisar logs y recuperar manualmente antes de reanudar.

## Despliegue desde GitHub Actions

`.github/workflows/deploy-production.yml` ejecuta los mismos chequeos estáticos que CI y despliega desde `main`. Configura el environment `Production` en GitHub y, si aplica, exige revisión antes de permitir el job. Antes del primer despliegue, crea las variables y secretos que se enumeran abajo. El job valida los valores, prepara un paquete temporal, lo envía por SSH y actualiza automáticamente los archivos de runtime en la VM. Los secretos necesariamente quedan disponibles en el host para Docker y backup-sys; no se registran en los logs del workflow.

En **Settings → Environments → Production** configura estas **Variables**:

- Despliegue y SSH: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_PORT`, `DEPLOY_PATH`, `DEPLOY_SSH_KNOWN_HOSTS`.
- PostgreSQL y Django: `POSTGRES_DB`, `POSTGRES_USER`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`.
- Dominio y red privada: `APP_BACKEND_NETWORK`, `IAM_JWT_ISSUER`, `IAM_JWT_ACTIVE_KID`, `IAM_JWT_PUBLIC_KEYS_JSON`.
- Gateway y Google: `IAM_GATEWAY_EVENT_TIMEOUT_SECONDS`, `IAM_GOOGLE_CLIENT_ID`, `IAM_GOOGLE_CALLBACK_URL`.
- Correo y HTTPS: `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_USE_TLS`, `EMAIL_USE_SSL`, `EMAIL_TIMEOUT`, `DEFAULT_FROM_EMAIL`, `SECURE_HSTS_SECONDS`.
- Backup-sys: `BACKUP_EXECUTION_MODE`, `BACKUP_PROJECT`, `BACKUP_DATABASES`, `BACKUP_DB_IAM_SERVICE`, `BACKUP_DB_IAM_NAME`, `BACKUP_DB_IAM_USER`, `BACKUP_DB_IAM_PASSWORD_ENV`, `BACKUP_DIR`, `BACKUP_STORAGE_PROVIDER`, `BACKUP_STORAGE_BUCKET`, `BACKUP_STORAGE_PREFIX`, `R2_ENDPOINT_URL`, `BACKUP_COMPOSE_DIRECTORY`, `BACKUP_COMPOSE_FILE`, `BACKUP_COMPOSE_ENV_FILE`.

Para backup-sys conserva los valores compatibles con `ops/backup/backup-sys.env.example`: modo `docker-compose`, proyecto `iam-service`, base `iam` y servicio DB `db`. `BACKUP_DB_IAM_NAME` y `BACKUP_DB_IAM_USER` deben coincidir con `POSTGRES_DB` y `POSTGRES_USER`; `BACKUP_COMPOSE_DIRECTORY` debe coincidir con `DEPLOY_PATH`. El Compose usado es `docker-compose.production.yml`, el archivo env `/etc/iam-service/compose.env` y el proveedor `r2`. Sustituye el bucket, endpoint, prefijo y directorio de backup por los de tu instalación.

### Timer, alertas y backup manual

El despliegue configura el lock dentro de `BACKUP_DIR`; tanto backup-sys como la migración lo usan para excluirse mutuamente. El timer diario debe estar instalado y habilitado:

```sh
sudo install -o root -g root -m 0755 ops/backup/backup-sys-alert /usr/local/libexec/backup-sys-alert
sudo install -o root -g root -m 0644 ops/backup/backup-sys-alert@.service /etc/systemd/system/backup-sys-alert@.service
sudo install -o root -g root -m 0644 ops/backup/iam-backup.service /etc/systemd/system/iam-backup.service
sudo install -o root -g root -m 0644 ops/backup/iam-backup.timer /etc/systemd/system/iam-backup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now iam-backup.timer
```

Para una copia de una instancia de plataforma, instala también las unidades de instancia. Tanto el servicio como el timer tienen `OnFailure`; si falla el trabajo programado o el propio timer, el notificador lee la URL HTTPS desde el `backup-sys.env` protegido y no la incluye en la alerta.

En los despliegues coordinados por `purpleblue-deploy`, backup-sys instala `/usr/local/bin/backup-sys-with-lock`. La action de IAM usa ese helper para mantener las migraciones mutuamente excluyentes con backups del mismo proyecto/ambiente. En el primer deploy, antes de instalar backup-sys, mantiene el lock local que declara su propia configuración.

```sh
sudo install -o root -g root -m 0644 ops/backup/iam-backup@.service /etc/systemd/system/iam-backup@.service
sudo install -o root -g root -m 0644 ops/backup/iam-backup@.timer /etc/systemd/system/iam-backup@.timer
sudo systemctl daemon-reload
sudo systemctl enable --now iam-backup@<deployment_id>.timer
```

Confirma que los timers quedaron activos y revisa ejecuciones/alertas con estos comandos:

```sh
systemctl list-timers 'iam-backup*'
systemctl status iam-backup.timer
```

En staging, prueba el canal sin provocar un fallo de PostgreSQL ejecutando el notificador directamente con el identificador central: `sudo -u iam-deploy /usr/local/libexec/backup-sys-alert iam-backup-main`. Después verifica recepción del webhook y los logs del servicio de alerta. No ejecutes una prueba de fallo sobre el timer productivo.

Los backups manuales se solicitan con el workflow `Manual IAM service backup` (`workflow_dispatch`). `selection` acepta `all` o IDs separados por coma. El resumen registra actor, ambiente, ámbito autorizado, resultado por servicio y run ID. Para un despliegue, el job `pre-deploy-backup` ejecuta la operación `pre-deploy`; el job de despliegue tiene `needs` sobre su éxito.

Guarda en `IAM_JWT_PUBLIC_KEYS_JSON` un objeto JSON que asocie cada `kid` retenido con su PEM público, por ejemplo `{"iam-2026-01":"-----BEGIN PUBLIC KEY-----\\n...\\n-----END PUBLIC KEY-----\\n"}`. Debe incluir el `kid` activo. Para rotar claves, conserva la pública anterior y la nueva durante el solapamiento; actualiza `IAM_JWT_ACTIVE_KID` junto con el secreto privado, y retira la clave pública antigua solo después de que expiren sus tokens y los consumidores actualicen su caché JWKS.

Configura estos **Secrets** en el mismo environment:

- SSH y PostgreSQL: `DEPLOY_SSH_PRIVATE_KEY`, `POSTGRES_PASSWORD`.
- Backup-sys: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `BACKUP_ALERT_WEBHOOK_URL` (URL HTTPS privada; no la guardes en variables ni en el repositorio).
- Django y firma: `DJANGO_SECRET_KEY`, `IAM_JWT_PRIVATE_KEY`, `IAM_OAUTH_ENCRYPTION_KEY`.
- Integraciones: `IAM_GATEWAY_EVENT_SECRET`, `EMAIL_HOST_PASSWORD`, `IAM_GOOGLE_CLIENT_SECRET`.
- Backup R2: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`.

Usa credenciales aleatorias/de mínimo privilegio. `POSTGRES_PASSWORD` debe tener al menos 24 caracteres. Las claves privadas y otros valores multilínea deben guardarse como secretos multilínea sin codificarlos adicionalmente.

Antes del primer despliegue, copia a GitHub los valores que ya usa el servicio. Conserva `POSTGRES_PASSWORD` igual al password actual de PostgreSQL; cambiarlo requiere rotar el password dentro de PostgreSQL y planificar el reinicio de los servicios. El password debe cumplir el mínimo de 24 caracteres del workflow; si el actual es más corto, coordina su rotación en PostgreSQL antes del despliegue. Conserva también `DJANGO_SECRET_KEY`, `IAM_OAUTH_ENCRYPTION_KEY`, la clave JWT privada activa y su clave pública correspondiente. Reemplazar la clave maestra OAuth sin re-encriptar las credenciales guardadas impediría descifrarlas. Para una instalación nueva, genera valores y claves nuevos siguiendo los runbooks.

El job `host_key`, protegido por ese environment, valida la configuración y calcula la huella SHA256 desde la única entrada de `DEPLOY_SSH_KNOWN_HOSTS`; no se configura una variable separada para la huella. Guarda una entrada OpenSSH completa del host (formato `host key-type public-key`; si el puerto SSH no es estándar, el host se escribe como `[host]:port`) y verifica su clave fuera de banda. No uses `ssh-keyscan` durante el workflow como verificación de confianza.

El usuario SSH del servidor debe tener acceso a Docker Compose, `curl` y Git; el checkout en `DEPLOY_PATH` debe estar limpio y tener `origin` apuntando a este repositorio. El usuario `iam-deploy` debe existir para que el servicio de backup pueda leer su archivo. Si el repositorio es privado, configura además en el servidor una deploy key de solo lectura para que `git pull` pueda leer `main`. Limita el acceso SSH a este usuario y protege `DEPLOY_SSH_PRIVATE_KEY` en GitHub.

El workflow de IAM instala su configuración desde GitHub, construye la imagen, levanta PostgreSQL, ejecuta `pre-deploy`, detiene web durante la migración, levanta Django y comprueba readiness dentro del contenedor. La red externa `APP_BACKEND_NETWORK` debe existir antes del despliegue; Purpleblue Services la crea junto al Gateway. Ante un error de backup o migración, se detiene; si falla la migración, web queda detenido y requiere recuperación operativa.

## Secretos y claves

- No guardar `.env.production`, `compose.env`, contraseñas SMTP/PostgreSQL, claves RSA privadas, clave Fernet OAuth ni claves R2 en Git o dentro de la imagen.
- `IAM_GATEWAY_EVENT_URLS` no lo consumen la aplicación ni Compose y se eliminó de `.env.production.example`; el workflow no lo instala.
- Restringir `POSTGRES_PASSWORD` en el archivo Compose env a la cuenta de despliegue. La interfaz actual de backup-sys lee una variable del contenedor PostgreSQL; por eso el contenedor DB recibe ese valor como environment.
- Conservar copia protegida de recuperación de clave JWT y clave maestra OAuth separada de la VM. La pérdida de clave OAuth impide descifrar secretos propios de plataformas; rotarla requiere procedimiento de re-encriptación.
- Respaldo de PostgreSQL contiene usuarios, hashes, credenciales cifradas y auditoría; acceso a R2 debe ser restringido y lifecycle confirmado.

### Rotación de claves JWT

Las claves JWT usan RS256 y un `kid` por clave. Para la rotación planificada:

1. Generar un par nuevo con un `kid` nunca usado y rutas nuevas. No sobrescribir el par activo. En el host, montar temporalmente directorios de salida escribibles para el comando, conservando el UID 10001 para la clave privada que usará el web:

   ```sh
   docker compose --env-file /etc/iam-service/compose.env -f docker-compose.production.yml run --rm --no-deps --user 0 \
     --volume /etc/iam-service/secrets:/rotation-secrets \
     --volume /etc/iam-service/jwt-public:/rotation-public:rw web \
     python manage.py create_jwt_keypair --kid iam-2027-01 \
     --private-output /rotation-secrets/iam_jwt_private_key_next \
     --public-directory /rotation-public
   chown 10001:10001 /etc/iam-service/secrets/iam_jwt_private_key_next
   chmod 0400 /etc/iam-service/secrets/iam_jwt_private_key_next
   ```

   Reemplaza `/etc/iam-service/jwt-public` si `IAM_JWT_PUBLIC_KEYS_HOST_DIR` apunta a otra ruta. Las claves públicas se sirven en modo de solo lectura; la privada debe ser legible por UID 10001 y permanecer protegida en el host.
2. Mantener la clave pública anterior en el directorio para que consumidores validen tokens vigentes. Actualizar `IAM_JWT_ACTIVE_KID` y el contenido/ruta del secreto privado; recrear todos los procesos web para vaciar la caché de claves del proceso.
3. Confirmar que `/.well-known/jwks.json` publica ambos `kid`, hacer login/refresh controlados y validar que los JWT nuevos llevan el `kid` nuevo y se verifican desde un consumidor.
4. Retirar solo la clave pública vieja cuando los tokens firmados con ella hayan expirado (access TTL más tolerancia de reloj) y los consumidores hayan refrescado su caché JWKS. No distribuir ni conservar la clave privada anterior en el runtime.

Si una clave privada se compromete, retirar su clave pública inmediatamente y asumir que los JWT emitidos con ella dejan de validar; puede cerrar sesiones hasta que los consumidores adopten la clave nueva.

### Clave maestra OAuth

La clave Fernet cifra credenciales OAuth propias de plataformas. El servicio aún no incluye una operación de re-encriptación online. No reemplazar `IAM_OAUTH_ENCRYPTION_KEY` mientras existan secretos cifrados con ella: el cambio impediría descifrarlos. Mantener una copia de recuperación offline y abrir una tarea de rotación con re-encriptación transaccional, respaldo previo y prueba de login antes de retirar la clave anterior.

## Estado de validación

El repositorio contiene configuración base y runbooks. No se han desplegado recursos, cargado credenciales, validado Google/SMTP, configurado R2 ni ejecutado un restore; esos pasos requieren acceso a la VM y cuentas externas.

## Instancias aisladas por plataforma

Los repos consumidores pueden usar la composite action `.github/actions/deploy-instance` desde un job con su propio GitHub Environment. La action acepta un `source_ref` IAM de 40 caracteres, un `deployment_id`, una ruta de instalación y una ruta de configuración por instancia. Cada llamada usa un `compose_project_name` y una red backend Docker `internal` propios. PostgreSQL conserva su volumen aislado por el proyecto Compose. Cada SHA queda en un directorio versionado y `current` apunta a la release activa; las releases anteriores se conservan para recuperación manual.

La action espera configuración no secreta en `deployment_config_json`; sus claves corresponden a las variables listadas arriba. `APP_BACKEND_NETWORK`, `DEPLOY_PATH`, `BACKUP_PROJECT`, `BACKUP_DIR`, `BACKUP_STORAGE_PREFIX`, `BACKUP_COMPOSE_DIRECTORY` y `BACKUP_COMPOSE_ENV_FILE` deben describir la instancia concreta. Las credenciales y claves privadas se pasan como inputs desde los secretos del Environment caller. La cuenta remota sigue siendo `iam-deploy`, porque es la identidad que usa backup-sys.

Para habilitar backup periódico de una instancia de plataforma, instala `ops/backup/iam-backup@.service` y `ops/backup/iam-backup@.timer` en `/etc/systemd/system/`, crea `/var/backups/purpleblue-iam/<deployment_id>` con propietario `iam-deploy:docker`, ejecuta `systemctl daemon-reload` y habilita `iam-backup@<deployment_id>.timer`. Configura ese mismo path como `BACKUP_DIR`. La action ejecuta el backup `pre-deploy` antes de cambiar `current` y migrar. Si una migración o readiness falla, puede dejar la app detenida; la recuperación de datos es manual para evitar asumir compatibilidad retroactiva de migraciones.

El workflow local `deploy-production.yml` queda como despacho manual de emergencia. Los cambios integrados en IAM ya no despliegan automáticamente el IAM central; Purpleblue Services elige el SHA mediante `IAM_SOURCE_SHA` y coordina IAM y Gateway. Ambos caminos comparten un lock por instalación para evitar migraciones concurrentes.
