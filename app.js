/* Karaoke Familiar
   - Las canciones NO viven en la página: se cargan desde una carpeta del
     computador y quedan guardadas en el navegador (IndexedDB), así funciona
     sin internet.
   - Cada canción son dos pistas (instrumental + voz) que suenan a la vez;
     la voz tiene su propio volumen. La letra sale de un archivo .lrc. */
'use strict';

const $ = (s) => document.querySelector(s);
const ES_AUDIO = /\.(mp3|m4a|aac|ogg|opus|wav|flac|webm)$/i;
const DEMO = 'Demo/Karaoke Familiar - Prueba de sonido';

const guardado = (k, def) => { try { const v = localStorage.getItem(k); return v === null ? def : JSON.parse(v); } catch { return def; } };
const guardar = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* sin espacio: no pasa nada */ } };

/* ---------------- Almacén (IndexedDB) ---------------- */
const BD = new Promise((ok, mal) => {
  const r = indexedDB.open('karaoke-familiar', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('archivos');
  r.onsuccess = () => ok(r.result);
  r.onerror = () => mal(r.error);
});
const pet = (r) => new Promise((ok, mal) => { r.onsuccess = () => ok(r.result); r.onerror = () => mal(r.error); });
async function bdPoner(clave, blob) { const db = await BD; return pet(db.transaction('archivos', 'readwrite').objectStore('archivos').put(blob, clave)); }
async function bdLeer(clave) { const db = await BD; return pet(db.transaction('archivos').objectStore('archivos').get(clave)); }
async function bdClaves() { const db = await BD; return pet(db.transaction('archivos').objectStore('archivos').getAllKeys()); }
async function bdVaciar() { const db = await BD; return pet(db.transaction('archivos', 'readwrite').objectStore('archivos').clear()); }

/* ---------------- Catálogo ---------------- */
// Estructuras de carpeta que se entienden:
//   Género/Artista - Título/instrumental.mp3 + voz.mp3 + letra.lrc   (lo que genera preparar.py)
//   Género/Artista - Título.mp3 + Artista - Título.lrc               (una sola pista, sin control de voz)
function clasificar(ruta) {
  const p = ruta.split('/').filter(Boolean);
  const archivo = p.pop() || '';
  const m = archivo.match(/^(.*)\.([^.]+)$/);
  if (!m) return null;
  const base = m[1], b = base.toLowerCase();
  const esLetra = m[2].toLowerCase() === 'lrc', esAudio = ES_AUDIO.test(archivo);
  if (!esLetra && !esAudio) return null;
  let rol = null;
  if (esLetra && /^(letra|lyrics)$/.test(b)) rol = 'letra';
  else if (esAudio && /^(instrumental|no_vocals|pista)$/.test(b)) rol = 'instrumental';
  else if (esAudio && /^(voz|voces|vocals)$/.test(b)) rol = 'voz';
  let nombre;
  if (rol) nombre = p.pop();
  else { rol = esLetra ? 'letra' : 'completa'; nombre = base; }
  if (!nombre) return null;
  const genero = (p.pop() || 'Varios').replace(/\//g, '-');
  return { clave: `${genero}/${nombre}/${rol}` };
}

let catalogo = new Map(); // id -> { id, genero, artista, titulo, partes:Set }

// Modo local: si la página se abre con KARAOKE.bat, las canciones se leen directo de la
// carpeta "canciones" (catalogo.json lo escribe preparar.py). No hay que cargar nada a mano.
let locales = null;
async function leerLocales() {
  if (locales) return locales;
  locales = [];
  if (!location.protocol.startsWith('http')) return locales;
  try {
    const r = await fetch('canciones/catalogo.json', { cache: 'no-store' });
    if (r.ok) locales = await r.json();
  } catch { /* publicada en internet no hay carpeta de canciones: se usa lo guardado en el navegador */ }
  return locales;
}
const rutaLocal = (c, archivo) => 'canciones/' + [c.genero, c.nombre, archivo].map(encodeURIComponent).join('/');

function armarCatalogo(claves) {
  catalogo = new Map();
  for (const l of locales || []) {
    claves = claves.concat(['instrumental', 'voz'].concat(l.letra ? ['letra'] : []).map((rol) => `${l.genero}/${l.nombre}/${rol}`));
  }
  for (const clave of claves) {
    const p = String(clave).split('/');
    if (p.length < 3) continue;
    const rol = p.pop(), genero = p.shift(), nombre = p.join('/');
    const id = `${genero}/${nombre}`;
    if (!catalogo.has(id)) {
      const corte = nombre.indexOf(' - ');
      catalogo.set(id, {
        id, genero,
        artista: corte > 0 ? nombre.slice(0, corte).trim() : '',
        titulo: corte > 0 ? nombre.slice(corte + 3).trim() : nombre,
        partes: new Set(),
      });
    }
    catalogo.get(id).partes.add(rol);
  }
  // Una canción sin audio (solo .lrc) no sirve.
  for (const [id, c] of catalogo) if (!c.partes.has('instrumental') && !c.partes.has('completa')) catalogo.delete(id);
  for (const l of locales || []) { const c = catalogo.get(`${l.genero}/${l.nombre}`); if (c) { c.local = true; c.nombre = l.nombre; c.dudosa = l.letra === true ? '' : l.letra; c.partes = new Set(['instrumental', 'voz'].concat(l.letra ? ['letra'] : [])); } }
  const [g, n] = DEMO.split('/');
  catalogo.set(DEMO, { id: DEMO, genero: g, artista: n.split(' - ')[0], titulo: n.split(' - ')[1], partes: new Set(['instrumental', 'voz', 'letra']), demo: true });
}

async function refrescar() {
  await leerLocales();
  armarCatalogo(await bdClaves());
  pintarGeneros();
  pintarLista();
  pintarCola();
  if (navigator.storage && navigator.storage.estimate) {
    const e = await navigator.storage.estimate();
    $('#espacio').textContent = locales.length
      ? `${catalogo.size - 1} canciones · leídas de la carpeta «canciones» de este computador`
      : `${catalogo.size - 1} canciones guardadas · ${(e.usage / 1048576).toFixed(0)} MB usados`;
  }
}

async function cargarArchivos(archivos) {
  const utiles = [];
  for (const f of archivos) {
    const c = clasificar(f.webkitRelativePath || f.name);
    if (c) utiles.push([c.clave, f]);
  }
  if (!utiles.length) { avisar('En esa carpeta no hay canciones (audio o .lrc).'); return; }
  if (navigator.storage && navigator.storage.persist) navigator.storage.persist();
  $('#btnCargar').disabled = true;
  try {
    for (let i = 0; i < utiles.length; i++) {
      avisar(`Guardando ${i + 1} de ${utiles.length}…`);
      await bdPoner(utiles[i][0], utiles[i][1]);
    }
    avisar('');
  } catch (e) {
    avisar('No se pudo guardar todo (¿disco lleno?): ' + (e && e.message || e));
  }
  $('#btnCargar').disabled = false;
  await refrescar();
}

/* ---------------- Repertorio (pantalla principal) ---------------- */
let generoActivo = 'Todos';
let aviso = '';
function avisar(t) { aviso = t; pintarEstado(); }

function pintarGeneros() {
  const cont = $('#generos');
  const generos = [...new Set([...catalogo.values()].map((c) => c.genero))].sort((a, b) => (a === 'Demo') - (b === 'Demo') || a.localeCompare(b, 'es'));
  if (!generos.includes(generoActivo)) generoActivo = 'Todos';
  cont.replaceChildren(...['Todos', ...generos].map((g) => {
    const b = document.createElement('button');
    b.textContent = g;
    b.setAttribute('aria-pressed', String(g === generoActivo));
    b.onclick = () => { generoActivo = g; pintarGeneros(); pintarLista(); };
    return b;
  }));
}

const sinTildes = (s) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
let visibles = 0;
function pintarLista() {
  const q = sinTildes($('#buscar').value.trim());
  const canciones = [...catalogo.values()]
    .filter((c) => (generoActivo === 'Todos' || c.genero === generoActivo) && (!q || sinTildes(c.titulo + ' ' + c.artista).includes(q)))
    .sort((a, b) => (!!a.demo - !!b.demo) || a.titulo.localeCompare(b.titulo, 'es'));
  visibles = canciones.length;
  $('#lista').replaceChildren(...canciones.map((c) => {
    const li = document.createElement('li');
    const datos = document.createElement('div'); datos.className = 'datos';
    const t = document.createElement('div'); t.className = 'titulo'; t.textContent = c.titulo;
    const a = document.createElement('div'); a.className = 'artista'; a.textContent = c.artista || '—';
    const etiqueta = (txt) => { const e = document.createElement('span'); e.className = 'etiqueta'; e.textContent = txt; a.append(e); };
    etiqueta(c.genero);
    if (c.dudosa) etiqueta({ parcial: 'letra verificada a medias', automatica: 'letra automática, puede tener errores' }[c.dudosa] || 'letra sin verificar');
    if (!c.partes.has('letra')) etiqueta('sin letra');
    if (!c.partes.has('voz')) etiqueta('sin voz separada');
    datos.append(t, a);
    const ya = document.createElement('button'); ya.className = 'principal'; ya.textContent = 'Cantar';
    ya.onclick = () => abrir(c.id, $('#cantante').value.trim());
    const mas = document.createElement('button'); mas.textContent = '+ Cola';
    mas.onclick = () => { cola.push({ id: c.id, quien: $('#cantante').value.trim() }); $('#cantante').value = ''; pintarCola(); };
    li.append(datos, ya, mas);
    return li;
  }));
  pintarEstado();
}

function pintarEstado() {
  const e = $('#estado');
  if (aviso) { e.textContent = aviso; return; }
  if (catalogo.size <= 1) {
    e.innerHTML = 'Aún no hay canciones guardadas en este navegador.<ol>'
      + '<li>Prepara las canciones en el computador con <code>PREPARAR.bat</code> (ver el LÉEME del proyecto).</li>'
      + '<li>Pulsa <b>Cargar canciones</b> y elige la carpeta <code>canciones</code>.</li>'
      + '<li>Quedan guardadas aquí y ya no hace falta internet.</li></ol>'
      + 'Mientras tanto puedes probar el sonido y el videobeam con la canción de prueba.';
    return;
  }
  e.textContent = visibles ? '' : 'Ninguna canción coincide con la búsqueda.';
}

/* ---------------- Cola ---------------- */
let cola = guardado('kf-cola', []);
function pintarCola() {
  cola = cola.filter((x) => catalogo.has(x.id));
  guardar('kf-cola', cola);
  $('#colaVacia').hidden = cola.length > 0;
  $('#btnEmpezarCola').hidden = cola.length === 0;
  $('#colaLista').replaceChildren(...cola.map((x, i) => {
    const c = catalogo.get(x.id);
    const li = document.createElement('li');
    li.append(c.titulo);
    if (x.quien) { const s = document.createElement('span'); s.className = 'quien'; s.textContent = ' — ' + x.quien; li.append(s); }
    const quitar = document.createElement('button'); quitar.textContent = '✕'; quitar.title = 'Quitar de la cola';
    quitar.onclick = () => { cola.splice(i, 1); pintarCola(); };
    li.append(quitar);
    return li;
  }));
}
function siguienteDeCola() {
  const x = cola.shift();
  pintarCola();
  if (x) abrir(x.id, x.quien); else salir();
}

/* ---------------- Motor de audio ---------------- */
const motor = { ctx: null, gMusica: null, gVoz: null, bufI: null, bufV: null, srcI: null, srcV: null, pos: 0, t0: 0, sonando: false, dur: 0 };
let vozActiva = guardado('kf-voz', true);

function contexto() {
  if (!motor.ctx) {
    motor.ctx = new (window.AudioContext || window.webkitAudioContext)();
    motor.gMusica = motor.ctx.createGain(); motor.gMusica.connect(motor.ctx.destination);
    motor.gVoz = motor.ctx.createGain(); motor.gVoz.connect(motor.ctx.destination);
  }
  return motor.ctx;
}
// Cada canción estrena motor de audio: el anterior se cierra y suelta su memoria.
// Sin esto, tras decenas de canciones seguidas el navegador ya no logra abrir la siguiente.
function renovarContexto() {
  const viejo = motor.ctx;
  motor.ctx = null;
  if (viejo) viejo.close().catch(() => {});
  contexto().resume();
}
function aplicarVolumen() {
  if (!motor.ctx) return;
  motor.gMusica.gain.value = $('#volMusica').value / 100;
  motor.gVoz.gain.value = vozActiva ? $('#volVoz').value / 100 : 0;
}
function soltarFuentes() {
  for (const k of ['srcI', 'srcV']) {
    const s = motor[k];
    if (s) { s.onended = null; try { s.stop(); } catch { /* ya estaba parada */ } s.disconnect(); }
    motor[k] = null;
  }
}
const ahora = () => (motor.sonando ? Math.min(motor.ctx.currentTime - motor.t0, motor.dur) : motor.pos);

function sonar(desde) {
  const ctx = contexto();
  soltarFuentes();
  desde = Math.max(0, Math.min(desde, motor.dur - 0.05));
  const cuando = ctx.currentTime + 0.06; // las dos pistas arrancan en el mismo instante exacto
  const crear = (buf, destino) => { const s = ctx.createBufferSource(); s.buffer = buf; s.connect(destino); s.start(cuando, desde); return s; };
  motor.srcI = crear(motor.bufI, motor.gMusica);
  if (motor.bufV) motor.srcV = crear(motor.bufV, motor.gVoz);
  motor.t0 = cuando - desde;
  motor.sonando = true;
  const esta = motor.srcI;
  esta.onended = () => { if (motor.srcI === esta) terminar(); };
  ctx.resume();
  mantenerDespierto();
  $('#btnPlay').textContent = 'Pausa';
  despertar();
}
function pausar() {
  if (!motor.sonando) return;
  motor.pos = Math.max(0, ahora());
  motor.sonando = false;
  soltarFuentes();
  $('#btnPlay').textContent = 'Cantar';
  despertar();
}
function alternar() {
  if (!motor.bufI) return;
  if (motor.sonando) pausar();
  else { $('#final').hidden = true; sonar(motor.pos >= motor.dur - 0.1 ? 0 : motor.pos); }
}
function irA(t) {
  if (!motor.bufI) return;
  t = Math.max(0, Math.min(t, motor.dur - 0.1));
  $('#final').hidden = true;
  vista.i = -2;
  if (motor.sonando) sonar(t); else motor.pos = t;
}
function terminar() {
  motor.sonando = false; motor.pos = motor.dur;
  soltarFuentes();
  $('#btnPlay').textContent = 'Cantar';
  const sig = cola[0] && catalogo.get(cola[0].id);
  $('#finalSigue').textContent = sig ? `Sigue: ${sig.titulo}${cola[0].quien ? ' — ' + cola[0].quien : ''}` : '';
  $('#btnFinal').textContent = sig ? 'Siguiente canción' : 'Volver al repertorio';
  $('#final').hidden = false;
  despertar();
}

/* ---------------- Canción de prueba (sonidos generados, sin archivos) ---------------- */
const LETRA_DEMO = `[00:02.40]Esta es la prueba de sonido
[00:07.20]La letra se pinta mientras cantas
[00:12.00]Sube o baja la voz de guía
[00:16.80]O apágala y canta por tu cuenta
[00:21.60]¡Que empiece el karaoke familiar!
[00:26.40]`;
async function crearDemo() {
  const sr = 44100, dur = 28.8, compas = 2.4;
  const acordes = [[130.81, [261.63, 329.63, 392.0]], [98.0, [246.94, 293.66, 392.0]], [110.0, [261.63, 329.63, 440.0]], [87.31, [261.63, 349.23, 440.0]]];
  const pintar = (fn) => { const o = new OfflineAudioContext(2, Math.round(sr * dur), sr); fn(o); return o.startRendering(); };
  const nota = (o, f, t, d, tipo, vol) => {
    const osc = o.createOscillator(), g = o.createGain();
    osc.type = tipo; osc.frequency.value = f;
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(vol, t + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, t + d);
    osc.connect(g).connect(o.destination);
    osc.start(t); osc.stop(t + d + 0.05);
  };
  const instrumental = await pintar((o) => {
    for (let c = 0; c < 12; c++) {
      const [bajo, tri] = acordes[c % 4], t = c * compas;
      nota(o, bajo, t, 2.2, 'triangle', 0.3);
      for (let p = 0; p < 4; p++) tri.forEach((f) => nota(o, f, t + p * 0.6, 0.5, 'sine', 0.1));
    }
  });
  const voz = await pintar((o) => {
    for (let c = 1; c < 10; c += 2) { // una frase cada dos compases, donde va cada línea de la letra
      const tri = acordes[c % 4][1], t = c * compas;
      [0, 1, 2, 1, 2, 0, 1].forEach((n, k) => nota(o, tri[n] * 2, t + k * 0.45, 0.42, 'sawtooth', 0.09));
    }
  });
  return { instrumental, voz };
}

/* ---------------- Letra ---------------- */
function leerLrc(txt) {
  const lineas = [];
  for (const ln of txt.split(/\r?\n/)) {
    const marcas = [...ln.matchAll(/\[(\d+):(\d+(?:[.:]\d+)?)\]/g)];
    if (!marcas.length) continue;
    const texto = ln.replace(/\[[^\]]*\]/g, '').replace(/<[^>]*>/g, '').trim();
    for (const m of marcas) lineas.push({ t: Number(m[1]) * 60 + parseFloat(m[2].replace(':', '.')), texto });
  }
  return lineas.sort((a, b) => a.t - b.t);
}

let actual = null; // { id, lineas, desfase }
const vista = { i: -2, palabras: [], cantadas: -1, espera: '', ajuste: 1 };

function ponerLinea(el, texto) { if (el.textContent !== texto) el.textContent = texto; }

// Deja en pantalla la línea i (la que se canta) y la que le sigue.
function montar(i) {
  const L = actual.lineas, elA = $('#lnActual');
  let sig = ''; for (let k = i + 1; k < L.length; k++) if (L[k].texto) { sig = L[k].texto; break; }
  ponerLinea($('#lnSiguiente'), sig);
  const texto = i >= 0 ? L[i].texto : '';
  elA.classList.toggle('espera', !texto);
  vista.palabras = [];
  if (texto) {
    let pos = 0;
    const total = texto.length;
    elA.replaceChildren(...texto.split(/\s+/).flatMap((p, k) => {
      const s = document.createElement('span'); s.textContent = p;
      vista.palabras.push({ s, desde: pos / total });
      pos += p.length + 1;
      return k ? [' ', s] : [s];
    }));
  } else elA.textContent = '';
}

// Achica la letra lo justo para que lo montado quepa en el alto de la pantalla.
function encajar(desde) {
  const bloque = $('#bloque'), alto = $('.letra').clientHeight;
  let a = desde;
  for (let n = 0; n < 16; n++) {
    bloque.style.setProperty('--ajuste', a.toFixed(3));
    if (bloque.offsetHeight <= alto || a <= 0.3) break;
    a *= 0.93;
  }
  return a;
}

// Se mide toda la canción una vez para que el tamaño no salte de una línea a otra:
// todas usan el tamaño de la línea más larga (sin bajar de 72 %; una línea rarísima se achica sola).
function medirCancion() {
  if (!actual || !actual.lineas.length || $('#escenario').hidden) return;
  const bloque = $('#bloque');
  bloque.style.visibility = 'hidden';
  let menor = 1;
  actual.lineas.forEach((l, i) => { if (l.texto) { montar(i); menor = Math.min(menor, encajar(1)); } });
  bloque.style.visibility = '';
  vista.ajuste = Math.max(menor, 0.72);
  vista.i = -2;
}

function pintarLetra(t) {
  const L = actual.lineas;
  if (!L.length) return;
  let i = -1;
  while (i + 1 < L.length && L[i + 1].t <= t) i++;
  if (i !== vista.i) {
    vista.i = i; vista.cantadas = -1; vista.espera = '';
    montar(i);
    encajar(vista.ajuste);
  }
  if (vista.palabras.length) {
    // El .lrc trae la hora de cada línea, no de cada palabra: se reparte la línea de forma pareja.
    const fin = i + 1 < L.length ? L[i + 1].t : L[i].t + 6;
    const avance = (t - L[i].t) / Math.min(Math.max(fin - L[i].t, 0.5), 10);
    let n = 0;
    while (n < vista.palabras.length && vista.palabras[n].desde <= avance) n++;
    if (n !== vista.cantadas) { vista.cantadas = n; vista.palabras.forEach((p, k) => p.s.classList.toggle('c', k < n)); }
  } else {
    // Pausa instrumental: cuenta regresiva de 3 puntos antes de que entre la voz.
    const falta = i + 1 < L.length ? L[i + 1].t - t : Infinity;
    const txt = falta === Infinity ? '' : falta > 3 ? '♪' : '●'.repeat(Math.max(1, Math.ceil(falta)));
    if (txt !== vista.espera) { vista.espera = txt; $('#lnActual').textContent = txt; }
  }
}

/* ---------------- Escenario ---------------- */
let turno = 0;
const mmss = (s) => { s = Math.max(0, Math.floor(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };

async function abrir(id, quien) {
  const c = catalogo.get(id);
  if (!c) return;
  const mio = ++turno;
  pausar(); soltarFuentes();
  motor.bufI = motor.bufV = null; motor.pos = 0; motor.dur = 0; motor.sonando = false;
  renovarContexto(); // dentro del clic, para que el navegador deje sonar
  if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {}); // en el videobeam, sin barras del navegador
  $('#escenario').hidden = false;
  $('#final').hidden = true;
  $('#escTitulo').textContent = c.artista ? `${c.titulo} · ${c.artista}` : c.titulo;
  $('#escCantante').textContent = quien || '';
  ponerLinea($('#lnSiguiente'), '');
  $('#bloque').style.setProperty('--ajuste', 0.6);
  $('#lnActual').classList.remove('espera');
  $('#lnActual').textContent = 'Cargando…';
  actual = { id, lineas: [], desfase: guardado('kf-des:' + id, 0) };
  vista.i = -2;
  pintarDesfase();

  try {
    let bufI, bufV = null, letra = '';
    if (c.demo) {
      const d = await crearDemo(); bufI = d.instrumental; bufV = d.voz; letra = LETRA_DEMO;
    } else {
      const traer = async (rol) => {
        if (!c.local) return bdLeer(`${id}/${rol}`);
        const r = await fetch(rutaLocal(c, rol === 'letra' ? (c.dudosa ? 'letra.dudosa.lrc' : 'letra.lrc') : rol + '.mp3'));
        if (!r.ok) throw new Error('Falta el archivo de ' + rol);
        return r.blob();
      };
      const descifrar = async (rol) => {
        const blob = await traer(rol);
        try {
          return await motor.ctx.decodeAudioData(await blob.arrayBuffer());
        } catch (e) {
          // segundo intento con un motor recién creado y una pausa para que se libere memoria
          await new Promise((ok) => setTimeout(ok, 600));
          if (mio !== turno) throw e;
          renovarContexto();
          return motor.ctx.decodeAudioData(await blob.arrayBuffer());
        }
      };
      [bufI, bufV, letra] = await Promise.all([
        descifrar(c.partes.has('instrumental') ? 'instrumental' : 'completa'),
        c.partes.has('instrumental') && c.partes.has('voz') ? descifrar('voz') : null,
        c.partes.has('letra') ? traer('letra').then((b) => b.text()) : '',
      ]);
    }
    if (mio !== turno) return; // mientras cargaba se eligió otra canción
    motor.bufI = bufI; motor.bufV = bufV; motor.dur = bufI.duration;
    actual.lineas = leerLrc(letra);
    $('#duracion').textContent = mmss(motor.dur);
    $('#btnVoz').disabled = $('#volVoz').disabled = !bufV;
    pintarVoz();
    $('#lnActual').textContent = actual.lineas.length ? '' : 'Esta canción no tiene letra sincronizada';
    medirCancion();
    aplicarVolumen();
    sonar(0);
    despertar();
  } catch (e) {
    if (mio !== turno) return;
    $('#lnActual').textContent = 'No se pudo abrir esta canción';
    ponerLinea($('#lnSiguiente'), String(e && e.message || e));
  }
}

function salir() {
  turno++;
  pausar(); soltarFuentes();
  motor.bufI = motor.bufV = null; motor.pos = 0;
  actual = null;
  if (motor.ctx) { motor.ctx.close().catch(() => {}); motor.ctx = null; }
  $('#escenario').hidden = true;
  document.body.classList.remove('quieto');
  if (vigilia) vigilia.release();
}

function pintarVoz() {
  const hay = !!motor.bufV;
  $('#btnVoz').textContent = !hay ? 'Voz: no hay' : vozActiva ? 'Voz: sí' : 'Voz: no';
  $('#btnVoz').setAttribute('aria-pressed', String(hay && vozActiva));
}
function alternarVoz() { vozActiva = !vozActiva; guardar('kf-voz', vozActiva); pintarVoz(); aplicarVolumen(); }

function pintarDesfase() {
  const d = actual ? actual.desfase : 0;
  $('#desValor').textContent = (d > 0 ? '+' : '') + d.toFixed(2).replace(/0$/, '') + ' s';
}
function moverDesfase(paso) {
  if (!actual) return;
  actual.desfase = Math.round((actual.desfase + paso) * 100) / 100;
  guardar('kf-des:' + actual.id, actual.desfase);
  pintarDesfase();
}

let escala = guardado('kf-escala', 1);
function ponerEscala(e) {
  escala = Math.max(0.5, Math.min(1.6, Math.round(e * 10) / 10));
  guardar('kf-escala', escala);
  document.documentElement.style.setProperty('--escala', escala);
  medirCancion();
}
let margen = guardado('kf-margen', 3);
function ponerMargen(m) {
  margen = Math.max(0, Math.min(12, Math.round(m)));
  guardar('kf-margen', margen);
  document.documentElement.style.setProperty('--margen', margen);
  $('#prMarValor').textContent = margen + ' %';
  medirCancion();
}
function ponerTema(t) { document.body.dataset.tema = t; guardar('kf-tema', t); }
const alternarTema = () => ponerTema(document.body.dataset.tema === 'claro' ? 'oscuro' : 'claro');
function pantallaCompleta() {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen().catch(() => {});
}

// Que el computador no apague ni oscurezca la pantalla a mitad de canción.
let vigilia = null;
async function mantenerDespierto() {
  try { if (navigator.wakeLock && !vigilia) { vigilia = await navigator.wakeLock.request('screen'); vigilia.onrelease = () => { vigilia = null; }; } } catch { /* el navegador no lo permite: no es grave */ }
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && !$('#escenario').hidden) mantenerDespierto(); });

