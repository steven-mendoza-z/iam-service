# Contrato de autorización con API Gateway

IAM conserva la fuente de verdad de permisos. Los Gateway validan JWT localmente y consultan Redis para comprobar el mínimo `authz_version`; no llaman a IAM en cada request.

## Claims y contador

Todos los access JWT de `apps/tokens/keys.py` llevan `authz_version`, un entero monótono por `(platform_id, sub)`. El token también conserva `iss`, `sub`, `aud`, `iat`, `exp`, `platform_id`, `tenant_id` y `permissions`. Login, refresh rotatorio y cambio de tenant usan la misma función de emisión y generan el claim.

El registro `AuthorizationVersion` se actualiza en la misma transacción que la mutación de rol/permisos. La emisión de token bloquea la fila mientras calcula claims y permisos, evitando emitir permisos antiguos con una versión nueva durante una mutación concurrente.

## Mutaciones detrás del Gateway

En producción las mutaciones de roles, permisos, asignaciones, estado de membresía/tenant y suspensión de usuario exigen un HMAC firmado por el Gateway. IAM valida los encabezados `X-IAM-Gateway-Timestamp` (epoch en segundos) y `X-IAM-Gateway-Signature` (`sha256=<hex>`). El HMAC-SHA256 se calcula con `IAM_GATEWAY_EVENT_SECRET` sobre:

```text
timestamp\nHTTP_METHOD\nrequest_path_and_query\nIdempotency-Key\nraw_request_body
```

Se acepta una diferencia de reloj máxima de 60 segundos. IAM también requiere `Idempotency-Key` de 16 a 128 caracteres para estos métodos; el key se acota por actor y plataforma. Misma clave y misma petición reproduce la respuesta firmada anterior. Misma clave con otro cuerpo/path devuelve 409.

Un endpoint de IAM devuelve `authz_invalidations`, una lista de eventos incluso cuando la operación no afecta usuarios (`changes: []`). Cada evento es:

```json
{
  "schema_version": 1,
  "operation_id": "uuid-estable-del-evento",
  "changes": [
    {"platform_id": "uuid", "sub": "uuid", "new_version": 7}
  ],
  "signature": "hex-hmac-sha256"
}
```

`signature` es HMAC-SHA256 de la serialización JSON canónica sin `signature`: UTF-8, claves ordenadas, separadores `,` y `:` sin espacios. Las mutaciones del rol emitidas por Gateway aplican la versión en Redis antes de devolver éxito al cliente. Una falla Redis devuelve una respuesta retryable; la misma clave reproduce el mismo evento.

Las APIs directas de escritura de roles/asignaciones no aceptan llamadas sin HMAC. No expongas un endpoint administrativo alternativo que pueda completar cambios sin ese protocolo.

## Outbox y recuperación

`AuthorizationInvalidationOutbox` se crea en la misma transacción que contadores y asignaciones. El servicio `authz-outbox-worker` reintenta eventos hasta que todos los Gateway URL configurados devuelvan 2xx. Cada evento usa el mismo `operation_id` para permitir reintentos idempotentes. El cuerpo JSON exacto se firma en transporte así:

```text
X-IAM-Timestamp: <epoch-seconds>
X-IAM-Signature: sha256=<hex-HMAC-SHA256(secret, timestamp + "." + raw_body)>
```

El endpoint es `POST /internal/authz/events`. Una instancia de Gateway conectada al Redis compartido sirve para todos los Gateway de ese registro; se pueden configurar varias URLs para alta disponibilidad. Los eventos entregados quedan almacenados como historial durable.

Tras reiniciar, restaurar o cambiar el primario Redis, ejecuta:

```sh
docker compose -f docker-compose.production.yml exec web python manage.py reconcile_gateway_authz
```

El comando reconstruye el registro con las filas vigentes de `AuthorizationVersion` y marca readiness solo al confirmar la snapshot firmada en los Gateway configurados. El dispatcher sigue procesando eventos concurrentes; la comparación por máximo impide bajar una versión.

## Configuración

En `.env.production` define `IAM_GATEWAY_EVENT_URLS` como lista separada por comas de URLs HTTPS que terminen en `/internal/authz/events`, `IAM_GATEWAY_EVENT_SECRET_FILE` como ruta de un secreto aleatorio de al menos 32 caracteres y, opcionalmente, `IAM_GATEWAY_EVENT_TIMEOUT_SECONDS`. Monta el archivo de secreto en los servicios `web` y `authz-outbox-worker`.

La migración `roles.0004_authorization_version_outbox` crea los contadores, el outbox y el registro idempotente. En producción se aplica con el proceso normal de migraciones antes de habilitar las rutas protegidas. Los JWT previamente emitidos no tienen `authz_version`; los consumidores los rechazan y el cliente debe renovarlos contra IAM.
