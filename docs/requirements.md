# IAM Service — requisitos

**Estado:** borrador actualizado con decisiones discutidas  
**Stack:** Django + PostgreSQL  
**Última actualización:** 2026-11-30

## 1. Propósito

Construir un servicio IAM reutilizable por Agronet y proyectos futuros. IAM administra credenciales, autenticación, membresías, roles y tokens; cada aplicación consumidora integra el servicio en vez de volver a construir esas capacidades.

IAM no dependerá de Supabase y no será un proveedor OIDC para las aplicaciones. Emitirá JWT propios. El inicio de sesión admitirá contraseña local y proveedores externos OAuth 2.0.

## 2. Modelo de plataforma, usuario y tenant

- **Plataforma:** una aplicación/sistema consumidor registrado en IAM, por ejemplo Agronet. Una plataforma posee su espacio de usuarios, sus tenants, sus roles y la configuración de login que le corresponde.
- **Tenant:** una organización o espacio de trabajo dentro de una plataforma, por ejemplo una empresa cliente de Agronet.
- **Usuario de plataforma:** identidad de una persona dentro de una plataforma. Su correo es único dentro de esa plataforma.
- **Membresía:** relación entre un usuario y un tenant. Un usuario puede tener membresías en varios tenants de la misma plataforma.

Ejemplo: `persona@correo.com` puede tener una cuenta en Agronet y otra cuenta independiente en Fazzty, cada una con su contraseña, identidades externas y sesiones. Dentro de Agronet, su cuenta única puede pertenecer a Agronet Norte y Agronet Sur. Cambiar la contraseña en Fazzty no afecta Agronet.

La credencial y el perfil pertenecen al usuario de plataforma, no a cada membresía. La autorización y el contexto de datos tenant-scoped sí consideran la membresía y el tenant activo.

## 3. Decisiones confirmadas

- Implementar el servicio en **Django**.
- Usar **PostgreSQL** como base de datos.
- Emitir **JWT** para las aplicaciones consumidoras; no ofrecer OIDC discovery ni actuar como authorization server OAuth/OIDC.
- Permitir login local por contraseña y login en IAM con proveedores externos OAuth 2.0.
- Usar **Google como único proveedor externo del MVP**. Añadir proveedores adicionales requiere una decisión de alcance posterior.
- Cada plataforma crea sus propios roles globales (válidos en sus tenants) y roles de tenant (válidos en un tenant); la plataforma define los permisos de cada rol.
- Enviar correo por SMTP configurable; Resend es una opción.
- Mantener las cuentas separadas entre plataformas; el mismo correo puede tener credenciales diferentes en cada una.
- Un usuario de una plataforma puede pertenecer a varios tenants de esa plataforma.
- Enlazar automáticamente una cuenta local con Google cuando se cumplan las condiciones de seguridad especificadas en la sección de aprovisionamiento.

## 4. Reglas de identidad y autorización

1. La restricción de email será única por `(platform_id, normalized_email)`, no global en todo IAM ni por tenant.
2. Para autenticar, IAM necesita conocer la plataforma y resolver la identidad dentro de ella. Nunca buscará una cuenta en otra plataforma como fallback.
3. Una identidad de proveedor externo se resolverá por `(platform_id, provider, provider_subject)`; el correo recibido del proveedor no será la clave de enlace.
4. Un usuario puede tener identidades externas dentro de su plataforma. El enlace Google-local automático solo ocurre dentro de la misma plataforma, con email verificado por Google y por IAM, email normalizado idéntico y sin que esa identidad Google esté ya vinculada a otra cuenta. Rechazar emails no verificados; auditar el vínculo y notificar por correo. El `sub` de Google sigue siendo el identificador estable y único de proveedor.
5. Una sesión puede representar una membresía/tenant activo. IAM y la aplicación deben validar que el usuario pertenece a ese tenant antes de emitir/aceptar autorización tenant-scoped.
6. Los roles globales de una plataforma no son roles de operador global de IAM. La administración interna de IAM, si se necesita, será un ámbito separado.
7. Un rol definido para un tenant no puede otorgar autoridad sobre otros tenants ni sobre administración global de plataforma.
8. Los permisos se validan en el backend; no basta con ocultar acciones en la aplicación cliente.

