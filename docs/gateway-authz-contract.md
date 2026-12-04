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

## Webhooks de invalidación y recuperación

Cada plataforma registra destinos independientes en `POST /api/v1/platform/webhooks`; la colección requiere `platform:webhooks:read` y su escritura requiere `platform:webhooks:write`. El alta devuelve un secreto aleatorio una sola vez. El secreto se cifra en la base de datos con `IAM_OAUTH_ENCRYPTION_KEY`; se puede rotar con `POST /api/v1/platform/webhooks/{id}` y desactivar con `PATCH {"is_active": false}`. Una URL solo acepta HTTPS público, sin credenciales, query ni fragmento; no se siguen redirecciones.

`AuthorizationInvalidationOutbox` y las filas `WebhookDelivery` se crean en la misma transacción que la mutación. Cada entrega queda ligada a una suscripción de la misma plataforma; reintentos e historial se registran por destino. Las plataformas sin suscripciones no generan entregas externas. Cada evento usa el mismo `operation_id` como identificador idempotente. El cuerpo JSON se firma con el secreto de esa suscripción:

```text
X-IAM-Timestamp: <epoch-seconds>
X-IAM-Event: authorization.invalidated
X-IAM-Event-Id: <operation_id>
X-IAM-Timestamp: <epoch-seconds>
X-IAM-Signature: sha256=<hex-HMAC-SHA256(webhook_secret, timestamp + "." + raw_body)>
```

El receptor debe validar la firma en tiempo constante, rechazar timestamps fuera de una ventana corta y deduplicar por `X-IAM-Event-Id`. Los webhooks son al menos una vez; el consumidor debe ser idempotente. La respuesta síncrona `authz_invalidations` se mantiene para que el Gateway aplique la invalidación antes de responder la mutación.

Tras reiniciar, restaurar o cambiar el primario Redis, ejecuta:

```sh
docker compose -f docker-compose.production.yml exec web python manage.py reconcile_gateway_authz --platform <slug>
```

El comando envía una snapshot `authorization.snapshot` con las versiones vigentes solo a los webhooks activos de esa plataforma. El receptor debe aplicar cada versión por máximo para impedir que una entrega atrasada la reduzca.

## Configuración

No hay destinos webhook globales en `.env.production`; se gestionan por plataforma mediante la API. `IAM_GATEWAY_EVENT_SECRET_FILE` sigue protegiendo las mutaciones entrantes firmadas por el Gateway. `IAM_GATEWAY_EVENT_TIMEOUT_SECONDS` configura el timeout de entrega. IAM y sus consumidores deben tener salida de red HTTPS hacia los destinos registrados. Conserva `IAM_OAUTH_ENCRYPTION_KEY`: perder o cambiar esta clave sin migrar los valores cifrados impide descifrar los secretos de webhook y credenciales OAuth existentes.

La migración `roles.0004_authorization_version_outbox` crea los contadores, el outbox y el registro idempotente. En producción se aplica con el proceso normal de migraciones antes de habilitar las rutas protegidas. Los JWT previamente emitidos no tienen `authz_version`; los consumidores los rechazan y el cliente debe renovarlos contra IAM.
