# ADR-0006: Credenciales de servicio por plataforma

## Estado

Propuesto para revisar en Fase 1.

## Contexto

Cada plataforma debe administrar exclusivamente su propio espacio. Estas integraciones son server-to-server y requieren rotación/auditoría.

## Decisión

Emitir credenciales independientes por plataforma con un identificador público y secreto aleatorio de alta entropía. Mostrar el secreto una vez, persistir solo un hash lento seguro, asignar scopes explícitos, permitir credenciales superpuestas durante rotación y revocación individual. Crear plataformas y su credencial inicial mediante comando Django ejecutado fuera de banda; credenciales posteriores se gestionan por API. Una credencial no puede registrar o administrar otras plataformas.

## Alternativas

- Secreto compartido global: cualquier filtración cruza todos los clientes.
- JWT service credential: complica revocación y amplía el contrato; scopes cambian menos que la expiración de token.
- API key única por plataforma sin scopes/rotación: limita aislamiento de operaciones y hace rotaciones disruptivas.

## Consecuencias

- Guardar identificador para lookup y comparar secreto hash sin filtrar información temporal.
- Auditar actor/plataforma/scope; limitar por IP y operación cuando proceda.
- Definir bootstrap/recuperación de credential en runbook; evitar endpoint de auto-registro de plataformas.
