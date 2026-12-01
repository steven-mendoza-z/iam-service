# Diseño Fase 4 — Login local y sesiones JWT

**Estado:** diseño aprobado por el usuario y revisión de especificación  
**Fecha:** 2026-11-30  
**Alcance:** F4.1–F4.8. La aplicación de referencia es Agronet, como primer consumidor previsto de IAM; su integración se secuencia después de que F4.1–F4.7 estén disponibles.

## Objetivo

Permitir que una cuenta local activa y con correo verificado inicie sesión en el contexto de una plataforma, reciba un access JWT verificable offline y mantenga una sesión renovable/revocable. La identidad, membresías y sesión deben permanecer aisladas por plataforma.

## Enfoque elegido

Implementar el ciclo de tokens con PyJWT y modelos Django propios. El diseño usa claims y claves RS256 explícitos, y permite que los refresh tokens sean opacos, persistidos solo como hash, rotados y revocados por familia cuando se detecta reutilización. No incorporar SimpleJWT con su flujo de refresh JWT ni sesiones Django como credencial de las aplicaciones.

Para passwords nuevos, configurar Argon2id como hasher preferido de Django y conservar los hashers previos compatibles para validar y actualizar hashes existentes. El login requiere cuenta activa y `email_verified_at` no nulo. Alta de cuentas y envío/verificación de email continúan fuera de Fase 4, en Fase 7; el login Google corresponde a Fase 6.

## Flujo de password login

`POST /api/v1/auth/sessions/password` recibe `platform_slug`, `email`, `password` y `tenant_id` opcional. IAM resuelve la plataforma activa y busca el email normalizado solo dentro de ella. Plataforma inexistente/inactiva, cuenta ausente/inactiva/no verificada o contraseña incorrecta deben producir la misma respuesta genérica `401 invalid_credentials`; verificar una cuenta ausente debe ejecutar un hash dummy para reducir diferencias temporales.

Cuando se envía `tenant_id`, IAM verifica que el tenant esté activo y que el usuario tenga membership activa en él. Si no se envía, la sesión empieza en contexto de plataforma con `tenant_id = null`. La respuesta JSON contiene access JWT de 15 minutos, refresh opaco, `expires_in`, `session_id` y el contexto. El BFF de una aplicación browser conserva el refresh token en el servidor y entrega al navegador solo la cookie de sesión propia de la aplicación; nunca reenvía el refresh de IAM al navegador. Cliente nativo recibe el refresh por JSON y lo almacena de forma segura. No se devuelven datos de roles/permisos hasta Fase 5.

Fase 4 no implementa registro, recuperación/cambio de password, verificación de email ni OAuth Google. Los usuarios de prueba/provisión deben estar activos y verificados; sus credenciales nunca se escriben en logs.

## Access JWT y claves

Firmar exclusivamente RS256. Claims: `iss`, `sub` (UUID de PlatformUser), `aud` (identificador estable derivado del UUID de Platform), `iat`, `exp`, `jti`, `sid`, `platform_id` y `tenant_id` nullable. Incluir `kid` en el header. Vigencia máxima 900 segundos y tamaño objetivo inferior a 4 KiB.

IAM conserva la privada en archivo secreto montado y expone solo claves públicas por `GET /.well-known/jwks.json`; no publica OIDC discovery. Soportar rotación superpuesta: una clave activa firma; JWKS publica la activa y las claves públicas anteriores todavía necesarias para validar tokens vigentes. Configurar issuer, `kid` activo, archivo de clave privada y directorio de claves públicas nombradas `<kid>.pem` por entorno; el proceso falla al iniciar si la clave privada activa no tiene su correspondiente clave pública y si la pareja no valida criptográficamente. Para rotar, publicar primero la clave pública nueva, esperar el cache máximo del JWKS, cambiar la clave firmante y conservar la pública anterior al menos 16 minutos tras dejar de firmar con ella (900 segundos de access + 60 segundos de tolerancia). JWKS usa cache máximo de 5 minutos. No generar ni devolver privadas desde endpoints.

## Sesión y refresh

Crear `AuthSession` por login con usuario, plataforma, tenant activo nullable, timestamps, expiración absoluta, revocación y datos mínimos de cliente. Crear el refresh token aleatorio opaco con al menos 256 bits de entropía; persistir únicamente SHA-256 del valor. Guardar cada token de la familia como registro distinto ligado a la sesión, con vencimiento y estado de rotación/consumo para detectar replay.

La vida absoluta de la sesión/refresh es 30 días. `POST /auth/sessions/refresh` recibe refresh token en JSON, lo consume y rota de forma atómica, y devuelve el reemplazo en JSON. Antes de emitir un access nuevo, revalida que platform y user sigan activos/verificados y que, si la sesión tiene tenant activo, tenant y membership sigan activos y pertenezcan a la misma plataforma. Si falla una condición, revoca la sesión/familia y devuelve `401` genérico. Reutilizar un token ya consumido también revoca la sesión/familia completa. `DELETE /auth/sessions/current` acepta refresh token en JSON para identificar y revocar la sesión; access JWT previamente emitido puede seguir válido hasta 15 minutos.

