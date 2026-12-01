# IAM Service

Servicio IAM multi-tenant independiente para Agronet y proyectos futuros. Centraliza login y autorización manteniendo cuentas aisladas por plataforma y membresías por tenant.

## Estado

El servicio implementa administración multi-plataforma, JWT, roles scoped, login con Google, verificación/reset/invitaciones por email y configuración inicial de producción. El desarrollo local usa SQLite sin Docker; producción usa PostgreSQL y Docker Compose. La integración de Agronet y el despliegue externo siguen pendientes.

- [Requisitos](docs/requirements.md)
- [Fases y tareas de implementación](docs/implementation-plan.md)
- [Arquitectura técnica y modelo de datos](docs/architecture.md)
- [Contrato de API v1](docs/api-contract.md)
- [Contrato OpenAPI v1](docs/openapi.yaml)
- [Configuración de desarrollo y entornos](docs/development-setup.md)
- [Despliegue y operación](docs/deployment.md)
- [Backup y restore](ops/backup/restore-runbook.md)
- [Decisiones arquitectónicas (ADR)](docs/decisions/)
- [Diagramas PlantUML](docs/diagrams/)

La especificación OpenAPI es el contrato machine-readable de v1. Revisa el [plan de implementación](docs/implementation-plan.md) para tareas completas y bloqueos del MVP.
