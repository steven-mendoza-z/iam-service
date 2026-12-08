# Contrato de API — propuesta Fase 1

**Estado:** contrato implementado en progreso; alinear cambios de endpoints con `openapi.yaml`
**Base path:** `/api/v1`  
**Formato:** JSON sobre HTTPS; timestamps ISO 8601 UTC; IDs UUID

La definición machine-readable versionada es [`openapi.yaml`](openapi.yaml), OpenAPI 3.1.2. Este documento complementa la especificación con rationale, límites de seguridad y flujos. Si discrepan, corregir ambos en el mismo cambio y resolver la discrepancia antes de implementar.

## Principios

- REST versionada por URL, recursos plurales, paginación cursor-based (default 25, máximo 100) y `application/problem+json` para errores.
- API de login público y administración de plataforma son superficies separadas. `Authorization: Bearer` representa exactamente un tipo de credencial según la ruta: token de servicio de plataforma o JWT de usuario; no aceptar el token alternativo como fallback.
- Las rutas públicas reciben `platform_slug` para encontrar el tenant de identidad. Las rutas administrativas derivan plataforma del service credential y nunca confían en `platform_id` enviado por el caller.
- Nombres de recursos/propiedades en `snake_case`. `Idempotency-Key` recomendado en creación de invitaciones/operaciones de reintento.
- No revelar si el correo existe en registro, recuperación, invitación o login. Los recursos de otra plataforma/tenant se ocultan con 404.

## Autenticación y ámbitos

| Credencial | Envío | Uso | Scopes/validaciones |
|---|---|---|---|
| Credencial de plataforma | `Authorization: Bearer psk_<credential_id>.<secret>` | Administración de esa plataforma | Guardar solo hash; validar estado/expiración y scope requerido; resolver `platform_id` desde la credencial. Mostrar el secreto completo una sola vez. |
| Access JWT de usuario | `Authorization: Bearer <JWT>` | Sesión y administración delegada de tenant | RS256; validar firma, issuer, audience, expiración, platform y tenant activo; validar membership y permiso reservado requerido. |
| Refresh token | Cookie Secure/HttpOnly para browser; body para cliente nativo | Renovar sesión | Opaque, solo hash persistido, rotación en cada uso; nunca en URL. CSRF/origin check para browser. |

Scopes iniciales de service credential: `platform:auth:exchange`, `platform:users:read`, `platform:users:write`, `platform:tenants:read`, `platform:tenants:write`, `platform:roles:read`, `platform:roles:write`, `platform:oauth:read`, `platform:oauth:write`, `platform:templates:read`, `platform:templates:write`, `platform:credentials:rotate`. Mínimo privilegio; cada endpoint exige scopes explícitos.

En la tabla, `platform:users:read/write` representa dos scopes separados: GET exige `read`; POST/PATCH/DELETE exige `write`. La misma convención aplica a tenants y roles.

Un tenant admin autentica con JWT y permiso `iam.memberships.roles.assign`. Puede operar solo en su `tenant_id` activo, sobre memberships del mismo tenant y roles que la política de delegación del tenant permita asignar. No puede crear roles, editar permisos, asignar roles globales ni modificar la política de delegación.

## Rutas

### Cuenta y sesión

