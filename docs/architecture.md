# Arquitectura técnica

**Estado:** propuesta de Fase 1 basada en `requirements.md`  
**Fecha:** 2026-11-29  
**Stack:** Django, Django REST Framework y PostgreSQL

## Objetivo y límites

IAM será un monolito modular que administra identidades aisladas por plataforma, autenticación local y con Google, tenants, memberships, roles y JWT. Las aplicaciones validan JWT localmente con claves públicas de IAM. IAM no ofrece OIDC ni un servidor OAuth para las aplicaciones.

Un tenant pertenece a una plataforma; un usuario pertenece a una plataforma y puede tener memberships en varios tenants de esa plataforma. Todo acceso de plataforma se deriva de la credencial autenticada; todo acceso de tenant se comprueba contra la relación real en PostgreSQL.

## Bootstrap de plataformas

No existe registro público de plataformas. Un operador autorizado crea cada plataforma y su primera credencial mediante un comando de gestión Django ejecutado en el entorno de despliegue, por ejemplo `python manage.py create_platform --slug agronet --name Agronet`. El comando crea la plataforma, configura scopes y emite una credencial inicial; presenta el secreto completo una sola vez en salida protegida. No aceptar secretos como argumentos de línea de comandos ni guardarlos en logs. La credencial se entrega por un canal seguro al operador del sistema consumidor.

Las credenciales posteriores se crean y revocan por API con `platform:credentials:rotate`, permitiendo solapamiento durante rotación. Si todas se pierden, el operador IAM ejecuta un procedimiento de recuperación fuera de banda (nuevo comando de gestión autenticado en host), registra auditoría y revoca las credenciales comprometidas. El nombre final y las opciones del comando se implementarán en F3/F8.

Los clientes web integran mediante un backend/BFF que conserva la credencial de servicio y el refresh token. El navegador recibe una cookie de sesión propia de la aplicación con `Secure`, `HttpOnly`, `SameSite` adecuado y protección CSRF; no se expone el secreto de plataforma al frontend.

## Vista lógica

```plantuml
@startuml
left to right direction
actor "Usuario" as User
actor "Operador de plataforma" as Operator
actor "Admin de tenant" as TenantAdmin
rectangle "Aplicación consumidora" as Client
rectangle "IAM Service (Django modular)" {
  component "API REST v1" as API
  component "Autenticación\nPassword + Google" as Auth
  component "Cuentas e identidades" as Identity
  component "Tenants y memberships" as Tenancy
  component "Roles y permisos" as Roles
  component "Tokens y claves JWT" as Tokens
  component "Correo SMTP\n+ plantillas por plataforma" as Mail
  component "Auditoría" as Audit
  database "PostgreSQL" as DB
}
cloud "Google OIDC" as Google
cloud "SMTP (p. ej. Resend)" as SMTP
User --> Client
Client --> API : login / administración
Operator --> API : credencial de servicio
TenantAdmin --> API : JWT + permisos
API --> Auth
Auth --> Identity
API --> Tenancy
API --> Roles
Auth --> Google : login externo
Auth --> Tokens : emitir JWT
Tokens --> Client : claves públicas JWKS
Client --> Tokens : validar JWT localmente
Identity --> DB
Tenancy --> DB
Roles --> DB
Tokens --> DB : refresh sessions / rotación
Audit --> DB
Mail --> SMTP
Auth --> Mail
Tenancy --> Mail
@enduml
```

## Componentes Django

Implementar inicialmente en un único despliegue Django/DRF. Los módulos deben tener servicios de dominio y permisos explícitos; evitar que un módulo consulte o modifique modelos ajenos mediante lógica duplicada.