IAM entrega refresh por JSON al BFF/browser o cliente nativo; el BFF nunca lo expone al browser y mantiene su propia cookie de aplicación `Secure`, `HttpOnly`, `SameSite` y `Path`. El cambio de tenant requiere access JWT y refresh token JSON de la misma sesión, revalida estado activo/verificado de platform y user, valida tenant y membership activa, actualiza el contexto de la sesión y rota el refresh en la misma transacción que emite un nuevo access JWT. Si cambia el estado de la cuenta, tenant o membership, no emite credenciales. Devuelve el refresh reemplazado en JSON. El BFF conserva el reemplazo del lado servidor. El tenant activo se conserva al renovar.

## JWKS y autenticación de consumidor

`GET /.well-known/jwks.json` es público y entrega claves RS256 públicas con `kid`, `kty=RSA`, `use=sig`, `alg=RS256` y cache de corta duración compatible con rotación. Los consumidores fijan RS256 y validan firma, issuer, audience, expiración, plataforma y tenant requerido. No hay introspección en cada request ni endpoint OIDC.

## Rate limit y auditoría

Aplicar límites independientes para intentos de password por IP, plataforma y email normalizado, sin revelar existencia de cuenta. Usar almacenamiento compartido en PostgreSQL para coordinar ventanas/contadores entre réplicas, sin agregar Redis. Los umbrales deben ser configurables y se fijan durante el plan de implementación. SQLite local solo valida reglas funcionales, no concurrencia ni coordinación multi-réplica. Responder `429` con `Retry-After` cuando aplique.

Auditar login exitoso/fallido, creación/revocación de sesión, refresh, detección de reuse y cambio de tenant. Cada evento incluye plataforma, actor cuando se conoce, tenant si aplica, acción, resultado, request ID y timestamp. Nunca incluir password, JWT, refresh token ni valores utilizables.

## Endpoints incluidos

- `POST /auth/sessions/password`
- `POST /auth/sessions/refresh`
- `DELETE /auth/sessions/current`
- `GET /auth/sessions/current/tenants`
- `PUT /auth/sessions/current/tenant-context`
- `GET /.well-known/jwks.json`

Los contratos y esquemas de `docs/api-contract.md` y `docs/openapi.yaml` se actualizan junto con la implementación. Los diagramas PlantUML de login y cambio de tenant deben reflejar los modelos y operaciones finales.

## Manejo de errores y transacciones

- Login inválido o no autorizado por estado de cuenta: `401 invalid_credentials` genérico.
- Access/refresh inválido, expirado o revocado: `401` genérico; nunca indicar si el hash/token existió.
- Refresh de sesión cuya cuenta/plataforma/tenant/membership ya no está activa: revocar la familia y responder `401` genérico. El JWT access previamente emitido sigue verificable hasta su expiración (máximo 15 minutos).
- Tenant fuera del ámbito o membership inválida: ocultar recurso con `404` después de autenticar al usuario.
- Límite excedido: `429` con `Retry-After`.
- Refresh rotación, detección de reuse y cambio de contexto deben usar transacciones para impedir doble consumo o estado parcial concurrente.

## No objetivos

Registro y verificación por email, invitaciones, recuperación de password, Google/OAuth, emisión de roles/permisos, MFA, OIDC discovery/introspection y panel admin quedan fuera de esta fase. F4.8 integra Agronet contra el contrato IAM sin dependencia de Supabase una vez desplegados F4.1–F4.7.

## Validación de aceptación

- Las respuestas de login no enumeran plataformas/cuentas y los datos nunca cruzan platform/tenant.
- Passwords nuevos usan Argon2id; password plano nunca se guarda.
- JWT solo firma RS256, respeta claims, expiración y `kid`; JWKS no expone datos privados.
- Refresh es opaco, solo hash persistido, rotación atómica y replay revoca la familia.
- Suspender plataforma, usuario, tenant o membership impide recibir nuevos JWT al refrescar o cambiar tenant; refresh revoca la sesión afectada.
- Logout invalida refresh; access expira como máximo en 15 minutos.
- Cambio/refresh de tenant comprueba membership activa y conserva el contexto elegido.
- Rate limit compartido en PostgreSQL y auditoría no almacenan secretos; pruebas PostgreSQL cubren la concurrencia/replay que SQLite no puede validar.
- Agronet puede iniciar sesión contra IAM, usar el JWT y validar firma/issuer/audience/contexto con JWKS; el browser solo recibe su cookie BFF.
- Actualizar OpenAPI, contrato, diagramas PlantUML, settings por entorno y guía de desarrollo.