| Método y ruta | Auth | Contrato resumido |
|---|---|---|
| `POST /auth/registrations` | Pública + rate limit | `{platform_slug, email, password, display_name}`. Crea cuenta local pendiente de verificación y envía correo. Devuelve `202` con mensaje genérico. No crea membership. |
| `POST /auth/sessions/password` | Pública + rate limit por IP, plataforma y cuenta | `{platform_slug, email, password, tenant_id?}`. Valida credenciales dentro de la plataforma, estado y verificación. `tenant_id` opcional debe ser una membership activa. Devuelve access JWT y refresh opaco por JSON. Credenciales inválidas siempre responden `401 invalid_credentials`; cuenta no verificada/inactiva usa el mismo error. |
| `POST /auth/oauth/google/transactions` | Pública + rate limit | `{platform_slug, return_url, code_challenge, code_challenge_method: "S256"}`; el challenge recibido liga el ticket al cliente IAM. IAM genera otro par PKCE para el intercambio IAM↔Google, valida `return_url` exactamente contra allowlist, y devuelve URL de Google + transaction ID. |
| `GET /auth/oauth/google/callback` | Callback Google | Callback registrado en IAM; valida transaction/state/nonce, issuer, audience, firma, expiración y `sub`; resuelve/crea identidad/cuenta bajo política aprobada. No acepta callback URI arbitrario. |
| `POST /auth/sessions/exchanges` | Credencial de plataforma + ticket + PKCE verifier | Canjea un ticket de login de un solo uso, corta duración y audience-bound entregado al callback permitido. Incluye `code_verifier` correspondiente al S256 challenge de inicio. Devuelve JWT/refresh para esa plataforma. Ticket se guarda como hash y solo se consume una vez. No es endpoint OAuth genérico ni un grant para terceros. |
| `POST /auth/sessions/refresh` | Refresh en JSON desde BFF o cliente nativo | Revalida platform/user y el tenant/membership activo de la sesión, rota refresh atómicamente y devuelve nuevo access JWT/refresh. Reuse de un token anterior revoca la familia. |
| `DELETE /auth/sessions/current` | Refresh en JSON desde BFF o cliente nativo | Revoca sesión y familia de refresh tokens. Access token ya emitido puede vivir hasta 15 minutos. |
| `GET /auth/sessions/current/tenants` | JWT | Devuelve memberships activas de `sub` dentro de la plataforma, sin roles/datos de otras plataformas. |
| `PUT /auth/sessions/current/tenant-context` | JWT + refresh en JSON | `{tenant_id, refresh_token}`. Comprueba membership, revalida estados y rota refresh al emitir las credenciales para el nuevo contexto. Tenant puede ser null para contexto solo de plataforma. |
| `POST /auth/email-verification-requests` | Pública + rate limit | `{platform_slug, email}`. Respuesta genérica `202`; no revela existencia. |
| `POST /auth/email-verifications` | Pública + rate limit | `{platform_slug, token}`. Consume token de verificación de un uso. |
| `POST /auth/password-reset-requests` | Pública + rate limit | `{platform_slug, email}`. Respuesta genérica `202`. |
| `POST /auth/password-resets` | Pública + rate limit | `{platform_slug, token, new_password}`. Consume token, actualiza hash y revoca refresh sessions existentes. |
| `POST /auth/invitations/accept` | JWT de usuario | `{token}`. Acepta una invitación de la plataforma del usuario con email coincidente, crea la membership si hace falta y agrega los roles invitados conservando los activos existentes. Devuelve `authz_invalidations` cuando cambia la autorización. |

El handoff de Google usa un ticket opaco de un solo uso, TTL de 60 segundos, ligado a plataforma, callback y PKCE S256. La plataforma lo canjea en backend usando su service credential; el ticket nunca contiene claims y no se acepta como access token. El callback lleva el ticket solo en query sobre HTTPS; su TTL corto, single-use, PKCE y el requisito de service credential reducen exposición. No registrar callback URL/query ni enviar Referer a terceros. El MVP requiere backend/BFF de plataforma para completar canje; una SPA pura sin backend queda fuera. El BFF guarda la credencial de servicio y el refresh token y entrega al navegador una sesión propia protegida con cookie Secure/HttpOnly/SameSite y defensas CSRF.

### JWKS

| Método y ruta | Auth | Respuesta |
|---|---|---|
| `GET /.well-known/jwks.json` | Pública | Claves públicas activas/anterior en formato JWKS, `kid`, `kty=RSA`, `use=sig`, `alg=RS256`. Cache-Control corto durante rotación. No publicar `/.well-known/openid-configuration`. |

### Administración de plataforma

Estas rutas exigen service credential de la plataforma, salvo las excepciones de JWT delegado indicadas. Tenant UUID bajo una plataforma ajena responde 404.

