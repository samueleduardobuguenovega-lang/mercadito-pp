'use strict';
/* Mercadito P&P — frontend. Vanilla JS, no build step. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = v => (v == null ? '' : String(v)).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pesos = n => '$' + Number(n || 0).toLocaleString('es-CL');
const numero = n => Number(n || 0).toLocaleString('es-CL');
const porcentaje = n => Number(n || 0).toFixed(1).replace('.', ',') + '%';

const ESTADO = {
  usuario: null,
  productos: [],
  ticket: [],
  pago: 'efectivo',
  editando: null,
  recibiendo: null,
  carro: [],
  conteo: {},
  importCsv: null,
  archivoImport: null,
  rango: { desde: '', hasta: '', tipo: 'hoy' },
  inventario: { categoria: '', orden: 'valor' },
  filtroStock: 'todos',
  proveedores: [],
  editandoProveedor: null,
};

/* ---------------- API ---------------- */
async function api(ruta, opciones = {}) {
  const res = await fetch('/api' + ruta, {
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    ...opciones,
    body: opciones.body != null ? JSON.stringify(opciones.body) : undefined,
  });
  if (res.status === 401 && ESTADO.usuario) { mostrarLogin(); throw new Error('Sesión terminada'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    // El servidor puede responder {'error': ...} o {'detail': ...} (FastAPI).
    const mensaje = data.error || (typeof data.detail === 'string' ? data.detail : '');
    throw new Error(mensaje || 'Ocurrió un problema');
  }
  return data;
}

/* ---------------- toast ---------------- */
let toastTimer;
function aviso(mensaje) {
  const t = $('#toast');
  t.textContent = mensaje;
  t.classList.remove('oculta');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add('oculta'), 3500);
}

/* ---------------- navegación ---------------- */
const VISTAS = ['inicio', 'vender', 'productos', 'proveedores', 'recepcion', 'resumen'];
let vistaActual = 'inicio';

function ir(vista) {
  vistaActual = vista;
  VISTAS.forEach(v => $('#vista-' + v).classList.toggle('oculta', v !== vista));
  $('#btn-volver').classList.toggle('oculta', vista === 'inicio');
  if (vista === 'vender') { cargarProductos().then(renderVender); $('#buscar-vender').focus(); }
  if (vista === 'productos') { cargarProductos().then(renderProductos); }
  if (vista === 'proveedores') { cargarProveedores(); }
  if (vista === 'recepcion') {
    cargarProductos().then(() => {
      renderRecepcion();
      if (document.querySelector('.tab.activo')?.dataset.tab === 'contar') renderConteo();
    });
    renderCarro();
    pintarSelectProveedor(null, '#rec-prov');
  }
  if (vista === 'resumen') { cargarInformes(); }
  window.scrollTo(0, 0);
}

/* ---------------- sesión ---------------- */
function mostrarLogin() {
  $('#pantalla-app').classList.add('oculta');
  $('#pantalla-login').classList.remove('oculta');
  ESTADO.usuario = null;
}

async function iniciarApp(usuario) {
  ESTADO.usuario = usuario;
  $('#pantalla-login').classList.add('oculta');
  $('#pantalla-app').classList.remove('oculta');
  ir('inicio');
  try {
    const r = await api('/resumen');
    $('#resumen-rapido').textContent = r.ventas_hoy
      ? `Hoy llevas ${r.ventas_hoy} venta${r.ventas_hoy === 1 ? '' : 's'} por ${pesos(r.total_hoy)}`
      : 'Todavía no hay ventas hoy. ¡Buen día!';
    pintarAvisoStock(r.stock_critico_n, r.stock_bajo);
  } catch { /* silencioso */ }
}

function pintarAvisoStock(cantidad, productos) {
  const caja = $('#aviso-stock');
  if (!cantidad) { caja.classList.add('oculta'); return; }
  const nombres = (productos || []).slice(0, 3).map(p => p.nombre).join(', ');
  $('#aviso-stock-texto').textContent = cantidad === 1
    ? `Queda poco de ${nombres}. Toca para reponer.`
    : `${cantidad} productos con stock crítico (${nombres}…). Toca para ver.`;
  caja.classList.remove('oculta');
}

async function prepararLogin() {
  const estado = await api('/estado');
  const primera = estado.primera_vez;
  $('#sello-demo').classList.toggle('oculta', !estado.modo_demo);
  $('#login-subtitulo').textContent = primera
    ? 'Primera vez: elige tu nombre y una clave numérica (4 a 8 números). Guárdala bien.'
    : 'Ingresa para vender';
  $('#btn-entrar').textContent = primera ? 'CREAR Y ENTRAR' : 'ENTRAR';
  return primera;
}

async function entrar() {
  $('#login-error').textContent = '';
  const usuario = $('#login-usuario').value.trim();
  const pin = $('#login-pin').value;
  if (!usuario || !pin) { $('#login-error').textContent = 'Escribe tu nombre y tu clave.'; return; }
  try {
    if (await prepararLogin()) await api('/instalar', { method: 'POST', body: { usuario, pin } });
    else await api('/login', { method: 'POST', body: { usuario, pin } });
    await iniciarApp(usuario);
  } catch (e) {
    $('#login-error').textContent = e.message === 'Usuario o clave incorrecta'
      ? 'El nombre o la clave no coinciden. Inténtalo otra vez.' : e.message;
  }
}

/* ---------------- productos ---------------- */
async function cargarProductos(buscar = '') {
  const q = buscar ? '?buscar=' + encodeURIComponent(buscar) : '';
  ESTADO.productos = await api('/productos' + q);
  return ESTADO.productos;
}

function tarjetaProducto(p) {
  const sin = p.stock <= 0;
  const bajo = !sin && p.stock <= (p.stock_minimo ?? 5);
  // En la pantalla de venta el cajero no ve el costo: eso es información del dueño.
  return `<button class="tarjeta-producto ${sin ? 'sin-stock' : ''}" data-id="${p.id}" ${sin ? 'disabled' : ''}>
    <span class="tp-nombre">${esc(p.nombre)}</span>
    <span><span class="tp-precio">${pesos(p.precio)}</span>
    <span class="tp-stock ${bajo ? 'bajo' : ''}">${sin ? 'SIN STOCK' : (bajo ? '¡Queda poco! ' : '') + 'Hay ' + p.stock}</span></span>
  </button>`;
}

function filaProducto(p, accion) {
  const sin = p.stock <= 0;
  const bajo = !sin && p.stock <= (p.stock_minimo ?? 5);
  const costo = p.precio_compra || 0;
  const margen = costo
    ? `<span class="fp-margen ${p.precio < costo ? 'rojo' : ''}">+${pesos(p.precio - costo)} · costo ${pesos(costo)}</span>`
    : `<span class="fp-margen falta">sin costo cargado</span>`;
  return `<button class="fila-producto" data-id="${p.id}" data-accion="${accion}">
    <span class="fp-info"><span class="fp-nombre">${esc(p.nombre)}</span>${margen}</span>
    <span class="fp-precio">${pesos(p.precio)}</span>
    <span class="fp-stock ${bajo ? 'bajo' : ''}">${sin ? 'SIN' : p.stock}</span>
  </button>`;
}

/* ---------------- vender ---------------- */
function renderVender() {
  $('#grilla-vender').innerHTML = ESTADO.productos.length
    ? ESTADO.productos.map(tarjetaProducto).join('')
    : '<p class="vacio">No se encontró ese producto.</p>';
  renderTicket();
}

function alTocarProducto(id) {
  const p = ESTADO.productos.find(x => x.id === id);
  if (!p || p.stock <= 0) return;
  const linea = ESTADO.ticket.find(l => l.id === id);
  if (linea) {
    if (linea.cantidad + 1 > p.stock) { aviso(`Solo quedan ${p.stock} de ${p.nombre}`); return; }
    linea.cantidad++;
  } else ESTADO.ticket.push({ id: p.id, nombre: p.nombre, precio: p.precio, cantidad: 1, stock: p.stock });
  renderTicket();
}