| App Django | Responsabilidad y límites |
|---|---|
| `platforms` | Registro/estado de plataformas, configuración de login, branding, redirects permitidos, políticas de roles y tenant self-service. Resolver el ámbito de credenciales de servicio. |
| `accounts` | `PlatformUser`, email normalizado/verificado, contraseña, estado, reset y registro. La clave de unicidad es plataforma + email normalizado. |
| `tenants` | `Tenant`, `Membership`, invitaciones, creación permitida de tenant y selección de tenant activo. Garantizar tenant-platform ownership. |
| `roles` | Catálogo de roles globales y tenant-scoped, permisos definidos por la plataforma, cardinalidad y asignaciones. |
| `authentication` | Login local, registro, Google OIDC como cliente, callback, enlace de identidades, throttling y sesiones. |
| `tokens` | Emisión/verificación de JWT RS256, rotación de claves/JWKS, refresh tokens opacos y revocación. No es un servidor OIDC. |
| `notifications` | SMTP central, plantillas HTML por plataforma, variables permitidas, invitaciones, verificación y recuperación. |
| `audit` | Eventos de seguridad y administración con actor, plataforma, tenant (si aplica), resultado y request ID; nunca secretos ni tokens utilizables. |
| `common` | IDs, timestamps, normalización de errores, paginación, correlación y utilidades pequeñas sin reglas de negocio. |

Las vistas DRF validan transporte y delegan a servicios de aplicación. Los servicios autorizan el actor y ámbito antes de persistir. PostgreSQL constraints son la última defensa para unicidad y relaciones. Las llamadas SMTP/Google se realizan fuera de transacciones DB largas; cambios sensibles usan estados/eventos persistidos para reintento seguro.

## Modelo de datos

IDs UUID. Fechas en UTC. `created_at` y `updated_at` donde aplique. Estados suspendidos/revocados se conservan para auditoría; no borrar en cascada cuentas, memberships, roles asignados o eventos críticos.

| Entidad | Campos y relaciones principales | Restricciones |
|---|---|---|
| `Platform` | `id`, `slug`, `name`, `status`, `settings` versionados | `slug` único; configuración de una plataforma nunca se hereda de otra. |
| `PlatformCredential` | `platform_id`, `credential_id` público, `secret_hash`, scopes, `expires_at`, `revoked_at`, `last_used_at` | `credential_id` único; almacenar solo hash del secreto, permitir solapamiento de credenciales durante rotación. |
| `WebhookSubscription` / `WebhookDelivery` | Destino HTTPS y secreto cifrado por plataforma; estado de cada evento y reintento por destino | No compartir destinos ni secretos entre plataformas; validación HTTPS y bloqueo de redes privadas; el secreto se muestra al crear o rotar. |
| `AuthorizationInvalidationOutbox` | `platform_id`, `operation_id`, payload de invalidación | Evento durable asociado a plataforma; cada suscripción activa recibe una entrega individual. |
| `PlatformUser` | `platform_id`, email original, `normalized_email`, password hash nullable, email verified, status | Unique `(platform_id, normalized_email)`. Login de contraseña solo si activa y email verificado. |
| `ExternalIdentity` | `platform_id`, `user_id`, provider, `provider_subject`, email observado, verified timestamp | Unique `(platform_id, provider, provider_subject)`; FK user debe pertenecer a misma plataforma. |
| `Tenant` | `platform_id`, slug, name, status, created_by | Unique `(platform_id, slug)`; tenant tiene una sola plataforma. |
| `Membership` | `platform_id`, `tenant_id`, `user_id`, status, joined_at | Unique `(tenant_id, user_id)`; constraint/servicio verifica que tenant y user pertenezcan a `platform_id`. |
| `Role` | `platform_id`, `tenant_id` nullable, code, name, permissions JSON/lista normalizada | `tenant_id IS NULL` significa rol global de plataforma; si no es null, tenant-scoped. Unique global `(platform_id, code)` y unique tenant `(tenant_id, code)` mediante índices parciales. |
| `TenantRoleTemplate` | `platform_id`, code, name, permissions, assignable role templates | Plantilla de plataforma clonada a un tenant al crearlo; no asignable a usuarios directamente. Permite configurar el rol owner de self-service sin compartir un rol mutable entre tenants. |
| `PlatformRoleAssignment` | `platform_id`, `user_id`, `role_id` | Unique `(user_id, role_id)`; user/role en la misma plataforma y role global. |
| `TenantRoleAssignment` | `membership_id`, `role_id` | Unique `(membership_id, role_id)`; role pertenece exactamente al tenant de la membership. Cardinalidad aplica por configuración de plataforma. |
| `OAuthProviderConfig`, `OAuthTransaction`, `OAuthLoginTicket` | Credenciales cifradas, state/nonce/PKCE hashes, ticket de un uso y expiración | Aislados por plataforma; transacción y ticket expiran y se consumen una sola vez. |
| `Invitation` | platform, tenant, email normalizado, roles preasignables, token hash, expiry, state, inviter | Token de un solo uso como hash; roles aprobados y limitados al tenant; no aceptar roles arbitrarios en la respuesta del usuario. |
| `AuthSession` / `RefreshToken` | user, family/session ID, token hash, expiración, rotación/revocación, device metadata mínima | Refresh secreto solo como hash, rotación atómica; reuse revoca la familia. |
| `EmailAction` | platform, user/email, purpose, token hash, expiry, consumed_at | Token de un uso y acotado a propósito; no guardar token utilizable. |
| `EmailTemplate` | platform, purpose, subject, HTML, plain text, version, active | Unique `(platform, purpose, version)`; contenido y variables no cruzan plataformas. |
| `AuditEvent` | platform nullable para eventos IAM internos, actor, tenant nullable, action, object ID, result, request ID, timestamp | Append-only para la aplicación; sin contraseñas, secretos, tokens ni contenido sensible de correo. |

