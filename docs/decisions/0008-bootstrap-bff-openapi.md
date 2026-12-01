# ADR-0008: Bootstrap, clientes browser y contrato OpenAPI

## Estado

Aceptado el 2026-11-30.

## Contexto

IAM necesita aprovisionar plataformas de forma controlada, completar el handoff de login sin exponer credenciales de plataforma a navegadores y mantener un contrato consumible por tooling además de la explicación narrativa.

## Decisiones

1. Crear plataformas y su primera credencial con un comando de gestión Django ejecutado fuera de banda por un operador autorizado. No habrá endpoint público de alta de plataforma. El secreto se imprime una vez; credenciales posteriores se administran por API con permisos de rotación. La recuperación total ocurre mediante operación fuera de banda y queda auditada.
2. Los consumidores web necesitan backend/BFF. El backend inicia o completa el canje del ticket de Google con service credential y PKCE y conserva refresh; el navegador no recibe la credencial IAM ni el refresh token. SPA sin backend fuera del MVP.
3. Versionar OpenAPI 3.1.2 en `docs/openapi.yaml` como contrato machine-readable de API v1. `docs/api-contract.md` conserva rationale, límites y detalles de flujo. Cambiar ambos en conjunto cuando cambie una operación.
4. Usar Docker Compose secrets montados desde archivos protegidos del host para secretos de runtime. Credenciales OAuth de plataforma se cifran en reposo con clave maestra fuera de PostgreSQL. Valores de dominio, callbacks, CORS, cookies y política de archivo se concretan por entorno antes de producción.
5. No habilitar CORS para llamadas browser-to-IAM en el MVP: los consumidores usan backend/BFF y el navegador no recibe credenciales IAM. La ausencia de cabeceras CORS mantiene el acceso cross-origin cerrado. Si se cambia este patrón, agregar allowlist exacta por entorno antes de habilitarlo.

## Consecuencias

- El aprovisionamiento requiere acceso operativo al host y debe quedar cubierto por un runbook.
- El backend consumidor forma parte de la integración; no se debe colocar una service credential en JavaScript de navegador o aplicación móvil.
- OpenAPI y el contrato narrativo deben revisarse junto con los diagramas PlantUML impactados.
- Compose secrets limita la exposición por configuración del servicio, pero los archivos del host siguen requiriendo permisos, cifrado/backup y custodia operativa.

## Alternativas consideradas

- Alta de plataforma por API pública: rechazada porque no existe una autoridad confiable para crear nuevos tenants IAM.
- Handoff directamente desde una SPA: rechazado para el MVP porque no puede custodiar una service credential confidencial.
- Solo contrato narrativo: rechazado porque dificulta generar clientes, validar requests y revisar cambios de API.