function renderTicket() {
  const total = ESTADO.ticket.reduce((s, l) => s + l.precio * l.cantidad, 0);
  const n = ESTADO.ticket.reduce((s, l) => s + l.cantidad, 0);
  $('#ticket-lineas').innerHTML = ESTADO.ticket.length
    ? ESTADO.ticket.map(l => `<div class="linea">
        <button class="btn-cant" data-linea="${l.id}" data-delta="-1" aria-label="Quitar uno">−</button>
        <span class="linea-cant">${l.cantidad}</span>
        <button class="btn-cant" data-linea="${l.id}" data-delta="1" aria-label="Agregar uno">+</button>
        <span class="linea-nombre">${esc(l.nombre)}</span>
        <span class="linea-monto">${pesos(l.precio * l.cantidad)}</span>
      </div>`).join('')
    : '<p class="vacio">Toca los productos para sumarlos a la boleta.</p>';
  $('#ticket-total').textContent = pesos(total);
  $('#ticket-cuenta').textContent = n ? `(${n})` : '';
  $('#btn-cobrar').disabled = !ESTADO.ticket.length;
  $('#btn-cobrar').style.opacity = ESTADO.ticket.length ? '1' : '0.5';
  if (total && !window.matchMedia('(min-width: 900px)').matches) {
    const t = $('#ticket-total');
    t.classList.remove('destello');
    void t.offsetWidth; // reinicia la animación
    t.classList.add('destello');
    // La primera vez que se agrega algo se despliega la boleta para que vea qué
    // lleva, pero solo si hay pantalla de sobra: en un teléfono corto la boleta
    // abierta tapa la lista de productos y no se puede seguir vendiendo.
    if (ESTADO.ticket.length === 1 && n === 1 && window.innerHeight >= 720) plegarTicket(false);
  }
}

function plegarTicket(plegar) {
  const ticket = $('#ticket');
  const objetivo = (plegar === undefined) ? !ticket.classList.contains('tienda-oculta') : plegar;
  ticket.classList.toggle('tienda-oculta', objetivo);
  $('#btn-ticket-plegar').setAttribute('aria-expanded', String(!ticket.classList.contains('tienda-oculta')));
}

async function cobrar() {
  if (!ESTADO.ticket.length) return;
  try {
    const r = await api('/ventas', {
      method: 'POST',
      body: { items: ESTADO.ticket.map(l => ({ producto_id: l.id, cantidad: l.cantidad })), pago: ESTADO.pago },
    });
    $('#venta-ok-total').textContent = pesos(r.total);
    $('#overlay-venta-ok').classList.remove('oculta');
    ESTADO.ticket = [];
    plegarTicket(true);
    renderTicket();
    cargarProductos(buscarTexto($('#buscar-vender'))).then(renderVender).catch(() => {});
  } catch (e) { aviso(e.message); }
}

const buscarTexto = input => input ? input.value.trim() : '';

/* ---------------- editor de producto ---------------- */
async function abrirEditor(id = null) {
  ESTADO.editando = id;
  const p = id ? ESTADO.productos.find(x => x.id === id) : null;
  $('#editor-titulo').textContent = p ? 'Editar producto' : 'Nuevo producto';
  $('#ed-nombre').value = p ? p.nombre : '';
  $('#ed-precio').value = p ? p.precio : '';
  $('#ed-costo').value = p && p.precio_compra ? p.precio_compra : '';
  $('#ed-unidad').value = p && p.unidad ? p.unidad : 'und';
  $('#ed-stock').value = p ? p.stock : '';
  $('#ed-categoria').value = p && p.categoria ? p.categoria : '';
  $('#ed-minimo').value = p && p.stock_minimo != null ? p.stock_minimo : '';
  $('#ed-codigo').value = p && p.codigo ? p.codigo : '';
  $('#ed-sku').value = (p && p.sku_proveedor) || '';
  $('#btn-borrar-producto').classList.toggle('oculta', !p);
  $('#btn-ver-movimientos').classList.toggle('oculta', !p);
  $('#confirmar-borrar').classList.add('oculta');
  $('#overlay-editor').classList.remove('oculta');
  $('#ed-nombre').focus();
  await pintarSelectProveedor(p ? p.proveedor_id : null);
}

async function guardarProducto() {
  const nombre = $('#ed-nombre').value.trim();
  const precio = Math.round(Number($('#ed-precio').value));
  const stock = Number($('#ed-stock').value || 0);
  const categoria = $('#ed-categoria').value.trim() || 'General';
  const stock_minimo = $('#ed-minimo').value === '' ? 5 : Number($('#ed-minimo').value);
  const codigo = $('#ed-codigo').value.trim() || null;
  const precio_compra = $('#ed-costo').value === '' ? 0 : Math.round(Number($('#ed-costo').value));
  const unidad = $('#ed-unidad').value || 'und';
  const proveedor_id = Number($('#ed-proveedor').value || 0);
  const sku_proveedor = $('#ed-sku').value.trim() || null;
  if (!nombre) { aviso('Escribe el nombre del producto'); return; }
  if (!(precio >= 0)) { aviso('Escribe el precio en pesos'); return; }
  if (!(stock >= 0)) { aviso('Escribe cuántos hay (stock)'); return; }
  if (!(stock_minimo >= 0)) { aviso('El aviso de stock debe ser un número'); return; }
  if (!(precio_compra >= 0)) { aviso('El costo debe ser un número'); return; }
  const cuerpo = { nombre, precio, stock, codigo, categoria, stock_minimo, precio_compra,
                   unidad, proveedor_id, sku_proveedor };
  try {
    if (ESTADO.editando) await api('/productos/' + ESTADO.editando, { method: 'PUT', body: cuerpo });
    else await api('/productos', { method: 'POST', body: cuerpo });
    $('#overlay-editor').classList.add('oculta');
    aviso(ESTADO.editando ? 'Producto actualizado ✅' : 'Producto agregado ✅');
    cargarProductos().then(renderProductos);
  } catch (e) { aviso(e.message); }
}

async function borrarProducto() {
  try {
    await api('/productos/' + ESTADO.editando, { method: 'DELETE' });
    $('#overlay-editor').classList.add('oculta');
    aviso('Producto borrado');
    cargarProductos().then(renderProductos);
  } catch (e) { aviso(e.message); }
}

/* ---------------- proveedores ---------------- */
async function cargarProveedores() {
  const buscar = buscarTexto($('#buscar-proveedores'));
  try {
    const r = await api('/proveedores?buscar=' + encodeURIComponent(buscar));
    ESTADO.proveedores = r.proveedores;
    renderProveedores();
  } catch (e) { aviso(e.message); }
}

function renderProveedores() {
  const caja = $('#lista-proveedores');
  const lista = ESTADO.proveedores;
  if (!lista.length) {
    caja.innerHTML = `<p class="ayuda">${buscarTexto($('#buscar-proveedores'))
      ? 'Ningún proveedor coincide con esa búsqueda.'
      : 'Todavía no hay proveedores cargados. Agrega el primero: después se elige al dar de alta un producto.'}</p>`;
    $('#proveedores-total').textContent = '';
    return;
  }
  const total = lista.reduce((s, p) => s + (p.valor_costo || 0), 0);
  const productos = lista.reduce((s, p) => s + (p.productos || 0), 0);
  $('#proveedores-total').textContent =
    `${lista.length} proveedor${lista.length === 1 ? '' : 'es'} · ` +
    `${productos} producto${productos === 1 ? '' : 's'} · ${pesos(total)} en mercadería al costo`;
  caja.innerHTML = lista.map(filaProveedor).join('');
}

function filaProveedor(p) {
  const entrega = p.plazo_entrega
    ? `trae en ${p.plazo_entrega} día${p.plazo_entrega === 1 ? '' : 's'}`
    : 'entrega inmediata';
  const pago = p.plazo_pago
    ? `pago a ${p.plazo_pago} día${p.plazo_pago === 1 ? '' : 's'}`
    : 'pago al contado';
  const mercaderia = p.productos
    ? `${p.productos} producto${p.productos === 1 ? '' : 's'} · ${pesos(p.valor_costo)} al costo`
    : 'Sin productos asociados';
  return `<button class="fila-producto" data-proveedor="${p.id}">
    <span class="fp-info">
      <span class="fp-nombre">${esc(p.nombre)}</span>
      <span class="fp-margen">${esc(entrega)} · ${esc(pago)}</span>
      <span class="fp-margen">${esc(mercaderia)}</span>
    </span>
    <span class="fp-stock">${p.productos || ''}</span>
  </button>`;
}

