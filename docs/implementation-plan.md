# Plan de implementación

**Estado:** propuesta basada en `docs/requirements.md`  
**Actualizado:** 2026-11-30  
**Stack:** Django + PostgreSQL  
**Nota:** no empezar implementación de autenticación hasta aprobar los documentos de arquitectura/contratos y cerrar las decisiones de F0 que la bloquean.

## Modelo base del plan

```text
IAM
└── Platform (app consumidora; espacio de identidad aislado)
    ├── PlatformUser (email único dentro de esta plataforma; credenciales propias)
    ├── Tenant (organización dentro de la plataforma)
    ├── Membership (PlatformUser ↔ Tenant; permite muchos tenants por usuario)
    ├── PlatformRole (rol global dentro de esa plataforma)
    ├── TenantRole (rol limitado a un tenant)
    └── ExternalIdentity (platform + provider + subject → PlatformUser)
```

El correo puede repetirse entre plataformas con cuentas y contraseñas independientes. Dentro de una plataforma, un solo usuario puede tener membresía en varios tenants. No resolver identidad o autorización cruzando plataformas.

## Dependencias

```text
F0 Alcance y decisiones
  → F1 Diseño técnico y contratos
    → F2 Fundación Django/PostgreSQL
      → F3 Plataformas, tenants e identidades
        ├→ F4 Login local + JWT
        ├→ F5 Roles y permisos
        └→ F6 OAuth externo
          → F7 Correo/ciclo de vida (solo casos aprobados)
            → F8 Seguridad, backup/restore y producción
```

## Fase 0 — Cerrar decisiones (actual)

- [x] **F0.1 Definir relación plataforma/tenant.** Plataforma = sistema consumidor; tenant = organización dentro de la plataforma; un usuario puede pertenecer a varios tenants.
- [x] **F0.2 Definir unicidad de email.** Único por plataforma; las cuentas de plataformas distintas son independientes.
- [x] **F0.3 Definir alta de cuenta.** Registro local abierto y creación automática al primer login Google. La membresía se obtiene al crear un tenant si la plataforma lo permite, o mediante invitación.
- [x] **F0.4 Elegir proveedor inicial.** Google es el único proveedor del MVP; IAM consume OIDC de Google, pero no ofrece OIDC a las aplicaciones.
- [x] **F0.5 Definir integración y tokens.** API-only, credencial de servicio propia por plataforma y JWT aprobados. Cada plataforma puede usar OAuth Google central o configurar sus credenciales propias.
- [x] **F0.6 Definir propiedad/cardinalidad de roles.** Plataforma y administradores tenant pueden asignar; tenant admin queda limitado a su tenant. La plataforma decide si una membresía admite uno o varios roles.
- [x] **F0.7 Definir email MVP.** Reset, verificación e invitaciones; alertas después. Cada plataforma define asunto + HTML por tipo y texto plano opcional, al estilo Supabase; IAM controla tokens, variables, destinatarios y callbacks. SMTP central para MVP.
- [x] **F0.8 Elegir DB/ejecución y secretos.** PostgreSQL en VM con Docker Compose; Compose secrets desde archivos protegidos en host. OAuth propio cifrado con clave maestra montada como secreto.
- [x] **F0.9 Elegir sistema/cadencia inicial de backups.** backup-sys en modo Compose hacia Cloudflare R2, diario y `pre-deploy`; 30 días en R2, RPO ≤24 h y RTO inicial ≤4 h aprobados. Medir el RTO con restore.
- [x] **F0.10 Cerrar decisiones de operación e integración.** Secreto runtime mediante Compose secrets; bootstrap fuera de banda con comando Django; clientes browser mediante backend/BFF obligatorio; contrato OpenAPI 3.1.2 publicado. Queda concretar valores por entorno y revisar contrato con el primer consumidor.

### Recomendación para F0.5 — tokens (aprobada)

- Access token JWT firmado con **RS256** y expiración de **15 minutos**. Solo IAM conserva la clave privada; cada plataforma valida con clave pública.
- Incluir `kid` para rotación y exponer las claves públicas mediante un endpoint JWKS dedicado. JWKS por sí solo no convierte IAM en un proveedor OIDC; no se publicará discovery OIDC.
- Claims mínimos: `iss`, `sub` (usuario dentro de plataforma), `aud` (plataforma), `iat`, `exp`, `jti`, `platform_id` y `tenant_id` cuando el token represente un tenant activo. Añadir roles/permisos según contrato.
- Refresh token opaco, aleatorio, persistido solo como hash, rotado en cada uso y revocado al logout. Si se reutiliza un refresh ya rotado, revocar la familia de esa sesión.
- Logout invalida refresh inmediatamente; access token restante puede durar hasta 15 minutos. Evitar consulta IAM en cada request.
- Refresh con 30 días de duración absoluta, según recomendación aprobada.
- En navegador, cookies `Secure`, `HttpOnly`, `SameSite` según el despliegue; móviles guardan refresh en almacenamiento seguro. Evitar tokens duraderos en `localStorage`.

