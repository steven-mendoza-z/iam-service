# ADR-0002: Identidad scoped a plataforma y roles globales/tenant

## Estado

Aceptado; el schema inicial y backend de autenticación por plataforma se establecieron en Fase 2.

## Contexto

El mismo correo puede representar cuentas independientes en distintas aplicaciones. En una plataforma, una cuenta puede ser miembro de múltiples tenants. Las plataformas crean roles y permisos; el administrador tenant recibe capacidad delegada limitada.

## Decisión

- `PlatformUser` es identidad dentro de una plataforma, con unicidad `(platform_id, normalized_email)`.
- Django usa `AUTH_USER_MODEL=accounts.PlatformUser` desde la migración inicial. El backend de autenticación requiere siempre `platform_slug` o `platform_id`; nunca autentica email globalmente.
- No se conectan los grupos/permisos globales de Django al usuario de plataforma. Los roles IAM tendrán sus propias entidades con ámbito de plataforma/tenant.
- `Tenant` tiene exactamente una plataforma. `Membership` relaciona usuario/tenant de esa misma plataforma, unique por `(tenant_id, user_id)`.
- Un `Role` tiene alcance global de plataforma o alcance de un tenant concreto. Una asignación de rol nunca cruza el alcance.
- Cada plataforma define cardinalidad de roles globales y tenant-scoped mediante flags independientes.
- Auto-creación de tenant requiere `allow_self_service_tenant_creation`; la plataforma configura templates tenant-scoped, IAM los instancia al crear el tenant y asigna el owner role fijado por política. El usuario creador no aporta permisos.
- El operador de plataforma administra catálogo, permisos y roles mediante service credential. Un administrador tenant con permiso `iam.memberships.roles.assign` puede asignar roles existentes dentro de su tenant y solo según la política `assignable_by` definida por la plataforma.

## Alternativas

- Email global único: impediría cuentas/passwords independientes entre productos.
- Roles fijos globales en código: no satisface que plataformas definan sus permisos.
- Solo service credential para asignar roles tenant: no permite delegación administrativa dentro del tenant.

## Consecuencias

- Email normalizado y consultas deben incluir plataforma.
- Constraints/índices parciales expresan unicidad global versus tenant.
- Claim JWT refleja el contexto tenant activo y combina roles globales con roles de ese tenant solamente.
- Permisos de aplicación son strings definidos por plataforma; permisos reservados `iam.*` gobiernan operaciones propias de IAM.
- Cambios de rol afectan tokens ya emitidos en hasta 15 minutos; cada plataforma debe aceptar esa ventana para autorización offline.