### Normalización y aislamiento de base de datos

- Normalizar email con trim, casefold de la dirección y dominio IDNA en `PlatformUser.save`; conservar también el valor presentado. Esta política alimenta la unicidad `(platform_id, normalized_email)` y se comparte con el backend de autenticación.
- No asumir que UUID equivale a autorización. Toda query de usuario incluye `platform_id`; toda query tenant-scoped filtra tenant desde la plataforma autenticada y comprueba membership.
- Usar FKs compuestas o validación de servicio + constraints/triggers para impedir referencias cruzadas (`platform_id` redundante en tablas de relación facilita enforcement). Documentar cada excepción.
- PostgreSQL valida el ámbito de asignaciones en triggers; el ámbito `platform_id`/`tenant_id` de un rol queda inmutable mientras tenga asignaciones. Desactivar un rol conserva las asignaciones para permitir reactivación, pero deja de incluirlo en nuevos JWT; los JWT existentes pueden conservar los claims hasta 15 minutos.
- Índices para login por `(platform_id, normalized_email)`, proveedor, estado y consultas de memberships/roles. No indexar secretos/token hashes innecesariamente; usar índices únicos donde permiten detectar replay.
- No guardar JWT access tokens. Persistir refresh/action tokens como hash. Config OAuth propio cifrado con clave separada del cifrado de PostgreSQL; credenciales de servicio y contraseñas con hash irreversible.

## Contrato de identidad y autorización

- El consumidor identifica la plataforma en registro/login con `platform_slug`; nunca en una cabecera controlada por usuario sin cotejarla con la credencial/audience.
- Las APIs de plataforma derivan `platform_id` exclusivamente de una credencial de servicio autenticada. No admiten `platform_id` arbitrario en body como selector de ámbito.
- Las credenciales de plataforma guardan hash irreversible del secreto y una lista de scopes; el secreto inicial se muestra una sola vez. Una plataforma suspendida invalida todas sus credenciales para operaciones API. El bootstrap inicial se ejecuta con `create_platform`; la rotación y revocación requieren `platform:credentials:rotate` y no pueden dejar la plataforma sin credenciales activas.
- Las operaciones administrativas F3 son service-credential only. Crear memberships exige tenant y usuario existentes de la misma plataforma; tenant/user IDs de otra plataforma se ocultan con 404 o error genérico equivalente.
- El rol global de plataforma aplica dentro de esa plataforma y no equivale a un operador IAM. Las asignaciones de roles tenant solo afectan su membership y tenant.
- El operador de plataforma administra catálogo de roles, permisos y usuarios de su plataforma mediante credencial de servicio. Un tenant admin autenticado con JWT solo puede asignar roles preexistentes en el tenant activo si tiene permiso reservado `iam.memberships.roles.assign` y uno de sus roles aparece en `assignable_by_role_codes` del rol objetivo; no crea/modifica definiciones ni asigna roles fuera de su tenant.
- `Platform.settings.allow_multiple_global_roles` y `allow_multiple_tenant_roles` controlan cardinalidad por asignación. Al asignar un rol se valida límite y ámbito en la transacción.
- Si `allow_self_service_tenant_creation` es falso, creación de tenant requiere credencial de plataforma. Si es verdadero, cualquier usuario autenticado puede crear uno y recibe únicamente el rol generado desde el `self_service_owner_template_id` configurado por la plataforma; nunca elige su propio rol. Plantillas y roles generados quedan limitados a ese tenant. El estado por defecto recomendado es falso hasta configurarlo.
- Una cuenta recién creada no recibe membresía existente. Puede aceptar invitación o crear un tenant bajo la política anterior.