function abrirEditorProveedor(id = null) {
  ESTADO.editandoProveedor = id;
  const p = id ? ESTADO.proveedores.find(x => x.id === id) : null;
  $('#prov-titulo').textContent = p ? 'Editar proveedor' : 'Nuevo proveedor';
  $('#pv-nombre').value = p ? p.nombre : '';
  $('#pv-rut').value = (p && p.rut) || '';
  $('#pv-contacto').value = (p && p.contacto) || '';
  $('#pv-telefono').value = (p && p.telefono) || '';
  $('#pv-direccion').value = (p && p.direccion) || '';
  $('#pv-pago').value = p ? p.plazo_pago : '';
  $('#pv-entrega').value = p ? p.plazo_entrega : '';
  $('#pv-notas').value = (p && p.notas) || '';
  $('#btn-borrar-proveedor').classList.toggle('oculta', !p);
  $('#confirmar-borrar-proveedor').classList.add('oculta');
  $('#overlay-proveedor').classList.remove('oculta');
  $('#pv-nombre').focus();
}

async function guardarProveedor() {
  const nombre = $('#pv-nombre').value.trim();
  if (!nombre) { aviso('Escribe el nombre del proveedor'); return; }
  const plazo_pago = $('#pv-pago').value === '' ? 0 : Number($('#pv-pago').value);
  const plazo_entrega = $('#pv-entrega').value === '' ? 0 : Number($('#pv-entrega').value);
  if (!(plazo_pago >= 0) || !(plazo_entrega >= 0)) { aviso('Los plazos se escriben en días'); return; }
  const cuerpo = {
    nombre, rut: $('#pv-rut').value.trim(), contacto: $('#pv-contacto').value.trim(),
    telefono: $('#pv-telefono').value.trim(), direccion: $('#pv-direccion').value.trim(),
    plazo_pago, plazo_entrega, notas: $('#pv-notas').value.trim(), activo: true,
  };
  try {
    if (ESTADO.editandoProveedor) {
      await api('/proveedores/' + ESTADO.editandoProveedor, { method: 'PUT', body: cuerpo });
    } else {
      await api('/proveedores', { method: 'POST', body: cuerpo });
    }
    $('#overlay-proveedor').classList.add('oculta');
    aviso(ESTADO.editandoProveedor ? 'Proveedor actualizado ✅' : 'Proveedor agregado ✅');
    cargarProveedores();
  } catch (e) { aviso(e.message); }
}

async function borrarProveedor() {
  try {
    const r = await api('/proveedores/' + ESTADO.editandoProveedor, { method: 'DELETE' });
    $('#overlay-proveedor').classList.add('oculta');
    aviso(r.desactivado
      ? (r.productos === 1
        ? 'Se dio de baja: tiene 1 producto asociado'
        : `Se dio de baja: tiene ${r.productos} productos asociados`)
      : 'Proveedor borrado');
    cargarProveedores();
  } catch (e) { aviso(e.message); }
}

/* El producto guarda a quién se le compra, así que el editor necesita la lista.
   Se usa la copia en memoria y solo se vuelve a pedir si está vacía. */
async function pintarSelectProveedor(seleccionado, destino = '#ed-proveedor') {
  const sel = $(destino);
  if (!sel) return;
  if (!ESTADO.proveedores.length) {
    try { ESTADO.proveedores = (await api('/proveedores')).proveedores; } catch { /* sin proveedores */ }
  }
  let lista = ESTADO.proveedores;
  if (seleccionado && !lista.some(p => p.id === seleccionado)) {
    // El producto está asociado a uno dado de baja: se muestra para no perderlo.
    try {
      const todos = (await api('/proveedores?incluir_bajas=1')).proveedores;
      lista = todos;
      ESTADO.proveedores = todos.filter(p => p.activo);
    } catch { /* se deja como está */ }
  }
  sel.innerHTML = '<option value="0">Sin proveedor</option>' + lista.map(p =>
    `<option value="${p.id}">${esc(p.nombre)}${p.activo ? '' : ' (dado de baja)'}</option>`).join('');
  sel.value = String(seleccionado || 0);
}


// Quien escribe "cafe" en el mesón espera encontrar "Café": se comparan sin tildes.
const sinTildes = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

function coincideBusqueda(p, texto) {
  if (!texto) return true;
  const t = sinTildes(texto);
  return sinTildes(p.nombre).includes(t) || sinTildes(p.codigo).includes(t);
}

function productosFiltrados() {
  const texto = buscarTexto($('#buscar-productos'));
  const filtro = ESTADO.filtroStock;
  const minimo = p => (p.stock_minimo ?? 5);
  let lista = ESTADO.productos.filter(p => coincideBusqueda(p, texto));
  if (filtro === 'bajo') lista = lista.filter(p => p.stock > 0 && p.stock <= minimo(p));
  if (filtro === 'sin') lista = lista.filter(p => p.stock <= 0);
  // Lo que hay que reponer primero, arriba.
  if (filtro !== 'todos') lista = [...lista].sort((a, b) => a.stock - b.stock || a.nombre.localeCompare(b.nombre, 'es'));
  return lista;
}

function actualizarContadoresStock() {
  const bajo = ESTADO.productos.filter(p => p.stock > 0 && p.stock <= (p.stock_minimo ?? 5)).length;
  const sin = ESTADO.productos.filter(p => p.stock <= 0).length;
  $('#filtro-bajo-n').textContent = bajo;
  $('#filtro-sin-n').textContent = sin;
}

function renderProductos() {
  actualizarContadoresStock();
  const lista = productosFiltrados();
  ESTADO.productos.length ? $('#btn-demo').classList.add('oculta') : $('#btn-demo').classList.remove('oculta');
  if (!lista.length) {
    const texto = buscarTexto($('#buscar-productos'));
    let mensaje = 'No se encontró ese producto.';
    if (!ESTADO.productos.length) mensaje = 'No hay productos. Toca «Agregar producto», importa tu planilla de Excel o carga los de prueba.';
    else if (texto) mensaje = `No se encontró «${texto}»${ESTADO.filtroStock === 'todos' ? '' : ' con ese filtro'}.`;
    else if (ESTADO.filtroStock === 'bajo') mensaje = 'Ningún producto está bajo su mínimo de stock 👍';
    else if (ESTADO.filtroStock === 'sin') mensaje = 'No falta nada: ningún producto quedó en cero 👍';
    $('#lista-productos').innerHTML = `<p class="vacio">${mensaje}</p>`;
    return;
  }
  $('#lista-productos').innerHTML = lista.map(p => filaProducto(p, 'editar')).join('');
}

/* ---------------- conteo físico ---------------- */
const MOTIVOS_TEXTO = {
  compra: 'Compra', devolucion: 'Devolución', anulacion: 'Anulación', alta: 'Alta', importacion: 'Importación',
  venta: 'Venta', merma: 'Merma', robo: 'Robo o pérdida', ajuste: 'Ajuste',
  conteo: 'Conteo',
};

function renderConteo() {
  $('#lista-conteo').innerHTML = ESTADO.productos.length
    ? ESTADO.productos.map(p => `
      <label class="fila-conteo">
        <span class="fc-info">
          <span class="fp-nombre">${esc(p.nombre)}</span>
          <span class="fp-margen">sistema: ${numero(p.stock)} ${esc(p.unidad || '')}</span>
        </span>
        <input class="fc-input" type="number" inputmode="numeric" min="0" step="any"
               data-contar="${p.id}" value="${ESTADO.conteo[p.id] ?? ''}" placeholder="—">
        <span class="fc-delta" data-delta="${p.id}"></span>
      </label>`).join('')
    : '<p class="vacio">No se encontró ese producto.</p>';
  pintarDeltas();
}

function pintarDeltas() {
  const ids = Object.keys(ESTADO.conteo);
  document.querySelectorAll('[data-delta]').forEach(celda => {
    const id = celda.dataset.delta;
    const p = ESTADO.productos.find(x => x.id === Number(id));
    if (!p || !ids.includes(id)) { celda.textContent = ''; return; }
    const d = Number(ESTADO.conteo[id]) - p.stock;
    celda.textContent = d === 0 ? 'igual' : (d > 0 ? `sobran ${numero(d)}` : `faltan ${numero(-d)}`);
    celda.classList.toggle('falta', d < 0);
    celda.classList.toggle('sobra', d > 0);
  });
  const contados = ids.length;
  const diferencias = ids.filter(id => {
    const p = ESTADO.productos.find(x => x.id === Number(id));
    return p && Number(ESTADO.conteo[id]) !== p.stock;
  }).length;
  const caja = $('#conteo-resumen');
  caja.classList.toggle('oculta', contados === 0);
  if (contados) {
    $('#conteo-total').textContent = `${contados} producto${contados === 1 ? '' : 's'} contado${contados === 1 ? '' : 's'} · ${diferencias} con diferencia`;
  }
}

