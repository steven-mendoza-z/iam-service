# ADR-0001: Monolito modular Django con aislamiento por plataforma

## Estado

Propuesto para revisar en Fase 1.

## Contexto

IAM servirá varias aplicaciones y tenants, pero comienza con un equipo pequeño y una VM Docker Compose. Separar servicios ahora aumentaría despliegues, secretos, observabilidad y fallos distribuidos sin una necesidad de escala demostrada. El aislamiento de identidad debe ser fuerte aunque el proceso sea compartido.

## Decisión

Construir una aplicación Django/DRF modular con límites de dominio (`platforms`, `accounts`, `tenants`, `roles`, `authentication`, `tokens`, `notifications`, `audit`). PostgreSQL compartido con `platform_id` explícito en los datos scoped. Toda ruta obtiene plataforma desde credencial autenticada o `platform_slug` validado; tenant se comprueba contra su plataforma y membership.

## Alternativas

- Microservicios por dominio: más aislamiento de despliegue, pero demasiada complejidad operacional para el MVP.
- Una aplicación CRUD sin módulos: menor estructura inicial, pero hace fácil mezclar responsabilidades y controles de aislamiento.

## Consecuencias

- Escalar horizontalmente Django es sencillo; PostgreSQL es el estado compartido.
- Una falla de proceso afecta todos los dominios IAM; aislar dependencias externas con timeouts/reintentos.
- Los límites de módulos son convenciones de código; controles de permisos y constraints DB proporcionan barreras reales.
- Extraer un módulo a servicio independiente queda como evolución, no premisa.

## Seguridad

UUIDs no son autorización. Querysets y servicios deben filtrar siempre por plataforma/tenant, y constraints impiden relaciones cruzadas.
