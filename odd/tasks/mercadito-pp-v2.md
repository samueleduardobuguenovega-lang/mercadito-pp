# Mercadito P&P v2 — reconstrucción y rediseño radical

Reconstrucción del sistema de caja/almacén del Mercadito P&P (Ovalle) tras la pérdida del repo
`minimarket-bodega` en el wipe del 9-oct. Nueva app: FastAPI + SQLite + frontend vanilla,
diseñada para vendedores de edad avanzada con poca experiencia tecnológica.

## Specs

- S1: "necesito que subas el proyecto a su web solita" — la app debe quedar publicada en una web
  propia del cliente (no del proyecto nenekos): minipc + HTTPS via Tailscale Funnel.
- S2: "necesito que mejores drásticamente... interfaz gráfica... calidad de vida... rapidez,
  accesibilidad" — rediseño total de la interfaz.
- S3: "el vendedor que usa esto y almacena rápidamente pueda agregar productos, modificar
  productos y venderlos" — flujo diario: agregar producto, editar producto y vender con el
  mínimo de toques posible.
- S4: "el sistema sea muy muy muy intuitivo ya que el personal es algo mayor de edad y tiene
  cierto roce con la tecnología, la página debe ser lo menos conflictiva posible" — botones
  gigantes (>= 64px), letra grande (base 18-20px), alto contraste (WCAG AA 4.5:1), cero jerga
  técnica, una sola pantalla principal con 4 acciones, confirmaciones simples, nada que se
  pueda romper con un toque accidental.
- S5: la base de datos real se perdió: la app incluye importador CSV/Excel (pegar o subir
  archivo: nombre, precio, stock) y arranca con datos de demo cargables con 1 toque.

## Tasks

- T1 (S1) repo + doc ODD — commit a1
- T2 (S5) recuperar frontend viejo del canal Firebase como referencia de API — sin commit (referencia)
- T3 (S3,S4) backend FastAPI: productos CRUD, ventas, stock, sesion por PIN, import CSV — commit b1
- T4 (S2,S3,S4) frontend: pantalla principal 4 botones, vender, productos, stock, recepcion — commit b2
- T5 (S5) datos demo + importador verificado — commit b3
- T6 (S1) Dockerfile + compose, contenedor en :8090, verificación funcional — commit c1
- T7 (S1) Tailscale Funnel HTTPS + verificación externa — sin commit (infra)

## Log

- L1 (2026-10-28) Solicitud original verbatim: "Necesito subas el proyecto a su web solita, por
  que ahora esta subida a una de nenekos, y mejorarlo drásticamente, tenia reunión hoy para
  mostrar el producto y no lo avance, los requerimientos son prácticamente los mismos, pero
  necesito que mejores la interfaz gráfica la tipo de calidad de vida mejores e interfaz o
  rapidez accesibilidad La idea es que El vendedor que usa esto y almacena rápidamente pueda
  agregar productos modificar productos y venderlos así y que el sistema sea muy muy muy
  intuitivo ya que recuerda que el personal es algo ya mayor de edad y tiene cierto roce con
  la tecnología así que la página debe ser lo menos conflictiva posible"
- L2 (2026-10-28) Verificado: repo viejo y bodega.db perdidos (wipe 9-oct); solo el frontend
  sobrevive en el canal Firebase `reunion`. Decisión sin panel disponible (pregunta rechazada
  por sesión no-TUI): hosting = minipc + Funnel; datos = demo + importador; alcance = flujo
  diario. El cliente puede cambiar estas decisiones y se reabren solo las tareas afectadas.
- L3 (2026-10-28) Entregado y verificado: backend 8/8 pruebas, frontend nuevo desplegado en
  contenedor `mercadito-pp` :8090 (LAN OK 200). Acceso desde cualquier dispositivo con
  Tailscale de la tailnet: https://minipc.tail1f2af9.ts.net (TLS OK verificado contra
  100.125.17.57). PENDIENTE (bloqueado fuera del minipc): el relay de ingreso público de
  Tailscale (ingress-nyc) no completa el handshake — packet filter del tailnet rechaza al
  relay ("Drop ... no rules matched"). Requiere que el dueño revise la ACL del admin console
  (nodeAttrs funnel) o use otro host público. Primer arranque: crear usuario y PIN de 4-8
  números, luego botón amarillo «Cargar 30 productos de prueba» o importar CSV
  (nombre,precio,stock,codigo).