// Los controles se esconden a los pocos segundos de cantar; cualquier movimiento los trae de vuelta.
let reposo = 0;
function despertar() {
  document.body.classList.remove('quieto');
  clearTimeout(reposo);
  reposo = setTimeout(() => { if (motor.sonando && !$('#escenario').hidden) document.body.classList.add('quieto'); }, 3500);
}

let arrastrando = false;
function cuadro() {
  requestAnimationFrame(cuadro);
  if (!actual || !motor.bufI) return;
  const t = ahora();
  $('#tiempo').textContent = mmss(t);
  if (!arrastrando) $('#progreso').value = motor.dur ? Math.round((t / motor.dur) * 1000) : 0;
  // desfase positivo = la letra sale antes
  pintarLetra(t + actual.desfase);
}

/* ---------------- Eventos ---------------- */
$('#btnCargar').onclick = () => $('#entradaCarpeta').click();
$('#entradaCarpeta').onchange = (e) => { const fs = [...e.target.files]; e.target.value = ''; cargarArchivos(fs); };
$('#buscar').oninput = pintarLista;
$('#btnVaciar').onclick = async () => {
  if (!confirm('¿Borrar de este navegador todas las canciones guardadas? (Los archivos de tu carpeta no se tocan.)')) return;
  await bdVaciar(); cola = []; refrescar();
};
$('#btnEmpezarCola').onclick = siguienteDeCola;
$('#btnTema').onclick = $('#btnTema2').onclick = alternarTema;

