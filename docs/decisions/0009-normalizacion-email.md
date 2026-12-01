# ADR-0009: Normalización de email para unicidad por plataforma

## Estado

Aceptado el 2026-11-30 para la identidad inicial.

## Contexto

El email identifica una cuenta dentro de cada plataforma, pero puede repetirse entre plataformas. La restricción requiere comparar una forma normalizada sin reemplazar el valor original que ve el usuario.

## Decisión

Almacenar `email` como fue presentado (trim aplicado) y `normalized_email` en minúsculas Unicode mediante casefold; convertir el dominio a ASCII IDNA y minúsculas. Aplicar la normalización en un único helper compartido por persistencia y autenticación. PostgreSQL impone `UNIQUE(platform_id, normalized_email)`.

## Consecuencias

- Direcciones con distinta capitalización local se consideran la misma identidad dentro de una plataforma.
- El mismo email puede existir en plataformas diferentes.
- Cambiar la política tras introducir datos requerirá una migración que detecte colisiones antes de agregar la nueva unicidad.
- La validación formal del formato queda en la capa de API; normalizar no significa aceptar direcciones inválidas.

## Alternativas consideradas

- Email globalmente único: contradice el aislamiento de cuentas entre plataformas.
- Usar el email original en la restricción: permite duplicados por diferencias de espacios o capitalización.