Durante F3, cada endpoint administrativo requiere el scope indicado y una credencial asociada a una plataforma activa. Una plataforma suspendida no puede administrar recursos aunque la credencial siga vigente. La credencial inicial se crea con `python manage.py create_platform --slug <slug> --name <name>`; el secreto se muestra una sola vez. F3 administra usuarios existentes; el alta ocurre en F4/F6 y los roles se asignan en F5.

| Método y ruta | Auth requerida | Operación |
|---|---|---|
| `GET, POST /platform/tenants` | GET `platform:tenants:read`; POST `platform:tenants:write` | Listar paginado o crear tenant para la plataforma autenticada. El self-service de usuario final es una extensión futura y no forma parte de F3. |
| `GET, PATCH /platform/tenants/{tenant_id}` | `platform:tenants:read/write` | Consultar/actualizar nombre, slug/estado/config permitida. No transferir tenant entre plataformas. |
| `GET /platform/users` | `platform:users:read` | Listar usuarios de plataforma; filtro por estado/email parcial y paginación. Restringir exposición de email según permiso. |
| `GET, PATCH /platform/users/{user_id}` | `platform:users:read/write` | Leer, suspender/reactivar o actualizar atributos permitidos. Cambio de password no se acepta por este endpoint. |
| `GET, POST /platform/tenants/{tenant_id}/memberships` | GET `platform:users:read`; POST `platform:users:write` | Listar miembros y agregar una cuenta existente de la misma plataforma. No crea usuarios ni asigna roles. |
| `PATCH /platform/tenants/{tenant_id}/memberships/{membership_id}` | `platform:users:write` | Cambiar función o estado (`active`/`suspended`). No permite mover membresías entre tenants. |
| `POST /platform/credentials` | `platform:credentials:rotate` | Crear credencial; scopes solicitados deben ser subconjunto de la credencial actual. El secreto completo se muestra una vez y solo se persiste su hash. |
| `DELETE /platform/credentials/{credential_id}` | `platform:credentials:rotate` | Revocar credencial; requiere que quede otra credencial activa. |
| `GET, POST /platform/roles` | `platform:roles:read/write` | Leer/crear rol. Body define `scope: platform|tenant`, tenant_id requerido para scope tenant, `code`, `name`, permissions y asignabilidad. |
| `GET, POST /platform/tenant-role-templates` | `platform:roles:read/write` | Administrar plantillas de roles tenant que plataforma puede clonar al crear tenant; templates no se asignan directamente a usuarios. |
| `GET, PATCH, DELETE /platform/roles/{role_id}` | `platform:roles:read/write` | Consultar/cambiar/desactivar. Borrado físico se rechaza si hay asignaciones; preferir `status=inactive`. |
| `GET, PUT /platform/users/{user_id}/roles` | GET `platform:roles:read`; PUT `platform:roles:write` | Consultar o reemplazar los roles globales del usuario dentro del límite de cardinalidad. Solo service credential de plataforma. |
| `GET, POST /platform/tenants/{tenant_id}/invitations` | `platform:users:read/write` | Listar/crear invitación; puede incluir solo roles permitidos para ese tenant. Envío mediante HTML de la plataforma. |
| `POST /platform/invitations/{invitation_id}/resends` | `platform:users:write` | Reenviar invitación vigente con nuevo token y expiración; respuesta idempotente. |
| `GET, PUT /platform/tenants/{tenant_id}/memberships/{membership_id}/roles` | GET service credential `platform:roles:read` o JWT para la propia membership; PUT service credential `platform:roles:write` o JWT tenant admin delegado | Consultar o reemplazar los roles tenant-scoped. Validar ownership, tenant y membership activos, cardinalidad y `assignable_by_role_codes` en una transacción. |
| `GET /platform/oauth/google` | `platform:oauth:read` | Devuelve configuración no sensible (modo central/propio, client ID, redirect URI); nunca devuelve secret. |
| `PUT /platform/oauth/google` | `platform:oauth:write` | Configura modo central o credenciales propias; secret se sustituye explícitamente y cifra en reposo. |
| `GET, PUT /platform/email-templates/{purpose}` | GET `platform:templates:read`; PUT `platform:templates:write` | Leer/validar/guardar borrador de `invite`, `verify_email` o `password_reset` con `subject`, `html` y `text` opcional. IAM valida variables contra su catálogo y escapa valores. Activar una versión validada es operación explícita. |
| `POST /platform/email-templates/{purpose}/test-deliveries` | `platform:templates:write` | Envía una previsualización a destinatario autorizado sin token de acción real. |
| `POST /platform/credentials` | `platform:credentials:rotate` | Crea credencial con scopes/expiración; secreto se devuelve una vez. Bootstrap inicial fuera de banda. |
| `DELETE /platform/credentials/{credential_id}` | `platform:credentials:rotate` | Revoca credencial; no permite eliminar la última credencial activa sin crear otra primero. |