$('#btnSalir').onclick = salir;
$('#btnReiniciar').onclick = () => { irA(0); if (!motor.sonando) alternar(); };
$('#btnPlay').onclick = alternar;
$('#btnSiguiente').onclick = siguienteDeCola;
$('#btnFinal').onclick = siguienteDeCola;
$('#btnVoz').onclick = alternarVoz;
$('#volVoz').oninput = () => { guardar('kf-volvoz', Number($('#volVoz').value)); aplicarVolumen(); };
$('#volMusica').oninput = () => { guardar('kf-volmusica', Number($('#volMusica').value)); aplicarVolumen(); };
$('#desMenos').onclick = () => moverDesfase(-0.25);
$('#desMas').onclick = () => moverDesfase(0.25);
$('#tamMenos').onclick = () => ponerEscala(escala - 0.1);
$('#tamMas').onclick = () => ponerEscala(escala + 0.1);
$('#btnPantalla').onclick = $('#prPantalla').onclick = pantallaCompleta;

// Prueba de pantalla: marco en los bordes, letra de muestra y escalera de grises.
$('#grises').replaceChildren(...[0, 14, 28, 43, 57, 71, 86, 100].map((v, k) => {
  const c = document.createElement('span');
  c.style.background = `rgb(${v}% ${v}% ${v}%)`; c.style.color = v > 50 ? '#000' : '#fff'; c.textContent = k + 1;
  return c;
}));
$('#btnProbar').onclick = () => { $('#prueba').hidden = false; };
$('#prCerrar').onclick = () => { $('#prueba').hidden = true; };
$('#prTema').onclick = alternarTema;
$('#prTamMenos').onclick = () => ponerEscala(escala - 0.1);
$('#prTamMas').onclick = () => ponerEscala(escala + 0.1);
$('#prMarMenos').onclick = () => ponerMargen(margen - 1);
$('#prMarMas').onclick = () => ponerMargen(margen + 1);
let trasGirar = 0;
window.addEventListener('resize', () => { clearTimeout(trasGirar); trasGirar = setTimeout(medirCancion, 150); });
$('#progreso').oninput = () => { arrastrando = true; };
$('#progreso').onchange = () => { arrastrando = false; irA(($('#progreso').value / 1000) * motor.dur); };