### Recomendación para F0.8 — secretos de la VM

Para el MVP de una VM, usar archivos de secretos fuera del repositorio, propiedad de `root`/cuenta de despliegue y con permisos mínimos. Declarar secretos Docker Compose y concederlos solo a los servicios que los necesitan; Compose los monta como archivos, pero no los cifra en reposo como Docker Swarm. Asegurar el disco/volumen de la VM y respaldar el material de recuperación de manera controlada.

- Clave privada JWT, password de PostgreSQL y credenciales SMTP: archivos montados como secretos; nunca incluirlos en la imagen o variables visibles en logs.
- Secretos OAuth de cada plataforma: cifrados en PostgreSQL con una clave maestra separada, montada como secreto. IAM necesita recuperarlos para intercambiar el authorization code; no se pueden guardar solo como hash.
- Credencial de servicio de plataforma: mostrar una vez y guardar solo su hash; permitir crear una nueva y revocar la anterior.
- `backup-sys` corre como binario en host en modo Compose; guardar sus claves de R2 en un `EnvironmentFile` externo con acceso limitado a la cuenta que ejecuta el backup. Ese usuario necesitará acceso a Docker Compose, que es privilegio elevado sobre el host.
- Para más de una VM/equipo operativo, migrar estos secretos a un gestor dedicado en lugar de compartir archivos manualmente.

**Salida:** política de alta/membresía, OAuth upstream, asignación de roles, bootstrap, clientes browser y formato de contrato cerrados; valores de despliegue se fijan en F8.


## Fase 1 — Arquitectura y contratos

- [x] **F1.1 Delimitar módulos Django.** Módulos `platforms`, `accounts`, `tenants`, `roles`, `authentication`, `tokens`, `notifications`, `audit` y `common` documentados en `docs/architecture.md`.
- [x] **F1.2 Diseñar esquema PostgreSQL.** Entidades, unicidad scoped a plataforma, roles, memberships, sesiones y constraints documentados en `docs/architecture.md`.
- [x] **F1.3 Definir autenticación de consumidores.** Credencial por plataforma con ID público, secreto hasheado, scopes mínimos, rotación y revocación en `docs/api-contract.md` y ADR-0006.
- [x] **F1.4 Definir API.** Rutas v1, auth, payloads, handoff Google, administración, errores y paginación en `docs/api-contract.md` y contrato machine-readable `docs/openapi.yaml`.
- [x] **F1.5 Definir claims JWT.** Issuer, subject scoped, audience, tiempos, platform, tenant activo y claims autorizados en `docs/architecture.md` y ADR-0003.
- [x] **F1.6 Definir errores y validación de autorización.** Errores genéricos, 404 para ámbitos ajenos, permisos y validaciones de platform/tenant en `docs/api-contract.md`.
- [x] **F1.7 Crear diagramas PlantUML.** Contexto, modelo lógico y secuencias de password login, Google login y cambio de tenant en `docs/diagrams/`.
- [x] **F1.8 Registrar ADR.** Modular monolith, identidad/roles, JWT, Google, PostgreSQL/backup, credenciales de plataforma y plantillas de correo en `docs/decisions/`.

**Salida:** diseño, OpenAPI y contratos de F1 documentados para revisión. Nombres de dominio, callbacks, cookies y parámetros concretos de secretos se fijan al integrar el primer consumidor y desplegar F8.

## Fase 2 — Fundación Django y PostgreSQL

- [x] **F2.1 Crear proyecto Django y módulos** con nombres de código en inglés.
- [x] **F2.2 Definir `AUTH_USER_MODEL` desde la primera migración**, con identidad scoped a plataforma; evitar postergar este punto.
- [x] **F2.3 Configurar Django REST Framework** con JSON-only, permiso seguro por defecto y esquema OpenAPI.
- [x] **F2.4 Configurar PostgreSQL, migraciones y conexión por entorno.**
- [x] **F2.5 Separar settings local/test/staging/prod y cargar secretos desde archivos montados/gestor seguro; no leer secretos desde Git.**
- [x] **F2.6 Crear health/readiness, logging estructurado y request IDs.**
- [x] **F2.7 Configurar desarrollo local sin contenedores** con SQLite; PostgreSQL Compose se reserva para despliegue.
- [x] **F2.8 Configurar CI, lint, análisis estático y validaciones de migraciones.**
- [x] **F2.9 Documentar setup local y variables necesarias.**

