# ADR-0007: Plantillas de autenticación por plataforma

## Estado

Aceptado.

## Contexto

Cada plataforma debe controlar la apariencia de sus correos de autenticación. El transporte SMTP, tokens, destinatarios y enlaces de acción pertenecen al servicio IAM.

## Decisión

- Cada plataforma guarda versiones de asunto + HTML para invitaciones, verificación de email y recuperación de contraseña. Texto plano es opcional; IAM puede generar un fallback.
- Las plantillas usan únicamente variables publicadas por IAM y aplicables a ese propósito, por ejemplo nombre de plataforma, email y URL de acción segura.
- IAM inserta variables con escape contextual por defecto. Los enlaces de acción se crean dentro del servicio; el template no puede proporcionar token ni cambiar destinatario/callback.
- Un cambio se guarda como borrador, valida las variables y se previsualiza/prueba sin token válido antes de activarse. Se conserva la última versión activa para rollback.
- Enviar mediante SMTP central de IAM en el MVP. No aceptar un `From` no verificado ni HTML arbitrario con scripts/event handlers; dominio propio requiere verificación y SPF/DKIM.

## Alternativas

- Solo campos de branding controlados: más sencillo y seguro, pero no cumple la personalización HTML solicitada.
- HTML libre sin variables controladas: flexible, pero facilita enlaces erróneos, XSS en preview y exposición/alteración de tokens.
- SMTP propio por plataforma desde inicio: añade almacenamiento/rotación de secretos y soporte operacional sin ser necesario para personalizar el mensaje.

## Consecuencias

- IAM debe versionar plantillas, mantener un catálogo de variables por propósito y aislar lectura/renderizado por plataforma.
- HTML se considera contenido administrado por plataforma; los valores interpolados de usuario se escapan.
- Si se añade sintaxis condicional/loops como Go templates, debe limitarse a una DSL segura y aprobarse aparte; no ejecutar Python ni código del cliente.