function anotarConteo(id, valor) {
  if (valor === '') delete ESTADO.conteo[id];
  else ESTADO.conteo[id] = Number(valor);
  pintarDeltas();
}

async function guardarConteo() {
  const items = Object.entries(ESTADO.conteo).map(([id, contado]) => ({
    producto_id: Number(id), contado: Number(contado),
  }));
  if (!items.length) return;
  try {
    const r = await api('/conteos', { method: 'POST', body: { items } });
    const conDif = r.productos.filter(x => x.diferencia !== 0);
    let texto = `Conteo guardado: ${items.length} producto${items.length === 1 ? '' : 's'}`;
    texto += conDif.length
      ? `, ${conDif.length} con diferencia (${pesos(r.valor_diferencia)})`
      : ', todo cuadraba';
    aviso(texto);
    ESTADO.conteo = {};
    $('#buscar-conteo').value = '';
    await cargarProductos();
    renderConteo();
  } catch (e) { aviso(e.message); }
}

/* ---------------- reposición ---------------- */
async function cargarReponer() {
  const caja = $('#lista-reponer');
  caja.innerHTML = '<p class="vacio">Calculando...</p>';
  try {
    const d = await api('/reponer');
    $('#rep-total').textContent = d.productos.length
      ? `${d.productos.length} para pedir · ${d.urgentes} urgente${d.urgentes === 1 ? '' : 's'} · ${pesos(d.costo_total)} al costo`
      : 'Nada para reponer por ahora';
    caja.innerHTML = d.productos.length ? d.productos.map(f => {
      const dias = f.dias == null ? '' : ` · alcanza ${f.dias} día${f.dias === 1 ? '' : 's'}`;
      const diaria = f.venta_diaria >= 1 ? Math.round(f.venta_diaria) : f.venta_diaria.toFixed(2);
      const donde = f.proveedor ? ` a ${esc(f.proveedor)}` : ' (sin proveedor)';
      return `<div class="fila-reponer${f.urgente ? ' urgente' : ''}">
        <span class="rep-info">
          <span class="fp-nombre">${esc(f.nombre)}</span>
          <span class="fp-margen">quedan ${numero(f.stock)} · vende ${diaria} al día${dias}</span>
          <span class="fp-margen">pedir ${numero(f.pedir)}${donde} · ${pesos(f.costo_reposicion)}</span>
        </span>
        <span class="rep-tag${f.urgente ? ' ahora' : ''}">${f.urgente ? 'pedir ya' : 'pronto'}</span>
      </div>`;
    }).join('') : '<p class="vacio">Nada para reponer: con lo que hay alcanza para el plazo de entrega.</p>';
  } catch (e) {
    caja.innerHTML = `<p class="vacio">${esc(e.message)}</p>`;
  }
}

/* ---------------- kardex ---------------- */
async function abrirKardex(id) {
  const p = ESTADO.productos.find(x => x.id === id);
  if (!p) return;
  $('#kar-nombre').textContent = p.nombre;
  $('#kar-lista').innerHTML = '<p class="vacio">Cargando...</p>';
  $('#overlay-kardex').classList.remove('oculta');
  try {
    const movs = await api(`/movimientos?producto_id=${id}&limit=60`);
    $('#kar-lista').innerHTML = movs.length ? movs.map(m => {
      const cantidad = m.cantidad > 0 ? `+${numero(m.cantidad)}` : numero(m.cantidad);
      const fecha = (m.creado_en || '').slice(0, 16).replace('T', ' ');
      const extra = [m.documento, m.usuario].filter(Boolean).join(' · ');
      return `<div class="kar-fila">
        <span class="kar-fecha">${esc(fecha)}</span>
        <span class="kar-motivo">${esc(MOTIVOS_TEXTO[m.motivo] || m.motivo)}</span>
        <span class="kar-cant ${m.cantidad > 0 ? 'entra' : 'sale'}">${cantidad}</span>
        <span class="kar-extra">${esc(extra)}</span>
      </div>`;
    }).join('') : '<p class="vacio">Todavía no hay movimientos.</p>';
  } catch (e) {
    $('#kar-lista').innerHTML = `<p class="vacio">${esc(e.message)}</p>`;
  }
}

/* ---------------- recepción ---------------- */
function renderRecepcion() {
  $('#lista-recepcion').innerHTML = ESTADO.productos.length
    ? ESTADO.productos.map(p => filaProducto(p, 'recibir')).join('')
    : '<p class="vacio">No se encontró ese producto.</p>';
}

function abrirRecepcion(id) {
  const p = ESTADO.productos.find(x => x.id === id);
  if (!p) return;
  ESTADO.recibiendo = p;
  $('#rec-nombre').textContent = p.nombre;
  $('#rec-stock').textContent = p.stock;
  $('#rec-cantidad').value = 1;
  $('#rec-costo').value = p.precio_compra ? p.precio_compra : '';
  $('#overlay-recepcion').classList.remove('oculta');
  $('#rec-cantidad').select();
}

function agregarLinea() {
  const p = ESTADO.recibiendo;
  const cantidad = Number($('#rec-cantidad').value);
  const costo = $('#rec-costo').value === '' ? 0 : Math.round(Number($('#rec-costo').value));
  if (!p) return;
  if (!(cantidad > 0)) { aviso('Escribe cuántos llegaron'); return; }
  if (!(costo >= 0)) { aviso('El costo debe ser un número'); return; }
  const existente = ESTADO.carro.find(l => l.producto_id === p.id);
  if (existente) {
    const total = existente.cantidad + cantidad;
    existente.costo = Math.round((existente.cantidad * existente.costo + cantidad * costo) / total);
    existente.cantidad = total;
  } else {
    ESTADO.carro.push({ producto_id: p.id, nombre: p.nombre, unidad: p.unidad,
                        cantidad, costo });
  }
  $('#overlay-recepcion').classList.add('oculta');
  ESTADO.recibiendo = null;
  renderCarro();
  aviso(`${cantidad} de ${p.nombre} agregado`);
}

function quitarLinea(productoId) {
  ESTADO.carro = ESTADO.carro.filter(l => l.producto_id !== productoId);
  renderCarro();
}

function renderCarro() {
  const caja = $('#rec-carro');
  if (!ESTADO.carro.length) { caja.classList.add('oculta'); return; }
  caja.classList.remove('oculta');
  const unidades = ESTADO.carro.reduce((s, l) => s + l.cantidad, 0);
  const costo = ESTADO.carro.reduce((s, l) => s + l.cantidad * l.costo, 0);
  $('#rec-lineas').innerHTML = ESTADO.carro.map(l => `
    <div class="rec-linea">
      <span class="rl-nombre">${esc(l.nombre)}</span>
      <span class="rl-cuenta">${l.cantidad} × ${pesos(l.costo)}</span>
      <span class="rl-sub">${pesos(l.cantidad * l.costo)}</span>
      <button class="btn-quitar" data-quitar="${l.producto_id}" aria-label="Quitar">✕</button>
    </div>`).join('');
  $('#rec-total').textContent = `${unidades} unidad${unidades === 1 ? '' : 'es'} · ${pesos(costo)} al costo`;
}

async function guardarRecepcion() {
  if (!ESTADO.carro.length) return;
  const proveedor_id = Number($('#rec-prov').value || 0);
  const documento = $('#rec-doc').value.trim();
  const cuerpo = {
    items: ESTADO.carro.map(l => ({ producto_id: l.producto_id, cantidad: l.cantidad,
                                    costo_unitario: l.costo })),
  };
  if (proveedor_id) cuerpo.proveedor_id = proveedor_id;
  if (documento) cuerpo.documento = documento;
  try {
    const r = await api('/recepciones', { method: 'POST', body: cuerpo });
    const cambiados = r.productos.filter(x => x.costo_nuevo !== x.costo_anterior);
    let texto = `Entraron ${r.recepcion.unidades} unidades · ${pesos(r.recepcion.total_costo)} al costo`;
    if (cambiados.length === 1) {
      texto += `. Costo de ${cambiados[0].producto}: ${pesos(cambiados[0].costo_nuevo)}`;
    }
    aviso(texto);
    ESTADO.carro = [];
    $('#rec-doc').value = '';
    renderCarro();
    cargarProductos(buscarTexto($('#buscar-recepcion'))).then(renderRecepcion);
  } catch (e) { aviso(e.message); }
}

/* ---------------- informes ---------------- */
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