`PUT .../roles` reemplaza el conjunto completo (idempotente). Para asignación incremental, el cliente obtiene la colección actual, calcula el nuevo conjunto y usa `If-Match`/ETag; no usar operaciones implícitas que ignoren cardinalidad.

`GET /auth/sessions/current/profile` entrega el UUID estable de IAM y el contexto actual para que un BFF consumidor resuelva su perfil local. `POST /auth/tenants` crea tenant self-service solo si la plataforma lo habilita y asigna la plantilla owner configurada. `GET, PUT /platform/settings` administra cardinalidad, callbacks permitidos y la política self-service.

### Payloads de referencia

Crear rol tenant:

```json
{
  "scope": "tenant",
  "tenant_id": "b91f611a-25b3-49fb-a5dd-22a4a1c84be4",
  "code": "manager",
  "name": "Manager",
  "permissions": ["orders.read", "members.invite"],
  "assignable_by_role_codes": ["owner"]
}
```

Respuesta de sesión (nunca registrar este payload):

```json
{
  "access_token": "<jwt>",
  "token_type": "Bearer",
  "expires_in": 900,
  "session_id": "f3d12375-e9ba-48c3-a8ec-21d6edc1c96c",
  "context": {
    "platform_id": "<uuid>",
    "tenant_id": "<uuid-or-null>"
  }
}
```

El refresh token se devuelve en JSON al backend BFF o cliente nativo. El BFF conserva el secreto server-side y nunca lo reenvía al navegador; el browser recibe solo la cookie de sesión propia del BFF. Un cliente nativo guarda el refresh en almacenamiento seguro. El JWT de acceso se devuelve en JSON.

## Esquema de errores

```json
{
  "type": "about:blank",
  "title": "Unauthorized",
  "status": 401,
  "code": "invalid_credentials",
  "detail": "The supplied credentials are invalid.",
  "request_id": "<uuid>"
}
```

| Status | Uso |
|---|---|
| `400` | JSON malformado o error de contrato, con detalles de campo que no expongan secretos. |
| `401` | Credencial inválida/expirada; mensaje genérico para login. |
| `403` | Actor autenticado sin permiso o scope. |
| `404` | Recurso ausente o fuera del ámbito autenticado. |
| `409` | Conflicto de estado, cardinalidad o slug; no usar para revelar existencia de email en registro público. |
| `422` | Transición de negocio no válida tras parsear request (p. ej. tenant suspendido). |
| `429` | Límite excedido; incluir `Retry-After`. |
| `503` | Dependencia temporalmente indisponible sin detalle interno. |

## Límites y decisiones de diseño

- Aplicar rate limit separado por IP, plataforma, cuenta normalizada y operación. Respuestas de registro/reset no revelan existencia.
- Paginación cursor-based; limitar `page_size` a 100 y validar filtros/ordenamiento permitidos.
- Los endpoints administrativos nunca devuelven hashes, tokens, contraseñas, OAuth secrets o configuración de otras plataformas.
- No exponer permisos de platform-admin mediante JWT tenant ni confiar en roles/permissions decodificados sin validar firma y contexto.
- Fijar límite de request/response, longitud máxima de correo/nombre/HTML y timeout de proveedores durante F2/F7/F8.
- El contrato requiere revisión del primer consumidor antes de congelar nombres/cookies/CORS. Cambios de operaciones deben actualizar `openapi.yaml`, este documento y diagramas PlantUML afectados en el mismo cambio.