## Sesiones y JWT

Access JWT RS256 de 15 minutos; claim `kid` para rotación. El JWKS público es un endpoint dedicado; no hay discovery OIDC. El consumidor debe fijar algoritmo RS256 y validar firma, `iss`, `aud`, `exp`, `nbf` si existe y contexto de plataforma/tenant. El login local exige cuenta activa y email verificado; refresh revalida la cuenta/plataforma y, si aplica, tenant/membership antes de emitir más tokens.

Claims contractuales propuestos:

```json
{
  "iss": "https://iam.example.com",
  "sub": "<platform-user-uuid>",
  "aud": "urn:iam:platform:<immutable-platform-uuid>",
  "iat": 1795971600,
  "exp": 1795972500,
  "jti": "<access-token-uuid>",
  "sid": "<auth-session-uuid>",
  "platform_id": "<platform-uuid>",
  "tenant_id": "<active-tenant-uuid-or-null>",
  "roles": ["<role-code>"],
  "permissions": ["<permission-code>"]
}
```

`roles`/`permissions` son el snapshot para el contexto activo: roles globales más los roles del tenant activo. Sin tenant activo solo se emiten claims globales. No aceptar roles de otro tenant en la misma sesión. Mantener el token bajo un tamaño máximo objetivo (4 KiB); si los permisos exceden el límite, ajustar el contrato a claims de rol y validación con el consumidor antes de implementar.

Refresh token opaco aleatorio, almacenado con hash, rotado en cada uso, revocable al logout y con 30 días de vida absoluta. Reutilización de token rotado revoca la familia. Cambios de roles/membresía no invalidan JWT ya emitido; duración máxima del stale authorization es 15 minutos. El tenant switch valida membership activa y rota access/refresh según la sesión.

IAM entrega el refresh en JSON al BFF o cliente nativo. Un BFF de navegador lo conserva del lado servidor y entrega al navegador solo una cookie de sesión propia Secure/HttpOnly/SameSite con defensa CSRF; no pasa el refresh IAM al frontend. Móvil recibe el refresh por JSON y lo guarda en almacenamiento seguro. Prohibir refresh tokens en URL o `localStorage`.

## Disponibilidad, escala y fallos

- Django API es stateless entre réplicas; PostgreSQL y refresh sessions son compartidos. Las claves de firma deben ser iguales/rotables para todas las réplicas.
- Verificación JWT local evita llamar a IAM en cada request de las aplicaciones. Refresh, login, administración y cambios de roles dependen de IAM/PostgreSQL.
- Aislar timeouts y fallos Google/SMTP: login Google no emite sesión ante error de validación; fallos SMTP se guardan como estado reintentable y no hacen rollback de una cuenta válida salvo que el flujo exija correo antes de conceder acceso.
- Aplicar rate limits distribuidos para login, alta, reset, OAuth y operaciones de administración; el backend requiere un almacenamiento compartido cuando existan réplicas. Umbrales quedan para F8.
- Alertas operativas posteriores al MVP no bloquean diseño; health/readiness, logs estructurados y métricas se incluyen en F2/F8.

## Decisiones que quedan para fases posteriores

- Bootstrap de primera plataforma/credencial mediante comando administrativo fuera de banda, detallado en la sección Bootstrap de plataformas.
- Contrato final de entrega de tokens/cookies y CORS/CSRF al conocer dominios y tipos de cliente.
- Umbrales rate limit, política de bloqueo y expiración de invitaciones/acciones.
- Política final de email normalization y si asuntos/texto plano son editables junto al HTML.
- Cardinalidad independiente de roles globales versus tenant-scoped; el diseño contempla flags separados.
- Política de creación self-service de tenant, owner role y defaults por plataforma.
- Implementación y pruebas de constraints compuestas; usar FKs/checks/índices parciales o trigger cuando Django no exprese la regla directamente.