// Chrome inventa "mousemove" cuando cambia lo que hay bajo el cursor (la letra): solo cuenta si el ratón se movió de verdad.
let raton = '';
document.addEventListener('mousemove', (e) => { const p = e.screenX + ',' + e.screenY; if (p !== raton) { raton = p; despertar(); } });
document.addEventListener('pointerdown', despertar);
document.addEventListener('keydown', (e) => {
  if ($('#escenario').hidden || e.ctrlKey || e.altKey || e.metaKey) return;
  despertar();
  const subirVoz = (d) => { const v = $('#volVoz'); v.value = Number(v.value) + d; v.oninput(); };
  const teclas = {
    ' ': alternar, ArrowLeft: () => irA(ahora() - 5), ArrowRight: () => irA(ahora() + 5),
    ArrowUp: () => subirVoz(10), ArrowDown: () => subirVoz(-10),
    v: alternarVoz, n: siguienteDeCola, r: () => $('#btnReiniciar').onclick(), f: pantallaCompleta, t: alternarTema,
    ',': () => moverDesfase(-0.25), '.': () => moverDesfase(0.25), '+': () => ponerEscala(escala + 0.1), '-': () => ponerEscala(escala - 0.1),
    Escape: () => { if (!document.fullscreenElement) salir(); },
  };
  const accion = teclas[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (!accion) return;
  e.preventDefault();
  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur(); // que Espacio no repita el último botón
  accion();
});

/* ---------------- Arranque ---------------- */
ponerTema(guardado('kf-tema', 'oscuro'));
ponerEscala(escala);
ponerMargen(margen);
$('#volVoz').value = guardado('kf-volvoz', 60);
$('#volMusica').value = guardado('kf-volmusica', 100);
refrescar();
requestAnimationFrame(cuadro);
if ('serviceWorker' in navigator && location.protocol.startsWith('http')) navigator.serviceWorker.register('sw.js');