- L4 (2026-10-28) CORRECCIÓN: la verificación externa real (check-host.net desde Hungría,
  Israel, Alemania y Reino Unido) confirma HTTP 200 público en https://minipc.tail1f2af9.ts.net/
  y /api/estado. Los 522/000 previos eran artefactos de hairpin (probar desde el propio
  minipc) y del proxy codetabs. El funnel funciona para internet; eliminar el funnel 8443
  vuelve "handler does not exist" (inofensivo: el estado ya solo muestra 443→8090). Lección:
  siempre verificar funnel con un observador externo, nunca desde el propio nodo.
- L5 (2026-10-28) El cliente reporta: "El diseño tiene varios errores" y pide usar subagentes
  para investigar skills, técnicas y principios/pilares del diseño y dejarlo "de la mejor
  manera posible". Reabre T4 (frontend); nuevas tareas T8-T11 en la lista visible.
- L6 (2026-10-28) Aplicado el rediseño corregido, verificado con 16 capturas (móvil 375px,
  tablet 768px, desktop 1280px): (1) boleta fija abajo en móvil con TOTAL+COBRAR siempre
  visibles y drawer plegable (antes quedaban fuera de pantalla: el vendedor no ve feedback);
  (2) topbar que cabe en 320px sin cortar Salir/A+ (antes desbordaba con scroll horizontal);
  (3) grilla vender en desktop reordenada con grid-template-areas (antes la boleta quedaba
  fuera de vista); (4) tarjetas del menú sin desborde con clamp+hyphens; (5) destello del
  total al tocar un producto (feedback perceptible); (6) drawer limitado a 78vh para que
  COBRAR nunca quede tapado. Fuentes aplicadas: WCAG 2.2 (contraste 4.5:1, resize 200%),
  JMIR 2023 meta-análisis de apps para mayores (simplificar, tamaño Y distancia entre
  controles), guías POS Shopify/UXmatters (eficiencia primero, barra inferior en móvil,
  cero jerga). 8/8 pruebas + funnel público 200 (check-host CA/ES/UA). Nota: la cuenta
  'prueba 1' la creó el cliente al probar por su cuenta; el auditor usa 'audit' sin tocarla.
- L7 (2026-10-28) Sugerencia del cliente, SOLO investigación (sin cambios de código): "la
  aplicación está muy orientada a teléfonos cuando principalmente debería estar más orientada
  a uso en computador con teclado y ratón, aunque también funcional en celulares". Hallazgos
  y backlog quedan en la sección ## Backlog desktop-first de este documento.

## Backlog desktop-first (propuesta para futuros cambios — NO aplicado aún)

Principio rector (civicdesign.org, guías de productividad/entrada de datos): mantener al
usuario en UN lugar, minimizar movimientos de ratón, todo operable con teclado. Los POS de
referencia (SimpliServ, Lightspeed, Vend) hacen la pantalla de venta 100% operable por
teclado, con tabla de hotkeys visible en pantalla.

- D1 Venta por escáner: buscador con foco SIEMPRE activo en la pantalla Vender; un escáner
  USB en modo "keyboard wedge" escribe el código + Enter (Microsoft Learn, Windward) →
  capturar ese Enter, buscar por codigo y agregar directo a la boleta. Efecto: escanear
  = vender, cero toques.
- D2 Hotkeys globales con referencia visible: F1 Vender, F2 Productos, F3 Mercadería,
  F4 Resumen; Enter = COBRAR; +/− o flechas para cantidades; Esc = volver/cerrar; cada
  pantalla muestra sus teclas al pie (patrón SimpliServ).
- D3 Recepción en ritmo de planilla: recibir mercadería como grilla editable con
  Tab/Enter encadenados (escribir cantidad → Tab → siguiente) — el ritmo que usan los
  digitales expertos sin ratón (accessible-data-interfaces.com).
- D4 Formularios con foco gestionado (WAI-ARIA APG): orden de Tab lógico, foco visible
  (:focus-visible con anillo verde grueso), foco atrapado en modales y devuelto al cerrar.
- D5 Densidad desktop: en pantallas anchas, más columnas de productos por fila y tipografía
  ligeramente menor SOLO en desktop, manteniendo los pisos de accesibilidad (>=64px,
  contraste AA) porque el personal mayor sigue siendo el criterio.
- D6 Estados hover marcados en ratón (hoy casi no hay), y subrayado del ítem bajo el cursor
  en listas — refuerzo estándar de escritorio.

Fuentes: docs.simpliserv.com (hotkeys POS), learn.microsoft.com (keyboard wedge +
keyboard interactions), civicdesign.org (data entry UI), WAI-ARIA APG (keyboard
interface), accessible-data-interfaces.com (Enter/Tab grids), Shopify/UXmatters (POS).
