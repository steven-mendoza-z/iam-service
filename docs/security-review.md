# Revisión de seguridad del MVP

**Fecha:** 2026-12-01  
**Alcance:** aislamiento multi plataforma, autenticación, API, secretos, correo y operación de copias.  
**Resultado:** controles de aplicación revisados; producción aún depende de DNS/TLS, credenciales y operación de la VM.

## Amenazas y controles revisados

| Amenaza | Control disponible | Riesgo residual / acción operativa |
|---|---|---|
| Acceso a datos de otra plataforma o tenant | Los endpoints derivan plataforma de la credencial autenticada; las rutas de tenant comprueban pertenencia y responden 404 ante recursos ajenos. Roles y membresías validan su ámbito. | PostgreSQL no usa RLS: el aislamiento depende de la capa de aplicación. Una vulnerabilidad con acceso SQL directo puede leer otras plataformas; restringir credenciales y acceso de operadores a la base. |
| Robo o reproducción de credenciales | Passwords y tokens de acción se almacenan como hashes; access JWT es de vida corta; refresh y tickets son rotatorios/de un solo uso. Service credentials se muestran una vez y se revocan por API. | Proteger claves privadas y secretos montados en el host; practicar rotación y recuperación fuera de banda. |
| Falsificación o confusión de login Google | Validación de state, nonce, issuer, audience, firma y expiración; identidad por `platform/provider/sub`; autoenlace limitado a emails verificados; PKCE separado en el intercambio IAM↔Google y el handoff a la aplicación. | Falta completar el login real en staging con el callback y credenciales registrados en Google (F6.8). |
| Abuso de login, reset, invitación u OAuth | Throttles persistidos en PostgreSQL y compartidos entre réplicas; respuestas de reset/verificación no revelan existencia de cuenta. | Confirmar límites bajo carga y revisar alertas ante abuso en producción. |
| XSS o phishing en plantillas de correo | Variables acotadas, escape contextual, enlaces/callbacks construidos por IAM, redirects allowlisted y remitente central. | Validar entrega y reputación del dominio mediante el SMTP elegido (F7.7). |
| Exposición por logs | Logs JSON incluyen método, path sin query string, estado, duración y request ID; no registran body, headers, tokens ni contraseñas. | Mantener el acceso y la retención de logs del host bajo control; validar excepciones ante incidentes reales. |
| Compromiso de secretos de runtime | Compose secrets desde archivos protegidos; DB no publica puerto en el Compose de producción; IAM solo publica HTTP en loopback para el proxy. | Docker/Compose y el grupo `docker` equivalen a privilegio root. Limitar operadores y permisos de archivos; no desplegar con valores de ejemplo. |
| Pérdida o robo de respaldos | Runner configurado para R2 con prefijo por ambiente, retención local limitada y restore documentado. | R2, lifecycle, identidad de mínimo privilegio, alerta y restore no se han configurado ni ensayado en VM (F8.7–F8.10). El backup contiene datos personales y hashes. |

## CORS y clientes

El contrato MVP requiere un backend/BFF que custodie la service credential y el refresh token. El navegador no llama directamente a IAM; por tanto, IAM no emite cabeceras CORS y los navegadores aplican same-origin. No se habilita `Access-Control-Allow-Origin: *`. Si una futura integración cambia este límite, debe configurarse una allowlist exacta por entorno antes de permitir llamadas browser-to-IAM.

## Configuración de transporte

El Gateway recibe el tráfico HTTPS público y accede a IAM por la red privada `APP_BACKEND_NETWORK`; Compose no publica puertos del host. `ALLOWED_HOSTS` es obligatorio y debe incluir el hostname público del issuer y el nombre interno `iam` usado por el Gateway. HSTS usa un año por defecto en la configuración de producción; no se activa `includeSubDomains` ni `preload`. El Gateway debe entregar TLS válido antes de exponer el dominio.

## Pendientes operativos de aceptación

1. Probar autenticación Google y entrega SMTP con credenciales reales de staging.
2. Publicar y fijar una versión inmutable de backup-sys; instalarla en la VM.
3. Configurar bucket/credenciales R2 de mínimo privilegio y lifecycle de 30 días.
4. Conectar fallo de systemd a un canal de alertas y confirmar que `pre-deploy` detiene la release ante error.
5. Ejecutar restore no productivo, comprobar funcionalidad y medir RPO/RTO.
6. Integrar y validar el primer consumidor API/BFF; comprobar scopes, redirects, login, refresh y aislamiento.

Este documento es una revisión de controles del código/configuración versionados, no una auditoría externa ni una certificación de despliegue.
