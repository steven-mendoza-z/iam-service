# ADR-0003: Access JWT RS256 y refresh token opaco

## Estado

Aceptado como recomendación de tokens.

## Contexto

Aplicaciones consumidoras deben validar tokens sin consultar IAM en cada request. Las sesiones requieren logout, refresh rotatorio y revocación ante reuse.

## Decisión

- Firmar access tokens RS256; duración 15 minutos, `kid` obligatorio y rotación con publicación superpuesta de clave antigua/nueva.
- Publicar un JWKS dedicado con claves públicas; no exponer OIDC discovery.
- Claims: `iss`, `sub`, `aud`, `iat`, `exp`, `jti`, `sid`, `platform_id`, `tenant_id` y roles/permisos del contexto activo.
- Refresh opaco aleatorio, persistido como hash, rotación por uso, revocación al logout, revocación de familia si se reutiliza uno rotado, vida absoluta de 30 días.
- Aplicaciones validan allowlist de algoritmo, firma, issuer, audience, expiración y tenant cuando es requerido.

## Alternativas

- HS256 compartiría secreto de firma con consumidores y permitiría a cada consumidor emitir tokens.
- Consulta de introspección en cada request añade dependencia y latencia durante autorización.
- JWT de larga duración reduce refresh, pero extiende la ventana de acceso tras revocación.

## Consecuencias

- IAM debe proteger la clave privada y ejecutar rotación coordinada.
- Claims son snapshot; revocación/cambio de permisos tarda como máximo 15 minutos en reflejarse en tokens existentes.
- Los permisos no deben producir tokens sin límite; se establece objetivo de tamaño máximo de 4 KiB y se revisará el diseño si se excede.
- Para riesgo que requiera revocación inmediata, un consumidor tendrá que consultar un mecanismo de sesión/versionado (fuera de contrato offline actual).