## 5. OAuth externo y JWT de IAM

OAuth 2.0 por sí solo autoriza acceso delegado y no define de manera portable quién es el usuario. Para convertirlo en login, IAM debe obtener una identidad estable y validada del proveedor: claims de identidad de OIDC cuando el proveedor lo ofrece, o su endpoint oficial de perfil/identidad cuando el flujo del proveedor usa OAuth sin OIDC.

Esto no convierte a IAM en proveedor OIDC. Google implementa el login de usuario con OpenID Connect sobre OAuth 2.0; Microsoft también ofrece OIDC; GitHub permite OAuth y consulta del perfil por API. El IAM puede consumir esos mecanismos como cliente y luego emitir **su propio JWT**, que es el contrato para las aplicaciones consumidoras.

- Solicitar scopes mínimos para identificar al usuario.
- Validar state, redirect URI, respuesta del proveedor y PKCE cuando aplique.
- Usar el subject/ID estable del proveedor, nunca el nombre visible ni el email, como clave de identidad externa.
- Aplicar únicamente la regla condicionada de autoenlace Google-local descrita en §4; no enlazar por correo sin verificar ambas identidades.
- El token emitido por IAM incluirá identificadores de issuer, subject, audience, expiración, plataforma y, cuando aplique, tenant activo y roles autorizados.
- Fase 1 define RS256, rotación `kid` y un endpoint JWKS dedicado. No exponer discovery OIDC como parte de este requisito.

**Decisión:** IAM puede consumir OIDC de Google como cliente para verificar el login. IAM no ofrece OIDC a las aplicaciones consumidoras; su contrato de sesión es JWT propio.

## 6. Aprovisionamiento y correo del MVP

- **Registro abierto:** cualquier persona puede crear una cuenta local de plataforma con email y contraseña.
- **Alta automática con Google:** si el usuario autentica con Google y no existe `(platform, google, sub)`, IAM puede crear la cuenta de plataforma automáticamente.
- El usuario obtiene membresía al crear un tenant (si la política de la plataforma lo permite) o al aceptar una invitación. Crear una cuenta no concede acceso automático a un tenant existente.
- Para enlazar el login Google a una cuenta local existente, exigir `email_verified=true` de Google, correo local ya verificado, coincidencia exacta tras normalización y que el `sub` no esté vinculado a otra cuenta. Auditar y notificar el enlace; si falla cualquier condición, requerir iniciar sesión y vincular explícitamente. Nunca enlazar entre plataformas.
- Configuración Google: la plataforma puede usar la app OAuth compartida de IAM o proporcionar su propio client ID/secret y redirect configuration. Los secretos propios se cifran en reposo.
- **Clientes browser:** para completar login en el MVP, la aplicación consumidora debe tener un backend/BFF. Ese backend inicia el flujo y canjea el ticket de Google con la credencial de plataforma y PKCE; una SPA pura sin backend queda fuera del MVP.
- Administración de roles: el operador de plataforma puede asignar roles globales y tenant-scoped; un administrador de tenant puede asignar solo roles de su tenant y no puede otorgarse privilegios fuera de ese tenant. Cada plataforma configura si una membresía admite un rol o varios.
- El MVP incluye verificación de correo, recuperación de contraseña e invitaciones. Las alertas de seguridad y notificaciones de cambios se dejan para después.
- Cada plataforma configura asunto y HTML para cada correo de autenticación MVP (invitación, verificación y recuperación), como las plantillas de Supabase. La plantilla puede usar variables documentadas de IAM para personalizar nombre/email y mostrar el enlace de acción; no controla destinatario, tokens ni destino de redirección.
- IAM conserva envío, creación y consumo de tokens, selección de destinatario y generación de URL de acción. Variables se escapan por contexto; solo los enlaces construidos por IAM se marcan seguros. No interpolar objetos/metadata arbitraria. Validar callbacks contra allowlist por plataforma y nunca registrar tokens ni URLs sensibles.
- Permitir texto plano por plantilla como campo opcional; si se omite, generar fallback de texto plano. Las plataformas pueden previsualizar y probar versiones en borrador antes de activarlas. SMTP central del servicio (Resend u otro) es el transporte MVP; SMTP propio por plataforma queda fuera hasta aprobarlo. Un dominio/remitente personalizado requiere verificación DNS y SPF/DKIM; mientras tanto se usa el remitente central verificado.