function rangoDe(tipo) {
  const hoy = new Date();
  if (tipo === 'hoy') return { desde: iso(hoy), hasta: iso(hoy), tipo };
  if (tipo === 'ayer') {
    const a = new Date(hoy); a.setDate(a.getDate() - 1);
    return { desde: iso(a), hasta: iso(a), tipo };
  }
  if (tipo === '7d') {
    const d = new Date(hoy); d.setDate(d.getDate() - 6);
    return { desde: iso(d), hasta: iso(hoy), tipo };
  }
  if (tipo === 'mes') return { desde: iso(new Date(hoy.getFullYear(), hoy.getMonth(), 1)), hasta: iso(hoy), tipo };
  if (tipo === 'anio') return { desde: `${hoy.getFullYear()}-01-01`, hasta: iso(hoy), tipo };
  if (tipo === 'todo') return { desde: '2000-01-01', hasta: iso(hoy), tipo };
  return { desde: '', hasta: '', tipo: '' };
}

function textoRango(r) {
  const corto = f => f.slice(8, 10) + '-' + f.slice(5, 7) + '-' + f.slice(0, 4);
  return r.desde && r.hasta && r.desde !== r.hasta
    ? `Del ${corto(r.desde)} al ${corto(r.hasta)}`
    : `Día ${corto(r.hasta || r.desde)}`;
}

function marcarChip(tipo) {
  $$('#vista-resumen .chip').forEach(b => b.classList.toggle('activo', b.dataset.rango === tipo));
}

function pintarDonaPagos(porPago, total) {
  const caja = $('#dona-pagos');
  const colores = { efectivo: '#2e7d32', debito: '#1565c0', transferencia: '#6a1b9a' };
  const orden = ['efectivo', 'debito', 'transferencia'];
  const datos = orden.map(k => ({ k, total: (porPago.find(p => p.pago === k) || {}).total || 0 }))
                    .filter(d => d.total > 0);
  const suma = datos.reduce((s, d) => s + d.total, 0);
  if (!suma) {
    caja.style.background = '#eee';
    caja.dataset.vacio = '1';
    caja.innerHTML = '<span class="dona-centro"><b>$0</b><small>sin ventas</small></span>';
    return;
  }
  let acc = 0;
  const tramos = datos.map(d => {
    const desde = acc / suma * 360;
    acc += d.total;
    const hasta = acc / suma * 360;
    return `${colores[d.k]} ${desde}deg ${hasta}deg`;
  });
  delete caja.dataset.vacio;
  caja.style.background = `conic-gradient(${tramos.join(',')})`;
  caja.innerHTML = `<span class="dona-centro"><b>${pesos(suma)}</b><small>total</small></span>`;
}

function pintarBarrasDias(porDia) {
  const caja = $('#res-dias');
  const dias = [...porDia].reverse().slice(-14);
  if (!dias.length) { caja.innerHTML = '<p class="vacio">Sin ventas para graficar</p>'; return; }
  const tope = Math.max(...dias.map(d => d.total), 1);
  caja.innerHTML = dias.map(d => {
    const alto = Math.round(d.total / tope * 100);
    const dia = Number(d.dia.slice(8, 10));
    return `<div class="barra" title="${pesos(d.total)}">
      <span class="barra-monto">${d.total >= 1000 ? Math.round(d.total / 1000) + 'k' : d.total}</span>
      <div class="barra-cuerpo"><div class="barra-alto" style="height:${Math.max(alto, 3)}%"></div></div>
      <span class="barra-dia">${dia}</span>
    </div>`;
  }).join('');
}

async function cargarInformes() {
  const { desde, hasta } = ESTADO.rango;
  const qs = new URLSearchParams({ desde: desde || '', hasta: hasta || '' }).toString();
  try {
    const [res, rank, inv] = await Promise.all([
      api('/resumen?' + qs),
      api('/ranking/ventas?' + qs + '&limite=10'),
      api('/inventario?' + new URLSearchParams(ESTADO.inventario).toString()),
    ]);
    $('#rango-texto').textContent = textoRango(ESTADO.rango);
    $('#res-total').textContent = pesos(res.total);
    $('#res-n').textContent = res.n_ventas;
    $('#res-prom').textContent = pesos(res.ticket_promedio);

    $('#tabla-ranking-body').innerHTML = rank.filas.length
      ? rank.filas.map(f => `<tr>
          <td class="puesto">${f.puesto}</td>
          <td>${esc(f.nombre)}</td>
          <td>${numero(f.cant)}</td>
          <td>${pesos(f.monto)}</td>
          <td>${porcentaje(f.porcentaje)}</td>
        </tr>`).join('')
      : '<tr><td colspan="5" class="vacio">Sin ventas en este rango</td></tr>';

    $('#res-dias-lista').innerHTML = res.por_dia.length
      ? res.por_dia.map(d => `<li><span>${textoRango({ desde: d.dia, hasta: d.dia })} · ${d.n} boleta(s)</span><span class="monto">${pesos(d.total)}</span></li>`).join('')
      : '<li>Todavía no hay ventas en este rango</li>';

    // utilidad y valor de la bodega
    $('#res-margen').textContent = pesos(res.margen);
    $('#res-costo').textContent = pesos(res.costo_vendido);
    $('#res-inventario').textContent = pesos(res.valor_inventario);
    const nota = [];
    if (res.margen_pct != null) nota.push(`${res.margen_pct}% de lo vendido`);
    if (res.lineas_sin_costo) nota.push(`${res.lineas_sin_costo} línea(s) viejas sin costo`);
    if (res.valor_inventario_venta) nota.push(`vendida valdría ${pesos(res.valor_inventario_venta)}`);
    $('#res-margen-nota').textContent = nota.join(' · ');

    // sin costos cargados, la "ganancia" es en realidad el total vendido
    const faltan = res.productos_sin_costo || 0;
    const aviso = $('#aviso-costos');
    aviso.classList.toggle('oculta', faltan === 0);
    if (faltan) {
      $('#aviso-costos-texto').textContent =
        `${faltan} de ${res.productos_total} productos no tienen costo de compra. ` +
        'La ganancia y el valor de la bodega van a salir más altos de lo real.';
    }

    pintarDonaPagos(res.por_pago, res.total);
    pintarBarrasDias(res.por_dia);

    const pagos = { efectivo: '💵 Efectivo', debito: '💳 Débito', transferencia: '🏦 Transferencia' };
    $('#res-pagos').innerHTML = res.por_pago.length
      ? res.por_pago.map(p => `<li><span><i class="punto ${p.pago}"></i>${pagos[p.pago] || esc(p.pago)} · ${p.n} boleta(s)</span><span class="monto">${pesos(p.total)}</span></li>`).join('')
      : '<li>Sin datos de pago</li>';

    $('#res-bajo').innerHTML = res.stock_bajo.length
      ? res.stock_bajo.map(b => `<li><span>${esc(b.nombre)}</span><span class="rojo">Quedan ${b.stock} (aviso: ${b.stock_minimo})</span></li>`).join('')
      : '<li>Todo con buen stock 👍</li>';
    pintarAvisoStock(res.stock_critico_n, res.stock_bajo);

    renderInventario(inv);
    cargarCaja();
    cargarRespaldos();
  } catch (e) { aviso(e.message); }
}

function renderInventario(inv) {
  const sel = $('#inv-categoria');
  const actual = ESTADO.inventario.categoria;
  sel.innerHTML = '<option value="">Todas las categorías</option>' +
    inv.categorias.map(c => `<option value="${esc(c)}" ${c === actual ? 'selected' : ''}>${esc(c)}</option>`).join('');
  $('#lista-categorias').innerHTML = inv.categorias.map(c => `<option value="${esc(c)}">`).join('');

  $('#tabla-inventario-body').innerHTML = inv.filas.length
    ? inv.filas.map(p => `<tr data-id="${p.id}">
        <td class="inv-nombre">${esc(p.nombre)}</td>
        <td><input class="celda" data-campo="categoria" value="${esc(p.categoria)}" list="lista-categorias" aria-label="Categoría de ${esc(p.nombre)}"></td>
        <td><input class="celda num" data-campo="precio" type="number" min="0" step="1" value="${p.precio}" aria-label="Precio de ${esc(p.nombre)}"></td>
        <td><input class="celda num" data-campo="precio_compra" type="number" min="0" step="1" value="${p.precio_compra ?? 0}" aria-label="Costo de ${esc(p.nombre)}"></td>
        <td><input class="celda num" data-campo="stock" type="number" min="0" step="any" value="${p.stock}" aria-label="Stock de ${esc(p.nombre)}"></td>
        <td><input class="celda num" data-campo="stock_minimo" type="number" min="0" step="any" value="${p.stock_minimo ?? 5}" aria-label="Aviso de stock de ${esc(p.nombre)}"></td>
        <td class="inv-valor">${pesos(p.valor)}</td>
        <td class="inv-margen ${p.margen_unidad == null ? 'falta' : (p.margen_unidad < 0 ? 'rojo' : '')}">${p.margen_unidad == null ? '—' : pesos(p.margen)}</td>
      </tr>`).join('')
    : '<tr><td colspan="8" class="vacio">No hay productos en esta categoría</td></tr>';
  const faltan = inv.sin_costo ? ` · ${inv.sin_costo} sin costo cargado` : '';
  $('#inv-total').textContent = `${inv.filas.length} productos · ${numero(inv.unidades)} unidades · `
    + `${pesos(inv.total_costo ?? inv.total_valor)} de mercadería al costo · `
    + `${pesos(inv.total_margen ?? 0)} de margen si se vende todo${faltan}`;
}