**Salida:** arranque reproducible y migración inicial limpia. Los modelos de plataforma y usuario son mínimos para anclar `AUTH_USER_MODEL`; configuración y operación funcional se completan en F3.

## Fase 3 — Plataformas, tenants, usuarios y memberships

- [x] **F3.1 Implementar Platform.** Estado/settings y credenciales de servicio con scopes, hash, expiración, revocación y bootstrap de primera plataforma.
- [x] **F3.2 Implementar Tenant ligado a Platform.** Slug único por plataforma y estado activo/suspendido.
- [x] **F3.3 Implementar PlatformUser ligado a Platform.** Email normalizado único por plataforma; hash de contraseña gestionado por Django.
- [x] **F3.4 Implementar Membership.** Relacionar usuario con varios tenants de la misma plataforma; función opcional y estado por membresía.
- [x] **F3.5 Implementar ExternalIdentity.** Unicidad por plataforma/proveedor/subject estable; validación de propiedad de plataforma y servicio de enlace auditado. La política Google se aplica en F6.5.
- [x] **F3.6 Resolver platform/tenant en requests.** API deriva plataforma de credencial activa y filtra tenants/memberships por ownership antes de leer o mutar.
- [x] **F3.7 Añadir administración segura de plataformas, tenants, usuarios existentes, memberships y credenciales** con scopes, aislamiento y ocultamiento 404 de ámbitos ajenos.
- [x] **F3.8 Registrar auditoría de altas, suspensiones, membresías, credenciales y vínculos de identidad.**
- [ ] **F3.9 Validar aislamiento.** Las pruebas automatizadas de aislamiento y administración pasan en SQLite; validar los triggers de integridad al levantar PostgreSQL para despliegue.

**Validación de F3.9:** 8 pruebas Django de aislamiento y API pasan en SQLite; Ruff, Django system checks, coherencia de migraciones, aplicación de migraciones SQLite en memoria y parseo OpenAPI pasaron. Los triggers específicos de PostgreSQL quedan para validar en el entorno de despliegue, que es el único que usará ese motor.

**Salida:** modelo de cuenta por plataforma y pertenencia multi-tenant sin acceso cruzado.

## Fase 4 — Login local y JWT de IAM

- [x] **F4.1 Configurar hasher de contraseña Django y política aprobada.** Argon2 para hashes nuevos y PBKDF2/PBKDF2SHA1 para verificar hashes heredados; Django nunca almacena contraseñas recuperables.
- [x] **F4.2 Implementar login con plataforma explícita.** Resolver email exclusivamente en la plataforma solicitada y devolver errores genéricos para credenciales, cuenta y verificación inválidas.
- [x] **F4.3 Crear selección/validación de tenant activo** si una persona pertenece a varios tenants. El login acepta tenant opcional; el cambio contextual valida membership y estado.
- [x] **F4.4 Emitir JWT firmado por IAM** con issuer, audience, expiración y contexto mínimo aprobado. RS256 y `kid`; sin claims de roles antes de F5.
- [x] **F4.5 Implementar refresh/logout/revocación** solo según decisión F0.5. Refresh opaco hasheado, rotación, detección de reuse, revocación de sesión y cambio de tenant.
- [x] **F4.6 Distribuir/rotar claves públicas** según el método elegido; exponer JWKS, validar el par activo al iniciar y documentar la secuencia de rotación.
- [x] **F4.7 Añadir limitación de intentos, rate limits y auditoría de autenticación** definidos en F0. Counters transaccionales compartidos en PostgreSQL; SQLite local no valida concurrencia entre réplicas.
- [ ] **F4.8 Integrar Agronet como primera aplicación consumidora** para validar el contrato sin dependencia de Supabase. El BFF debe validar el JWT y resolver el perfil por `sub` UUID de IAM. No puede migrarse aún: los perfiles guardan `supabase_user_id`, la identidad y los tenants locales siguen dependiendo de Supabase, y se requiere una migración explícita de cuentas/memberships antes del corte.

**Validación F4.1–F4.7:** `ruff check`, `ruff format --check`, `manage.py check` con SQLite local y `makemigrations --check --dry-run` pasan. No se ejecutó la suite de pruebas. F4.8 requiere resolver el mapeo entre el UUID `sub` de IAM y el perfil Agronet, que actualmente se enlaza mediante el subject de Supabase; el JWT acordado no contiene email y no se debe inferir identidad por correo.