SMTP es el transporte configurable para estos mensajes; Resend es una opción de proveedor.

## 7. Base de datos, despliegue y recuperación

PostgreSQL correrá en una VM con Docker Compose. `backup-sys` enviará copias a Cloudflare R2 en modo `docker-compose`, ejecutando el binario Linux en la VM y usando el servicio PostgreSQL de Compose.

- **Desarrollo local:** SQLite ejecutado directamente desde Python, sin Docker; datos de desarrollo separados de producción. PostgreSQL local es opcional para validar diferencias del motor.
- **Producción:** separar desarrollo, staging y producción; definir si Django y PostgreSQL comparten VM o redes/hosts distintos. No exponer PostgreSQL públicamente.
- **Secretos:** usar Docker Compose secrets respaldados por archivos protegidos en el host, fuera del repositorio y con permisos mínimos; ningún secreto en Git, imágenes, logs ni salida de configuración. La clave privada JWT y el secreto SMTP no se guardan en base de datos. Credenciales OAuth propias por plataforma se cifran en reposo.
- **Migraciones:** usar migraciones Django. Cambios de schema/operaciones deben actualizar diagramas PlantUML.
- **Backups confirmados:** backup diario más backup `pre-deploy` antes de cambios de esquema/despliegue que puedan afectar datos. Fijar versión de backup-sys, alias estable (`iam`), directorio persistente, prefijos por ambiente y credenciales R2 de permisos mínimos.
- **Retención aprobada:** mantener los tres juegos locales predeterminados de backup-sys y 30 días de backups en R2 mediante lifecycle. Revisar consumo/costo tras el primer mes; R2 sirve como copia ante pérdida de VM.
- **Recuperación aprobada como objetivo inicial:** RPO ≤24 h con backup diario y RTO ≤4 h. El RTO es una meta que se debe medir con restore cronometrado en infraestructura comparable; ensayar trimestralmente y antes de cambios operativos grandes. Si se requiere RPO menor que 24 h, incorporar backups más frecuentes o PITR/WAL y probar ese mecanismo.

## 8. Fuera de alcance confirmado por ahora

- IAM como servidor OIDC u OAuth para aplicaciones.
- Supabase.
- Vinculación o fusión automática de cuentas entre plataformas.
- SAML, SCIM, MFA, políticas avanzadas y aprovisionamiento empresarial, hasta acordarlo.
- Funciones de usuario/correo no aprobadas expresamente para la primera entrega.

## 9. Decisiones restantes de F0

1. **Secretos de producción:** confirmar el formato operativo exacto de los archivos protegidos y el mecanismo de cifrado de credenciales OAuth antes del despliegue.
2. **Clientes browser:** concretar dominios/callbacks y valores de cookies, CORS y CSRF al integrar el primer consumidor. El requisito de backend/BFF está aprobado; SPA pura queda fuera del MVP.
3. **Contrato API:** revisar el contrato con el primer consumidor antes de congelar nombres y detalles de transporte. `docs/openapi.yaml` es la especificación machine-readable versionada; `docs/api-contract.md` explica decisiones y flujos.


## 10. Criterios de aceptación

- El mismo email puede tener cuentas independientes en plataformas distintas.
- Un email solo puede identificar una cuenta dentro de una misma plataforma.
- El usuario de una plataforma puede pertenecer a varios tenants de esa plataforma, con roles distintos por tenant.
- Cambiar contraseña o suspender una cuenta afecta solo a esa cuenta de plataforma.
- Ninguna autenticación o membresía se resuelve en otra plataforma como fallback.
- Los roles definidos por una plataforma no se filtran a otra plataforma; roles de tenant no operan en otros tenants.
- OAuth externo resuelve identidad por subject estable; Google puede autoenlazar solo bajo las condiciones estrictas de §4.
- Login local o externo emite JWT de IAM con plataforma y contexto de tenant autorizado.
- Una aplicación valida la firma y los claims esperados de JWT sin consultar Supabase.
- PostgreSQL cuenta con backups automáticos mediante backup-sys y al menos un procedimiento de restore verificado antes de producción.