async function guardarCelda(input) {
  const fila = input.closest('tr');
  const id = Number(fila.dataset.id);
  const campo = input.dataset.campo;
  let valor = input.value;
  if (campo !== 'categoria') {
    valor = Number(valor);
    if (!(valor >= 0)) { aviso('Escribe un número válido'); input.focus(); return; }
  }
  try {
    const p = await api('/productos/' + id, { method: 'PATCH', body: { [campo]: valor } });
    const costo = p.precio_compra || 0;
    fila.querySelector('.inv-valor').textContent = pesos(Math.round(costo * p.stock));
    const celdaMargen = fila.querySelector('.inv-margen');
    if (costo) {
      celdaMargen.textContent = pesos(Math.round((p.precio - costo) * p.stock));
      celdaMargen.classList.toggle('rojo', p.precio < costo);
      celdaMargen.classList.remove('falta');
    } else {
      celdaMargen.textContent = '—';       // sin costo no hay margen que mostrar
      celdaMargen.classList.remove('rojo');
      celdaMargen.classList.add('falta');
    }
    input.classList.add('guardado');
    setTimeout(() => input.classList.remove('guardado'), 1200);
    if (campo === 'categoria') cargarInformes();
    if (campo === 'stock' || campo === 'stock_minimo') {
      const r = await api('/resumen');
      pintarAvisoStock(r.stock_critico_n, r.stock_bajo);
    }
    // La línea de totales (mercadería al costo, margen, cuántos sin costo) tiene
    // que quedar al día después de cambiar precio, costo o stock.
    if (['precio', 'precio_compra', 'stock', 'stock_minimo'].includes(campo)) {
      const inv = await api('/inventario?' + new URLSearchParams(ESTADO.inventario).toString());
      renderInventario(inv);
    }
  } catch (e) { aviso(e.message); }
}

/* ---------------- respaldos ---------------- */
async function cargarRespaldos() {
  try {
    const r = await api('/respaldos');
    const lista = r.respaldos || [];
    $('#lista-respaldos').innerHTML = lista.length
      ? lista.map(b => `<li><span>${esc(b.cuando)} · ${Math.max(1, Math.round(b.bytes / 1024))} KB</span>
          <a class="enlace" href="/api/respaldos/descargar?archivo=${encodeURIComponent(b.archivo)}">Descargar</a></li>`).join('')
      : '<li>Todavía no hay respaldos</li>';
    $('#sel-restaurar').innerHTML = lista.map(b => `<option value="${esc(b.archivo)}">${esc(b.cuando)} — ${esc(b.archivo)}</option>`).join('');
  } catch (e) { /* la sección es opcional */ }
}

async function hacerRespaldo() {
  try {
    const r = await api('/respaldos', { method: 'POST' });
    aviso(`Respaldo listo: ${r.respaldo.archivo}`);
    cargarRespaldos();
  } catch (e) { aviso(e.message); }
}

async function restaurarRespaldo() {
  const archivo = $('#sel-restaurar').value;
  if (!archivo) return;
  if (!confirm('Se van a reemplazar los datos actuales por esa copia. ¿Continuar?')) return;
  if (!confirm('Última confirmación: ¿restaurar ' + archivo + '?')) return;
  try {
    const r = await api('/respaldos/restaurar', { method: 'POST', body: { archivo } });
    aviso(`Datos restaurados ✅ (copia previa: ${r.respaldo_previo})`);
    cargarRespaldos();
    cargarInformes();
  } catch (e) { aviso(e.message); }
}

