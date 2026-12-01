# ADR-0005: PostgreSQL en Docker Compose y backup-sys a R2

## Estado

Aceptado.

## Contexto

El despliegue inicial será una VM Linux con Docker Compose. La base requiere copia fuera de la VM y un restore probado.

## Decisión

- PostgreSQL es el datastore transaccional único del MVP.
- PostgreSQL corre en VM con Docker Compose; no exponerlo a Internet.
- `backup-sys` ejecuta en modo Compose en la VM y copia a Cloudflare R2.
- Programar backup diario y `pre-deploy`; mantener los tres sets locales predeterminados y 30 días en R2 mediante lifecycle.
- Objetivos iniciales: RPO ≤24 horas y RTO ≤4 horas. El RTO debe medirse con restore cronometrado. Ensayar restore trimestralmente y antes de cambios de riesgo.

## Alternativas

- Backup solo local: no protege ante pérdida de VM/disco.
- Servicio gestionado de PostgreSQL: reduce operación de DB, pero se eligió VM existente.
- WAL/PITR desde inicio: reduce RPO, añade configuración/retención y operación adicional antes de validar necesidad.

## Consecuencias

- Lifecycle R2 debe impedir acumulación ilimitada y el acceso de backup debe ser mínimo.
- Usuario que ejecuta backup-sys requiere acceso a Docker, que equivale a privilegio elevado en el host.
- La meta RTO puede resultar insuficiente; validar en un restore y ajustar con evidencia.
- Secretos de R2 quedan fuera del repositorio y protegidos en el host.