**Salida:** login local produce JWT verificable y acotado a plataforma/tenant.

## Fase 5 — Roles globales de plataforma y roles de tenant

- [x] **F5.1 Implementar catálogo de roles propiedad de Platform.** Separar ámbito global de plataforma y ámbito tenant.
- [x] **F5.2 Implementar permisos y asignaciones** según modelo acordado; una membresía puede tener uno o varios roles. La API permite consultar y reemplazar asignaciones globales, tenant admin por plataforma y delegación tenant acotada.
- [x] **F5.3 Implementar roles globales de plataforma** sin confundirlos con los operadores internos de IAM.
- [x] **F5.4 Autorizar endpoints de administración de roles** por credencial de plataforma o permiso delegado tenant.
- [x] **F5.5 Definir cómo la revocación/cambio de roles afecta JWT existentes.** Los claims son snapshot hasta 15 minutos; no se invalidan access JWT existentes al instante. Desactivar rol excluye sus claims en los próximos JWT y conserva asignaciones; reactivarlo vuelve a aplicar las asignaciones existentes.
- [x] **F5.6 Auditar altas, cambios y revocaciones de roles.**
- [ ] **F5.7 Validar que los roles no se filtren entre plataformas ni entre tenants.** La API y triggers ahora comprueban el ámbito al crear asignaciones y PostgreSQL impide cambiar el ámbito de un rol ya asignado. Falta ejecutar pruebas automatizadas de aislamiento y aplicar/validar el trigger en PostgreSQL.

**Salida:** una plataforma puede administrar su vocabulario de roles sin afectar al resto.

## Fase 6 — Login con proveedores externos

- [x] **F6.1 Elegir e implementar cliente OAuth upstream** con callback controlado por IAM (cliente pequeño basado en protocolo HTTP/OIDC de Google; sin dependencia de Supabase).
- [x] **F6.2 Configurar Google como proveedor inicial**; soportar credenciales centrales o propias por plataforma con secreto cifrado.
- [x] **F6.3 Validar state, redirect URI, PKCE y tokens/claims del proveedor.**
- [x] **F6.4 Obtener el ID estable del proveedor y resolver por platform/provider/subject.**
- [x] **F6.5 Resolver primer login** con alta automática y autoenlace restringido a email Google verificado + email local ya verificado; registrar vínculo en auditoría.
- [x] **F6.6 Emitir JWT propio de IAM** una vez validado el proveedor.
- [x] **F6.7 Manejar errores y cancelación del callback sin sesión parcial.**
- [ ] **F6.8 Validar cada proveedor en entorno de desarrollo/staging.** Google es el único proveedor MVP. El flujo ahora usa PKCE independiente en el intercambio IAM↔Google y conserva el PKCE de la aplicación para canjear el ticket IAM; falta ejecutar el flujo con credenciales y callback registrados en Google.

**Salida:** Google permite login sin que IAM ofrezca OIDC a las aplicaciones ni cruce identidades entre plataformas.

## Fase 7 — SMTP y ciclo de vida de cuentas

- [x] **F7.1 Implementar adaptador SMTP** configurable, sin depender de Resend en el dominio.
- [x] **F7.2 Implementar los emails MVP:** invitación, verificación y recuperación de contraseña.
- [x] **F7.3 Permitir que cada plataforma cargue HTML para las plantillas MVP**, con variables acotadas, escape, callbacks IAM, redirects allowlisted, remitente central y fallback texto.
- [x] **F7.4 Usar tokens de un solo uso, hash en base de datos y expiración** en cada flujo sensible.
- [x] **F7.5 No revelar existencia de la cuenta en respuestas de reset/verificación.**
- [x] **F7.6 Registrar resultado de envío sin guardar destinatario/token/URL sensible.**
- [ ] **F7.7 Validar configuración con Resend SMTP u otro proveedor escogido.** Runbook de prueba preparado con el endpoint de test delivery; requiere credenciales SMTP, remitente verificado y entorno de staging.

**Salida:** invitación, verificación y recuperación funcionan mediante SMTP; cada plataforma aplica su branding permitido.

### Plantillas de correo por plataforma

