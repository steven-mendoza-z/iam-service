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

1. Clonar el repo en `/srv/iam-service` y copiar `.env.production.example` como `/etc/iam-service/compose.env`. En el ejemplo de producción, cambiar el archivo de interpolación al ejecutar Compose con `--env-file /etc/iam-service/compose.env`.
2. Crear los archivos indicados por `IAM_*_FILE` con permisos mínimos y lectura para el UID 10001 del contenedor web (por ejemplo, propietario `10001:10001`, modo `0400`). Crear clave RSA activa y pública con `python manage.py create_jwt_keypair --kid <kid> --private-output <ruta-protegida> --public-directory <directorio-publico>`; instalar claves públicas en `IAM_JWT_PUBLIC_KEYS_HOST_DIR` y configurar el mismo `kid`. No sobrescribir una clave activa para rotarla.
3. Configurar `IAM_PUBLIC_HOST` y `LETSENCRYPT_EMAIL` en `compose.env`, junto con `DJANGO_ALLOWED_HOSTS`, el callback Google, SMTP y `DEFAULT_FROM_EMAIL`. El DNS del dominio debe apuntar a esta VM y los puertos 80/443 deben estar disponibles para `nginx-server`; su workflow administra Nginx y solicita el certificado TLS. IAM se une a la red externa `NGINX_PROXY_NETWORK` (por defecto `nginx-proxy-net`) y publica el puerto interno 8000 para el proxy. PostgreSQL sigue sin publicar puertos. Producción redirige HTTP a HTTPS y envía HSTS por un año por defecto; confirmar TLS válido antes de publicar el dominio.
4. Reemplazar `POSTGRES_PASSWORD` por valor aleatorio y poner el mismo valor en el archivo `IAM_POSTGRES_PASSWORD_FILE`. Compose lo entrega al contenedor DB para que backup-sys pueda ejecutar `pg_dump` con `POSTGRES_PASSWORD_ENV`, y lo monta como secreto para Django. Mantener ambos archivos solo legibles por el usuario de despliegue; Docker daemon y acceso a Compose equivalen a privilegio root.
5. Instalar el binario backup-sys de una release inmutable, copiar `ops/backup/backup-sys.env.example` a `/etc/iam-service/backup-sys.env`, restringir permisos, e ingresar bucket y credenciales R2 de mínimo privilegio. Aplicar lifecycle de 30 días directamente en el bucket.
6. Instalar `ops/backup/iam-backup.service` y `.timer`; conectar la alerta de fallo de systemd al canal operativo existente. No marcar backups como operativos hasta confirmar subida y recuperación desde R2.
7. Validar SMTP en staging mediante `POST /api/v1/platform/email-templates/{purpose}/test-deliveries` con credencial de plataforma que tenga `platform:templates:write`; verificar recepción, remitente verificado y logs sin contenido sensible.
8. Construir y desplegar después del respaldo bloqueante. Se detiene el web antes de migrar para evitar tráfico durante un cambio de esquema; planificar una ventana breve de mantenimiento:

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

`.github/workflows/deploy-production.yml` ejecuta los mismos chequeos estáticos que CI y despliega únicamente cuando se inicia manualmente desde `main`. Configura el environment `production` en GitHub y, si aplica, exige revisión antes de permitir el job.

En **Settings → Environments → Production** configura las variables `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_PORT`, `DEPLOY_PATH`, `DEPLOY_SSH_KNOWN_HOSTS` y `DEPLOY_LETSENCRYPT_EMAIL`, y el secreto `DEPLOY_SSH_PRIVATE_KEY` con una clave dedicada para conectar al servidor. El job `host_key`, protegido por ese environment, valida la configuración y calcula la huella SHA256 desde la única entrada de `DEPLOY_SSH_KNOWN_HOSTS`; ya no se configura una variable separada para la huella. Guarda allí una entrada OpenSSH completa del host (formato `host key-type public-key`; si el puerto SSH no es estándar, el host se escribe como `[host]:port`) y verifica su clave fuera de banda. No uses `ssh-keyscan` durante el workflow como verificación de confianza.

El usuario SSH del servidor debe tener acceso a Docker Compose, `curl` y Git; el checkout en `DEPLOY_PATH` debe estar limpio y tener `origin` apuntando a este repositorio. Si el repositorio es privado, configura además en el servidor una deploy key de solo lectura para que `git pull` pueda leer `main`. Docker concede privilegios equivalentes a root: limita el acceso SSH a este usuario y protege `DEPLOY_SSH_PRIVATE_KEY` en GitHub.

El job `proxy` llama al workflow reutilizable de `steven-mendoza-z/nginx-server` antes del despliegue de IAM; ambos usan el mismo host, usuario, puerto y clave SSH. El caller indica `deployment_environment: Production`, y el job de Nginx selecciona ese environment en el repositorio IAM para que la clave privada siga protegida por su alcance y reglas. El caller pasa `DEPLOY_SSH_PRIVATE_KEY` con el identificador `ssh_private_key`, que consume el workflow de Nginx. Los valores de `IAM_PUBLIC_HOST`, `LETSENCRYPT_EMAIL` y `NGINX_PROXY_NETWORK` en `/etc/iam-service/compose.env` deben corresponder al dominio, correo y red del job `proxy`; el job recibe el correo desde `DEPLOY_LETSENCRYPT_EMAIL`. El job del proxy crea la red compartida y actualiza Nginx/ACME. El workflow de IAM no recibe la configuración de Django ni secretos de producción. Estos permanecen en `/etc/iam-service/compose.env`, sus archivos de secreto y `/etc/iam-service/backup-sys.env` en la VM. El workflow construye la imagen, levanta PostgreSQL, ejecuta `pre-deploy`, detiene web durante la migración, levanta Django y comprueba readiness. Ante un error de backup o migración, se detiene; si falla la migración, web queda detenido y requiere recuperación operativa.

## Secretos y claves

- No guardar `.env.production`, `compose.env`, contraseñas SMTP/PostgreSQL, claves RSA privadas, clave Fernet OAuth ni claves R2 en Git o dentro de la imagen.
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