/* ---------------- importar planilla ---------------- */
async function subirArchivo(archivo, aplicar) {
  const datos = new FormData();
  datos.append('archivo', archivo);
  const res = await fetch('/api/importar/archivo' + (aplicar ? '?aplicar=true' : ''), {
    method: 'POST', body: datos, credentials: 'same-origin',
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(json.error || 'No se pudo leer el archivo');
  return json;
}

function pintarResultadoImport(r) {
  $('#imp-resultado').classList.remove('oculta');
  if (r.preview) {
    $('#imp-resultado').innerHTML = `<p class="ok">${r.filas_validas} productos listos para cargar.</p>
      ${r.errores.length ? `<p class="error">${r.errores.join('<br>')}</p>` : ''}
      <button id="btn-imp-confirmar" class="btn btn-primario btn-grande">GUARDAR ${r.filas_validas} PRODUCTOS</button>`;
    $('#btn-imp-confirmar').addEventListener('click', confirmarImport);
  } else {
    $('#imp-resultado').innerHTML = `<p class="ok">Listo: ${r.creados} nuevos y ${r.actualizados} actualizados ✅</p>`;
  }
}

async function revisarImport() {
  const archivo = ESTADO.archivoImport;
  const texto = $('#imp-texto').value.trim();
  if (!archivo && !texto) { aviso('Sube un archivo o pega las líneas primero'); return; }
  try {
    const r = archivo
      ? await subirArchivo(archivo, false)
      : await api('/importar', { method: 'POST', body: texto, headers: { 'Content-Type': 'text/csv' } });
    ESTADO.importCsv = archivo ? null : texto;
    pintarResultadoImport(r);
  } catch (e) { aviso(e.message); }
}

async function confirmarImport() {
  try {
    const r = ESTADO.archivoImport
      ? await subirArchivo(ESTADO.archivoImport, true)
      : await api('/importar?aplicar=true', { method: 'POST', body: ESTADO.importCsv, headers: { 'Content-Type': 'text/csv' } });
    pintarResultadoImport(r);
    aviso('Productos cargados ✅');
    $('#imp-texto').value = '';
    $('#imp-archivo').value = '';
    ESTADO.archivoImport = null;
    cargarRespaldos();
  } catch (e) { aviso(e.message); }
}

/* ---------------- letra grande/chica ---------------- */
function cambiarEscala(delta) {
  const actual = parseFloat(localStorage.getItem('escala') || '1');
  const nueva = Math.min(1.4, Math.max(0.8, actual + delta));
  localStorage.setItem('escala', String(nueva));
  document.documentElement.style.setProperty('--escala', nueva);
}

/* ---------------- eventos ---------------- */
document.addEventListener('click', e => {
  const objetivo = e.target.closest('[data-ir], [data-accion], [data-id], [data-linea], [data-pago], [data-rango], button, input');
  if (!objetivo) return;

  if (objetivo.dataset.ir) { ir(objetivo.dataset.ir); return; }

  if (objetivo.dataset.rango) {
    ESTADO.rango = rangoDe(objetivo.dataset.rango);
    $('#f-desde').value = ESTADO.rango.desde;
    $('#f-hasta').value = ESTADO.rango.hasta;
    marcarChip(objetivo.dataset.rango);
    cargarInformes();
    return;
  }

  // ticket +/-
  if (objetivo.dataset.linea) {
    const id = Number(objetivo.dataset.linea);
    const delta = Number(objetivo.dataset.delta);
    const linea = ESTADO.ticket.find(l => l.id === id);
    const prod = ESTADO.productos.find(p => p.id === id);
    if (!linea) return;
    if (delta > 0 && prod && linea.cantidad + 1 > prod.stock) { aviso(`Solo quedan ${prod.stock}`); return; }
    linea.cantidad += delta;
    if (linea.cantidad <= 0) ESTADO.ticket = ESTADO.ticket.filter(l => l.id !== id);
    renderTicket();
    return;
  }

  // forma de pago
  if (objetivo.dataset.pago) {
    ESTADO.pago = objetivo.dataset.pago;
    $$('.btn.pago').forEach(b => b.classList.toggle('activo', b.dataset.pago === ESTADO.pago));
    return;
  }

  // grilla de vender
  if (vistaActual === 'vender' && objetivo.classList.contains('tarjeta-producto')) { alTocarProducto(Number(objetivo.dataset.id)); return; }

  // listas de productos / recepción
  if (objetivo.dataset.quitar) { quitarLinea(Number(objetivo.dataset.quitar)); return; }
  if (objetivo.dataset.proveedor) { abrirEditorProveedor(Number(objetivo.dataset.proveedor)); return; }
  if (objetivo.dataset.accion === 'editar') { abrirEditor(Number(objetivo.dataset.id)); return; }
  if (objetivo.dataset.accion === 'recibir') { abrirRecepcion(Number(objetivo.dataset.id)); return; }
});

$('#btn-entrar').addEventListener('click', entrar);
$('#login-pin').addEventListener('keydown', e => { if (e.key === 'Enter') entrar(); });
$('#login-usuario').addEventListener('keydown', e => { if (e.key === 'Enter') $('#login-pin').focus(); });

$('#btn-volver').addEventListener('click', () => ir('inicio'));
$('#btn-salir').addEventListener('click', async () => { try { await api('/logout', { method: 'POST' }); } catch {} mostrarLogin(); });
$('#btn-letra-mas').addEventListener('click', () => cambiarEscala(0.1));
$('#btn-letra-menos').addEventListener('click', () => cambiarEscala(-0.1));

$('#buscar-vender').addEventListener('input', e => cargarProductos(e.target.value.trim()).then(renderVender).catch(() => {}));
// El buscador de mercadería filtra lo ya cargado: sin ida y vuelta al servidor.
$('#buscar-productos').addEventListener('input', () => renderProductos());
let temporizadorProveedores;
$('#buscar-proveedores').addEventListener('input', () => {
  // Se consulta al servidor (nombre, RUT o contacto), con una pausa para no
  // disparar una petición por cada tecla.
  clearTimeout(temporizadorProveedores);
  temporizadorProveedores = setTimeout(cargarProveedores, 250);
});
$('#btn-agregar-proveedor').addEventListener('click', () => abrirEditorProveedor(null));
$('#btn-guardar-proveedor').addEventListener('click', guardarProveedor);
$('#btn-cerrar-proveedor').addEventListener('click', () => $('#overlay-proveedor').classList.add('oculta'));
$('#btn-borrar-proveedor').addEventListener('click', () => $('#confirmar-borrar-proveedor').classList.remove('oculta'));
$('#btn-borrar-prov-si').addEventListener('click', borrarProveedor);
$('#btn-borrar-prov-no').addEventListener('click', () => $('#confirmar-borrar-proveedor').classList.add('oculta'));
$('#filtros-productos').addEventListener('click', e => {
  const boton = e.target.closest('[data-filtro]');
  if (!boton) return;
  ESTADO.filtroStock = boton.dataset.filtro;
  document.querySelectorAll('#filtros-productos .filtro').forEach(b => {
    const activo = b === boton;
    b.classList.toggle('activo', activo);
    b.setAttribute('aria-pressed', String(activo));
  });
  renderProductos();
});
$('#buscar-recepcion').addEventListener('input', e => cargarProductos(e.target.value.trim()).then(renderRecepcion).catch(() => {}));

$('#btn-cobrar').addEventListener('click', cobrar);
$('#btn-vaciar').addEventListener('click', () => { ESTADO.ticket = []; plegarTicket(true); renderTicket(); });
$('#btn-ticket-plegar').addEventListener('click', () => plegarTicket());
$('#btn-venta-continuar').addEventListener('click', () => { $('#overlay-venta-ok').classList.add('oculta'); $('#buscar-vender').focus(); });

$('#btn-agregar-producto').addEventListener('click', () => abrirEditor(null));
$('#btn-guardar-producto').addEventListener('click', guardarProducto);
$('#btn-cerrar-editor').addEventListener('click', () => $('#overlay-editor').classList.add('oculta'));
$('#btn-borrar-producto').addEventListener('click', () => $('#confirmar-borrar').classList.remove('oculta'));
$('#btn-borrar-si').addEventListener('click', borrarProducto);
$('#btn-borrar-no').addEventListener('click', () => $('#confirmar-borrar').classList.add('oculta'));

$('#rec-mas').addEventListener('click', () => { $('#rec-cantidad').value = Number($('#rec-cantidad').value || 0) + 1; });
$('#rec-menos').addEventListener('click', () => { const v = Number($('#rec-cantidad').value || 1); if (v > 1) $('#rec-cantidad').value = v - 1; });
$('#btn-agregar-linea').addEventListener('click', agregarLinea);
$('#btn-guardar-recepcion').addEventListener('click', guardarRecepcion);
$('#btn-vaciar-recepcion').addEventListener('click', () => { ESTADO.carro = []; renderCarro(); });
$('#rec-cantidad').addEventListener('keydown', e => { if (e.key === 'Enter') $('#rec-costo').focus(); });
$('#rec-costo').addEventListener('keydown', e => { if (e.key === 'Enter') agregarLinea(); });
$('#btn-cerrar-recepcion').addEventListener('click', () => $('#overlay-recepcion').classList.add('oculta'));

/* conteo: pestañas, entrada de cantidades y kardex */
document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.toggle('activo', x === t));
  $('#panel-recibir').classList.toggle('oculta', t.dataset.tab !== 'recibir');
  $('#panel-contar').classList.toggle('oculta', t.dataset.tab !== 'contar');
  $('#panel-reponer').classList.toggle('oculta', t.dataset.tab !== 'reponer');
  if (t.dataset.tab === 'contar') {
    cargarProductos().then(renderConteo);
    $('#buscar-conteo').focus();
  }
  if (t.dataset.tab === 'reponer') cargarReponer();
}));
$('#buscar-conteo').addEventListener('input', e => {
  cargarProductos(e.target.value.trim()).then(renderConteo).catch(() => {});
});
$('#lista-conteo').addEventListener('input', e => {
  const campo = e.target.closest('[data-contar]');
  if (campo) anotarConteo(Number(campo.dataset.contar), campo.value);
});
$('#btn-guardar-conteo').addEventListener('click', guardarConteo);
$('#btn-vaciar-conteo').addEventListener('click', () => {
  ESTADO.conteo = {};
  renderConteo();
});
$('#btn-ver-movimientos').addEventListener('click', () => {
  if (ESTADO.editando) abrirKardex(ESTADO.editando);
});
$('#btn-cerrar-kardex').addEventListener('click', () => $('#overlay-kardex').classList.add('oculta'));
$('#btn-ir-productos').addEventListener('click', () => ir('productos'));

/* informes */
$('#btn-aplicar-rango').addEventListener('click', () => {
  const desde = $('#f-desde').value;
  const hasta = $('#f-hasta').value;
  if (!desde || !hasta) { aviso('Elige las dos fechas'); return; }
  ESTADO.rango = { desde, hasta, tipo: '' };
  marcarChip('');
  cargarInformes();
});
$('#inv-categoria').addEventListener('change', e => { ESTADO.inventario.categoria = e.target.value; cargarInformes(); });
$('#inv-orden').addEventListener('change', e => { ESTADO.inventario.orden = e.target.value; cargarInformes(); });
$('#tabla-inventario-body').addEventListener('change', e => {
  if (e.target.classList.contains('celda')) guardarCelda(e.target);
});
$('#btn-exportar').addEventListener('click', () => { window.location.href = '/api/exportar/inventario.xlsx'; });
$('#btn-importar-2').addEventListener('click', () => { $('#imp-resultado').classList.add('oculta'); $('#overlay-importar').classList.remove('oculta'); });
$('#btn-respaldo').addEventListener('click', hacerRespaldo);
$('#btn-restaurar').addEventListener('click', restaurarRespaldo);