- Cada plataforma configura asunto y HTML por cada tipo de correo de autenticación MVP; texto plano es opcional con fallback generado. IAM conserva la lógica de destinatarios, emisión/consumo de tokens, envío y callbacks.
- Definir un catálogo acotado de variables; escapar HTML por defecto, reservar variables seguras para enlaces construidos por IAM y validar URLs de retorno contra allowlist por plataforma.
- Validar las variables permitidas al guardar, ofrecer preview y prueba de envío y mantener fallback de texto plano. Escapar valores por contexto HTML y nunca registrar tokens o enlaces con credenciales.
- Usar SMTP central del servicio en el MVP. No permitir remitentes `From` arbitrarios; usar dominio verificado central. Remitente/dominio propio requiere control DNS y SPF/DKIM. SMTP propio por plataforma queda para una decisión futura.

### Retención y recuperación aprobadas

- Conservar los tres juegos locales que retiene backup-sys por defecto y definir lifecycle de R2 para 30 días; guardar localmente en volumen persistente, pero considerar R2 como copia ante pérdida de VM.
- Objetivo MVP aprobado: RPO ≤24 h (backup diario) y RTO ≤4 h como meta inicial; medir con restore cronometrado en infraestructura comparable.
- Ejecutar una restauración trimestral en ambiente no productivo y antes de migraciones/despliegues de riesgo. `pre-deploy` protege frente a fallos de cambios, pero no sustituye copias diarias ni una política de retención.
- Un RPO menor que 24 h requiere más frecuencia o recuperación a un punto en el tiempo con WAL; decidirlo según criticidad/costo después de observar uso y pérdida aceptable.

## Fase 8 — Seguridad, backup-sys y producción

- [x] **F8.1 Revisar amenazas y separación** entre plataforma, tenant, cuentas, roles, OAuth y tokens. Hallazgos y riesgos residuales en `docs/security-review.md`.
- [x] **F8.2 Configurar HTTPS, política CORS, rate limits, secretos y logs sin tokens/contraseñas.** Producción fuerza HTTPS y HSTS; CORS permanece cerrado porque el MVP exige BFF. Ver `docs/security-review.md`; falta validar dominio/proxy al desplegar.
- [ ] **F8.3 Terminar auditoría, métricas, health/readiness y alertas.** Auditoría y health/readiness están implementados; falta decidir/instalar métricas y conectar alertas al canal operativo.
- [ ] **F8.4 Integrar backup-sys release con destino R2** para PostgreSQL. Configuración/ejemplos y runner están en el repo; el checkout local no tiene tags y falta verificar una release publicada, fijarla e instalarla.
- [x] **F8.5 Preparar Docker Compose de PostgreSQL en VM Linux:** el runner Compose queda configurado para alias `iam`, service `db`, DB/user y env de contraseña; instalarlo en la VM sigue pendiente.
- [x] **F8.6 Si PostgreSQL es gestionado/remoto:** No aplica al MVP aprobado: PostgreSQL corre en la misma VM mediante Docker Compose; se usa `docker-compose` mode.
- [ ] **F8.7 Configurar destino Cloudflare R2** con identidad de almacenamiento de permisos mínimos y prefijo separado por ambiente; usar lifecycle para retención remota.
- [ ] **F8.8 Configurar backup diario y `pre-deploy`, retención R2 de 30 días y objetivos RPO ≤24 h/RTO ≤4 h. Timer, script y runbook están versionados; falta configurar VM/R2 y medir restore.**
- [ ] **F8.9 Crear alertas ante exit code/fallo de backup; no continuar despliegue si falla backup `pre-deploy`.**
- [ ] **F8.10 Practicar restore en entorno no productivo** y medir RTO; confirmar selección de backup antes de restaurar porque restore reemplaza la base objetivo.
- [x] **F8.11 Escribir runbook de backup/restore y política de claves.** `ops/backup/restore-runbook.md` cubre recuperación; `docs/deployment.md` detalla rotación JWT y establece que la clave OAuth no se debe cambiar hasta implementar re-encriptación transaccional.
- [ ] **F8.12 Validar criterios de aceptación e integrar primera plataforma consumidora.**

**Salida:** backups verificables, restore ensayado, recuperación y responsabilidades documentadas.

## Definition of Done por tarea

1. La tarea satisface sus criterios y las decisiones aprobadas.
2. No cruza datos/identidades/roles entre plataformas o tenants.
3. No introduce dependencia con Supabase ni expone OIDC desde IAM.
4. Actualiza contratos y documentación relacionada; cambios de schema/operaciones actualizan diagramas PlantUML.
5. Pasa las validaciones de esa tarea y no registra secretos, contraseñas ni tokens utilizables.

## No incluido en el plan hasta nueva decisión

SAML, SCIM, MFA, IAM como proveedor OAuth/OIDC, políticas avanzadas, autoregistro público, interfaz de administración y flujos de email que no se aprueben para la primera versión.