## 11. Historial de decisiones

| Fecha | Decisión | Estado |
|---|---|---|
| 2026-11-26 | Implementar Django | Confirmada |
| 2026-11-26 | IAM emite JWT y no ofrece OIDC | Confirmada |
| 2026-11-26 | OAuth externo inicia sesión en IAM | Confirmada; Google es el único provider externo del MVP |
| 2026-11-26 | Sin Supabase; SMTP configurable | Confirmada |
| 2026-11-29 | Registro abierto, alta automática por Google, reset/verificación/invitaciones en MVP; alertas después | Confirmada; acceso a tenant por creación permitida o invitación |
| 2026-11-29 | Administración de plataformas por API en MVP; panel después | Confirmada |
| 2026-11-29 | Credenciales de servicio independientes por plataforma; secreto con hash y rotación | Confirmada |
| 2026-11-29 | Google como único proveedor OAuth inicial | Confirmada; IAM lo consume como cliente OIDC |
| 2026-11-29 | La plataforma decide si cada membresía admite uno o varios roles | Confirmada; plataforma y admin tenant asignan dentro de su ámbito |
| 2026-11-29 | JWT RS256 access 15 min + refresh opaco rotatorio, logout revoca refresh | Recomendación aprobada |
| 2026-11-29 | PostgreSQL como base de datos | Confirmada |
| 2026-11-29 | Identidad única por plataforma; membresía a varios tenants de esa plataforma | Confirmada |
| 2026-11-29 | Las plataformas crean sus roles globales y de tenant, y definen sus permisos | Confirmada; asignación delegada con aislamiento por tenant |
| 2026-11-29 | PostgreSQL en VM con Docker Compose; backup-sys diario y pre-deploy hacia R2 | Confirmada; RPO/RTO aprobados como objetivos, medir RTO |
| 2026-11-29 | Google OIDC como cliente upstream y JWT propio para apps | Confirmada |
| 2026-11-29 | Acceso a tenant mediante creación permitida por plataforma o invitación | Confirmada; política de creación pendiente de configuración |
| 2026-11-29 | Autoenlace local-Google por correo | Aprobado con email verificado en ambas identidades, coincidencia normalizada, auditoría y notificación |
| 2026-11-29 | Google OAuth compartido de IAM o credenciales propias por plataforma | Confirmada |
| 2026-11-29 | Asignación de roles por plataforma y administradores de tenant | Confirmada con límites de ámbito |
| 2026-11-29 | Plantillas de correo HTML propias por plataforma; IAM controla variables, tokens y enlaces | Confirmada; SMTP central para MVP |
| 2026-11-29 | Asunto + HTML por correo y plataforma, texto plano opcional con fallback | Confirmada; variables seguras definidas por IAM |
| 2026-11-29 | Retención R2 30 días; objetivo inicial RPO ≤24 h y RTO ≤4 h | Confirmada; medir RTO en restore |
| 2026-11-29 | Contrato API REST v1, scopes de credencial por plataforma, JWT RS256/JWKS y handoff de login Google | Propuesta documentada en Fase 1; revisión de consumidores pendiente |
| 2026-11-30 | Clientes browser completan el login mediante backend/BFF; SPA sin backend fuera del MVP | Confirmada |
| 2026-11-30 | Crear plataformas y credencial inicial mediante comando administrativo fuera de banda; el secreto se muestra una vez | Confirmada; recuperación operativa en runbook |
| 2026-11-30 | OpenAPI 3.1.2 versionada como contrato machine-readable de API v1 | Confirmada; revisión del primer consumidor pendiente |
| 2026-11-30 | Secretos de runtime mediante Docker Compose secrets y archivos protegidos del host | Confirmada; concretar despliegue y cifrado de OAuth en Fase 8 |
| 2026-11-30 | Normalización de email: trim, casefold y dominio IDNA, única por plataforma | Aceptada como base del schema inicial; una migración futura deberá detectar colisiones |





