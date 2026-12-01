# Diseño de implementación — Fase 3: plataformas, tenants e identidades

**Estado:** aprobado por el usuario el 2026-11-30  
**Alcance:** completar el modelo multi-plataforma y la administración API mínima segura prevista en F3.

## Objetivo

Crear los recursos base para aislar usuarios por plataforma, permitir que cada usuario pertenezca a varios tenants de su plataforma y registrar identidades externas sin implementar todavía login, JWT ni Google. Exponer administración API únicamente después de autenticar la credencial de servicio de la plataforma propietaria.

## Enfoques considerados

1. **Solo modelos y servicios internos:** simple, pero no completa la administración API aprobada.
2. **Modelos, credenciales de plataforma y CRUD API acotado (recomendado):** permite crear y administrar recursos con aislamiento verificable, sin adelantar sesiones de usuario.
3. **Adelantar sesiones/JWT/OAuth:** añade flujos y dependencias de F4/F6; amplía innecesariamente esta fase.

Se aprueba el enfoque 2. Las credenciales guardan hash irreversible, se muestran una vez y autorizan scopes. La plataforma inicial se crea por comando fuera de banda; las credenciales se autentican en endpoints administrativos.

## Modelo y límites

- `Platform`: status, slug único, settings JSON; credenciales asociadas, rotables y revocables.
- `PlatformUser`: identidad local ligada a plataforma, email normalizado único por plataforma y password hash Django. La contraseña queda independiente entre plataformas.
- `Tenant`: pertenece a una plataforma; slug único dentro de ella y estado activo/suspendido.
- `Membership`: unión usuario-tenant, estado y función opcional; constraint impide duplicar miembro en el mismo tenant. Validación impide cruzar plataforma.
- `ExternalIdentity`: proveedor + subject estable, scoped a plataforma; unicidad por plataforma/proveedor/subject y relación user-platform consistente.
- Todas las relaciones retienen registros suspendidos y no borran en cascada entidades de identidad.

Las rutas API derivan plataforma desde la credencial, nunca de `platform_id` enviado por cliente. Las rutas de tenant consultan el tenant dentro de esa plataforma; recursos ajenos responden 404. La plataforma puede leer/listar y actualizar el estado de sus usuarios existentes, administrar tenants y memberships por service credential. F3 no crea usuarios; el alta corresponde a F4/F6. No se emiten JWT ni se autentican usuarios en esta fase.

## Operaciones

Añadir endpoints administrativos de tenants y usuarios según OpenAPI existente, junto con operaciones explícitas para memberships: listar por tenant, crear una membresía para usuario existente, activar y suspender. Actualizar primero el contrato/OpenAPI para estas rutas. No incluir asignación de roles; corresponde a Fase 5. Cambios de estado y vínculos de identidad escriben auditoría sin secretos, passwords, tokens ni datos OAuth sensibles.

El comando bootstrap crea una plataforma y su primera credencial; acepta secretos por entrada oculta/interactiva, no por argumentos CLI, imprime el secreto una sola vez y persiste solo el hash. La autenticación de API verifica hash de forma constante, que la plataforma esté activa, estado/revocación/expiración de la credencial y scopes.

## Consistencia, errores y documentación

Los servicios validan que tenant y user compartan plataforma dentro de una transacción. Las constraints SQL son la última defensa de unicidad; las relaciones cross-platform se aseguran también en servicio porque Django no soporta FK compuesta portable.

Actualizar OpenAPI, contrato API, diagrama de modelo PlantUML y tareas F3 en el mismo cambio. Mantener errores no enumerables donde aplica y ocultar por 404 recursos fuera de ámbito.

## Fuera de alcance

Login/registro, sesiones y JWT (Fase 4); roles/permisos y asignación de roles (Fase 5); OAuth Google y enlace automático (Fase 6); invitaciones/correo (Fase 7); panel de administración.

## Criterios de aceptación

- Mismo email permitido en dos plataformas e independiente; duplicado normalizado rechazado dentro de una plataforma.
- Una cuenta puede pertenecer a más de un tenant de su plataforma, sin membresías duplicadas.
- No se puede asociar tenant, user o identidad externa de una plataforma con otra.
- Toda administración requiere credencial activa con scope correcto y queda acotada a su plataforma.
- Secretos de credencial no se retornan ni quedan en base de datos/logs en claro.
- Tenant y cuenta pueden suspenderse sin borrado destructivo y la acción queda auditada.