/* importar */
$('#btn-importar').addEventListener('click', () => { $('#imp-resultado').classList.add('oculta'); $('#overlay-importar').classList.remove('oculta'); });
$('#btn-demo').addEventListener('click', async () => {
  try {
    const r = await api('/demo/cargar', { method: 'POST' });
    aviso(`${r.productos} productos de prueba cargados ✅`);
    $('#btn-demo').classList.add('oculta');
    cargarProductos().then(renderProductos);
  } catch (e) { aviso(e.message); }
});
$('#btn-cerrar-importar').addEventListener('click', () => $('#overlay-importar').classList.add('oculta'));
$('#btn-imp-revisar').addEventListener('click', revisarImport);
$('#imp-archivo').addEventListener('change', async e => {
  const archivo = e.target.files[0];
  if (!archivo) return;
  if (/\.(xlsx|xlsm|xls)$/i.test(archivo.name)) {
    ESTADO.archivoImport = archivo;
    $('#imp-texto').value = '';
    try { pintarResultadoImport(await subirArchivo(archivo, false)); }
    catch (err) { aviso(err.message); }
  } else {
    ESTADO.archivoImport = null;
    $('#imp-texto').value = await archivo.text();
  }
});

/* ---------------- arranque ---------------- */
document.documentElement.style.setProperty('--escala', localStorage.getItem('escala') || '1');
ESTADO.rango = rangoDe('hoy');
(async function arranque() {
  // Deja registrado cómo ve el navegador la app: si alguien dice que se ve
  // gigante, el log del servidor dice si fue zoom, letra del sistema o pantalla.
  fetch('/api/diagnostico', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      w: innerWidth, h: innerHeight, dpr: devicePixelRatio,
      root: getComputedStyle(document.documentElement).fontSize,
      escala: localStorage.getItem('escala') || '1',
      zoom: window.visualViewport ? Number((innerWidth / visualViewport.scale).toFixed(1)) : null,
      ua: navigator.userAgent.slice(0, 110),
    }),
  }).catch(() => {});
  try {
    await prepararLogin();
    const yo = await api('/yo').catch(() => null);
    if (yo) await iniciarApp(yo.usuario);
    else mostrarLogin();
  } catch {
    mostrarLogin();
  }
})();

/* ---------------- ventas de hoy y cierre de caja ---------------- */

const ETIQUETA_PAGO = { efectivo: '💵 Efectivo', debito: '💳 Débito', transferencia: '🏦 Transferencia' };

/* La base guarda en UTC: la hora que ve el almacén es la de acá. */
function horaLocal(texto) {
  if (!texto) return '';
  const d = new Date(String(texto).replace(' ', 'T') + 'Z');
  return isNaN(d) ? '' : d.toLocaleTimeString('es-CL', { hour: '2-digit', minute: '2-digit', hour12: false });
}

function esDeHoy(texto) {
  const d = new Date(String(texto).replace(' ', 'T') + 'Z');
  const hoy = new Date();
  return d.toDateString() === hoy.toDateString();
}

async function cargarCaja() {
  try {
    const [ventas, cierre] = await Promise.all([api('/ventas?dias=1'), api('/cierre')]);
    renderVentasHoy(ventas.filter(v => esDeHoy(v.creado_en)));
    renderCierre(cierre);
  } catch (e) { aviso(e.message); }
}

function renderVentasHoy(ventas) {
  if (!ventas.length) {
    $('#lista-ventas-hoy').innerHTML = '<li>Todavía no hay ventas hoy.</li>';
    return;
  }
  $('#lista-ventas-hoy').innerHTML = ventas.map(v => `
    <li class="venta-hoy ${v.anulada ? 'anulada' : ''}">
      <span class="venta-hora">${horaLocal(v.creado_en)}</span>
      <span class="venta-detalle">${v.n_items} producto(s) · ${ETIQUETA_PAGO[v.pago] || esc(v.pago)}</span>
      <span class="monto">${pesos(v.total)}</span>
      <button class="btn-anular" data-anular="${v.id}" ${v.anulada ? 'disabled' : ''}>
        ${v.anulada ? 'Anulada' : 'Anular'}
      </button>
    </li>`).join('');
}

function renderCierre(datos) {
  ESTADO.cierre = datos;
  $('#cierre-efectivo').textContent = pesos(datos.efectivo);
  $('#cierre-debito').textContent = pesos(datos.debito);
  $('#cierre-transf').textContent = pesos(datos.transferencia);
  $('#cierre-total').textContent = pesos(datos.total);
  const cierre = datos.cierre;
  $('#cierre-guardado').textContent = cierre
    ? `Caja cerrada el ${datos.fecha}: contaste ${pesos(cierre.contado)}.`
    : '';
  if ($('#cierre-contado').value === '' && cierre) $('#cierre-contado').value = cierre.contado;
  mostrarDiferencia();
}

function mostrarDiferencia() {
  const caja = ESTADO.cierre;
  const cajaTexto = $('#cierre-diferencia');
  const valor = Number($('#cierre-contado').value);
  if (!caja || $('#cierre-contado').value === '' || isNaN(valor)) {
    cajaTexto.classList.add('oculta');
    return;
  }
  const diferencia = valor - caja.efectivo;
  cajaTexto.classList.remove('oculta', 'sobra', 'falta');
  if (diferencia === 0) {
    cajaTexto.classList.add('cuadra');
    cajaTexto.textContent = 'Cuadra exacto con el efectivo vendido ✅';
  } else if (diferencia > 0) {
    cajaTexto.classList.add('sobra');
    cajaTexto.textContent = `Sobran ${pesos(diferencia)} en la caja.`;
  } else {
    cajaTexto.classList.add('falta');
    cajaTexto.textContent = `Faltan ${pesos(-diferencia)} en la caja.`;
  }
}

function pedirAnular(id) {
  const boton = document.querySelector(`[data-anular="${id}"]`);
  const fila = boton ? boton.closest('li') : null;
  ESTADO.ventaAnular = id;
  $('#anular-texto').textContent = fila
    ? `Boleta de las ${fila.querySelector('.venta-hora').textContent} por ${fila.querySelector('.monto').textContent}`
    : `Boleta #${id}`;
  $('#overlay-anular').classList.remove('oculta');
}

async function anularVenta() {
  const id = ESTADO.ventaAnular;
  if (!id) return;
  try {
    const r = await api(`/ventas/${id}/anular`, { method: 'POST' });
    $('#overlay-anular').classList.add('oculta');
    ESTADO.ventaAnular = null;
    aviso(`Boleta anulada: vuelven ${pesos(r.total)} y el stock a la bodega`);
    cargarInformes();
    cargarProductos().then(renderProductos).catch(() => {});
  } catch (e) { aviso(e.message); }
}

async function guardarCierre() {
  const valor = Number($('#cierre-contado').value);
  if ($('#cierre-contado').value === '' || isNaN(valor)) {
    aviso('Escribe cuánta plata contaste en la caja');
    return;
  }
  try {
    const r = await api('/cierre', { method: 'POST', body: { contado: valor } });
    aviso(r.diferencia === 0 ? 'Caja cerrada: cuadra exacto ✅' : `Caja cerrada, diferencia ${pesos(r.diferencia)}`);
    cargarCaja();
  } catch (e) { aviso(e.message); }
}

$('#lista-ventas-hoy').addEventListener('click', e => {
  const boton = e.target.closest('[data-anular]');
  if (boton && !boton.disabled) pedirAnular(boton.dataset.anular);
});
$('#btn-confirmar-anular').addEventListener('click', anularVenta);
$('#btn-cancelar-anular').addEventListener('click', () => {
  $('#overlay-anular').classList.add('oculta');
  ESTADO.ventaAnular = null;
});
$('#cierre-contado').addEventListener('input', mostrarDiferencia);
$('#btn-cerrar-caja').addEventListener('click', guardarCierre);

/* ---------------- lector de código de barras ---------------- */

/* Los lectores escriben el código y mandan Enter: se busca el producto, se suma
   uno y el campo queda listo para el siguiente (no se pierde el foco). */
function agregarPorCodigo() {
  const campo = $('#codigo-barras');
  const codigo = campo.value.trim();
  if (!codigo) return;
  campo.value = '';
  const producto = ESTADO.productos.find(p => String(p.codigo || '') === codigo);
  if (!producto) {
    aviso(`Ningún producto tiene el código ${codigo}`);
    campo.focus();
    return;
  }
  if (producto.stock <= 0) {
    aviso(`${producto.nombre} está sin stock`);
    campo.focus();
    return;
  }
  alTocarProducto(producto.id);
  aviso(`${producto.nombre} agregado`);
  campo.focus();
}

$('#codigo-barras').addEventListener('keydown', e => {
  if (e.key === 'Enter') { e.preventDefault(); agregarPorCodigo(); }
});
$('#btn-codigo').addEventListener('click', agregarPorCodigo);
