# Metodología de trabajo — Mercadito P&P

**Versión:** 1.0 · **Fecha:** 28-11-2026
**Problema que resuelve:** el proyecto creció bien de funciones y mal de proceso. Hay 79 pruebas en
verde y un solo commit. Este documento fija cómo se trabaja para que agregar la próxima función no
cueste más que la anterior.

---

## 1. Principio

**Rebanada vertical antes que capa.** Cada cambio entrega una función completa y usable —modelo de
datos, endpoint, pantalla, prueba y documentación— en vez de "primero toda la base, después toda la
API". Una rebanada se puede probar, mostrar y revertir sola.

**Y el spec va antes del código, pero corto.** Un spec de tres párrafos con criterios verificables
funciona; un documento de treinta páginas que nadie lee no es un spec, es un adorno. Lo que un
cambio tiene que responder antes de empezar:

1. ¿Qué requisito (`RF-xx`) implementa o modifica?
2. ¿Cuál es el criterio de aceptación, en una frase que pueda fallar?
3. ¿Qué tabla o endpoint cambia?
4. ¿Qué queda fuera de este cambio?

## 2. Ciclo de un cambio

```
1. Requisito      RF-xx o entrada nueva en docs/requerimientos.md
2. Criterio       una frase que puede ser falsa: "anular devuelve el stock"
3. Prueba         se escribe primero y se ve fallar (RED)
4. Implementación lo mínimo para que pase (GREEN)
5. Refactor       solo con la suite en verde
6. Documentación  requerimientos / manual / modelo-datos / README si cambió el contrato
7. Commit         convencional, por rebanada
```

El paso 3 no es burocracia: una prueba escrita después describe el código, con sus errores
incluidos. Escrita antes, describe lo que el negocio necesita.

### Cuándo NO aplica test-first

- Cambios de CSS o redacción: se verifica mirando la pantalla en el celular.
- Exploraciones descartables (probar si una librería sirve): se hacen en una carpeta scratch y se
  tiran. Si la idea sobrevive, se reimplementa con prueba.

## 3. Ramas y versiones

- **Trunk-based con ramas cortas.** `main` siempre en verde. Rama por rebanada, vida máxima de un
  par de días, merge a `main` cuando la suite pasa.
- **Tags SemVer.** `MAJOR.MINOR.PATCH`: MAJOR si cambia el contrato de la API o el modelo de datos de
  forma incompatible; MINOR si agrega función; PATCH si corrige. La versión vive también en la
  imagen Docker (`mercadito-pp:3.0.0`), que es la que se despliega.
- **Nada se despliega desde una rama.** Se despliega un tag.
- **Cada release:** respaldo de la base, migración (que corre sola al arrancar), verificación de
  `/api/salud` y una venta de prueba.

## 4. Commits

Conventional Commits, en español, sin atribución a IA ni co-autoría:

```
feat(ventas): anular boleta devuelve stock y la excluye de informes
fix(costo): el promedio ponderado ignoraba la cantidad recibida
docs(requerimientos): RF-18 respaldo externo
refactor(api): partir app.py en routers sin cambiar rutas
test(conteos): diferencia valorizada con motivo cerrado
```

Tipos: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`. Alcance = módulo (`ventas`,
`mercaderia`, `informes`, `respaldos`, `ui`, `api`). Un commit, una razón. Si el mensaje necesita
"y", probablemente son dos commits.

## 5. Definición de terminado (DoD)

Un cambio está terminado cuando:

- [ ] El criterio de aceptación existe escrito y se cumple.
- [ ] Hay una prueba que falla si se rompe (o una verificación manual declarada, si es visual).
- [ ] La suite completa pasa local (`10 s`, hoy 79 pruebas).
- [ ] Los documentos afectados se actualizaron en el mismo commit.
- [ ] Si tocó el esquema: respaldo previo + migración idempotente + prueba contra base vieja.
- [ ] Si tocó el contrato de la API: se subió la versión MINOR/MAJOR y se anotó en el README.
- [ ] Probado en el celular, con una mano, en la pantalla real donde se usa.

## 6. Migraciones de datos

Regla dura, porque acá se pierde información de un negocio real:

1. Respaldo antes de tocar el esquema (`POST /api/respaldos` o el botón del panel).
2. `ALTER TABLE` solo si la columna no existe (`PRAGMA table_info`).
3. Nunca borrar ni renombrar columnas con datos en el mismo release que agrega la nueva: primero
   agregar y poblar, después (en otro release) limpiar.
4. Probar la migración abriendo una copia de la base de producción.

## 7. Trabajo con IA (asistente o agente)

El riesgo no es que el modelo escriba mal: es que escriba mucho y nadie sepa qué quedó.

- **`AGENTS.md` en la raíz** es el contexto operativo: comandos, estructura, fronteras
  Always/Ask/Never. Se actualiza cuando cambia el stack, no cuando cambia el clima.
- **Una rebanada por sesión.** Contexto chico, criterio explícito, resultado verificable.
- **`server/tests/` es de solo lectura para el agente** durante el cambio. Puede proponer casos
  nuevos, no editar los que ya pasan para que su implementación luzca.
- **La prueba la escribe o la revisa el humano** cuando la regla es de negocio (costo, stock,
  impuestos). Un test escrito por el mismo que implementó es un acuerdo consigo mismo.
- **Verificación separada:** quien implementó no declara "listo"; se corre la suite y, si el cambio
  toca dinero o stock, se revisa el diff buscando el cálculo viejo.
- **Nada de credenciales ni datos del negocio en el prompt**: la base vive en `datos/`, fuera del
  repositorio.

## 8. Registro de decisiones

Toda decisión técnica que cueste revertir se escribe como ADR en `docs/arquitectura.md`:
contexto, decisión, alternativas, motivo y **condición de escape**. Las decisiones sin condición de
escape no son decisiones, son costumbres.

## 9. Ritmo

- Una rebanada, un commit, un push.
- Release cuando hay algo que el dueño pueda usar, no cuando el código está "ordenado".
- Una vez al mes: revisar `docs/alcance.md` (¿algún A-xx dejó de aplicar?), correr el restore de un
  respaldo en un equipo distinto y mirar la deuda técnica de `docs/arquitectura.md`.
