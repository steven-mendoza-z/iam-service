# ADR-0004: Google OIDC como login upstream de IAM

## Estado

Aceptado como proveedor inicial y uso upstream.

## Contexto

El MVP requiere registro abierto, alta automática con Google y login local. IAM emite JWT propios y no ofrece OIDC a las aplicaciones.

## Decisión

IAM actuará como cliente OIDC de Google. Validará `state`, `nonce`, callback registrado, firma/audience/issuer/expiración y scopes mínimos. Resolverá identidad por `(platform_id, provider, sub)`, nunca por email solo. Autoenlace a cuenta local solo cuando Google reporta email verificado y la cuenta local ya verificó el mismo email normalizado; auditar y notificar. IAM no publica OIDC discovery ni emite ID tokens.

Cada plataforma puede usar la configuración OAuth central de IAM o configurar client ID/secret propios. Secretos propios se cifran en reposo con clave separada. Redirects de retorno se allowlistean por plataforma.

## Alternativas

- OAuth sin OIDC y API de perfil de Google: requiere más lógica de validación y no mejora la identidad estable.
- Enlace únicamente manual: menor riesgo de asociación indebida, pero peor experiencia pese al requisito de autoenlace condicionado.
- Enlace por email no verificado: riesgo inaceptable de tomar una cuenta local.

## Consecuencias

- Las credenciales Google son confidenciales; requieren rotación y separación por plataforma si se configura client propio.
- Una identidad Google puede vincularse a una sola cuenta por plataforma. No se enlazan cuentas entre plataformas.
- El ticket de handoff hacia la aplicación es corto, de un uso y ligado a plataforma/callback; no constituye endpoint genérico OAuth ni sirve como token.
