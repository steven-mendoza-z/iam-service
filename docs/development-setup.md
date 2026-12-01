# Configuración de desarrollo

## Requisitos

- Python 3.12 o superior dentro de la versión soportada por `pyproject.toml`.
- Git.

El proyecto usa Django 5.2 LTS y Django REST Framework 3.18; `pyproject.toml` limita las dependencias a esas líneas para conservar compatibilidad y recibir sus parches.

## Desarrollo local con SQLite

Desde la raíz del repositorio:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
python manage.py migrate
python manage.py runserver
```

El servidor queda en `http://localhost:8000`. SQLite es para desarrollo local; staging y producción usan PostgreSQL. Los triggers de integridad específicos de PostgreSQL no se ejecutan con SQLite.

Endpoints de disponibilidad:

- `GET /health/live`: proceso Django activo.
- `GET /health/ready`: Django y conexión a la base configurada disponibles.

Para ejecutar checks, usa el mismo entorno virtual y ejecuta `python manage.py check` o `python manage.py makemigrations --check --dry-run`.

Para registrar la primera plataforma después de aplicar las migraciones, ejecuta `python manage.py create_platform --slug <slug> --name <name>`. El comando crea la plataforma y una credencial inicial, cuyo secreto aparece una sola vez en la terminal. Guárdalo en el gestor de secretos del entorno; no lo pases como argumento de línea de comandos ni lo guardes en el repositorio.

## Configurar PostgreSQL localmente (opcional)

Si necesitas reproducir el motor de despliegue, instala/usa PostgreSQL por separado y configura `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST` y `POSTGRES_PORT` en el entorno antes de arrancar Django. Django no carga `.env` automáticamente.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
python manage.py check
```

## Configuración por entorno

`DJANGO_SETTINGS_MODULE` elige el módulo explícito:

| Entorno | Módulo | Base de datos | Secretos |
|---|---|---|---|
| Local | `config.settings.local` | SQLite por defecto; PostgreSQL opcional mediante `POSTGRES_*` | Defaults inseguros limitados a desarrollo |
| Tests | `config.settings.test` | SQLite en memoria | Clave y email backend aislados |
| Staging | `config.settings.staging` | PostgreSQL requerido | `*_FILE` o gestor de secretos; misma línea de seguridad que producción |
| Producción | `config.settings.production` | PostgreSQL requerido, desplegado con Docker Compose en la VM | `DJANGO_SECRET_KEY_FILE` y `POSTGRES_PASSWORD_FILE` obligatorios |

En staging/producción, `DJANGO_ALLOWED_HOSTS` es obligatorio y separado por comas. `DJANGO_CSRF_TRUSTED_ORIGINS` también es una lista separada por comas. El proxy TLS termina HTTPS; Django fuerza HTTPS, cookies seguras y confía en `X-Forwarded-Proto` solo detrás del proxy configurado.

Los archivos montados de secreto contienen el valor y un salto de línea opcional final. Variables disponibles:

| Variable | Propósito |
|---|---|
| `DJANGO_SECRET_KEY[_FILE]` | Clave de Django; no usar el default local en ambientes compartidos. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_HOST`, `POSTGRES_PORT` | Conexión de aplicación a PostgreSQL. |
| `POSTGRES_PASSWORD[_FILE]` | Password de la base; obligatorio en producción. |
| `DATABASE_CONN_MAX_AGE` | Persistencia de conexión DB en segundos; default 60. |
| `DJANGO_ALLOWED_HOSTS` | Hosts HTTP aceptados; obligatorio en producción. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Orígenes HTTPS confiables para CSRF en staging/producción. |
| `SECURE_HSTS_SECONDS` | HSTS; configurar después de validar HTTPS y proxy. Default 0. |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD` | Opciones adicionales HSTS, desactivadas por default. |
| `LOG_LEVEL` | Nivel de logging; default `INFO`. |

Los módulos de staging/producción fallan al iniciar si faltan claves/hosts/password requeridos, en lugar de generar un servicio con configuración incompleta.

## CI y calidad

GitHub Actions instala `.[dev]`, ejecuta Ruff, Django system checks y verifica que los cambios de modelos tengan migraciones incluidas. La suite de pruebas de dominio se añade junto con la implementación de cada fase.
