const API = import.meta.env.VITE_API_URL || "http://localhost:8000";

let tokens = null;
try {
  tokens = JSON.parse(sessionStorage.getItem("kaizen_tokens") || "null");
} catch {
  tokens = null;
}

function guardar(t) {
  tokens = t;
  try {
    if (t) sessionStorage.setItem("kaizen_tokens", JSON.stringify(t));
    else sessionStorage.removeItem("kaizen_tokens");
  } catch {
    /* sin almacenamiento: queda en memoria */
  }
}

let empresaActiva = null;
/** Todas las peticiones viajan con la empresa seleccionada; el backend solo devuelve datos de ella. */
export const setEmpresaActiva = (id) => (empresaActiva = id ? String(id) : null);

export const haySesion = () => !!tokens;
export async function salir() {
  try {
    if (tokens) await api("/api/auth/salir/", { method: "POST" });
  } catch {
    /* igual se cierra en el navegador */
  }
  guardar(null);
}

export async function entrar(usuario, clave) {
  const r = await fetch(`${API}/api/auth/login/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: usuario, password: clave }),
  });
  if (!r.ok) throw new Error("Usuario o contraseña incorrectos");
  const datos = await r.json();
  if (datos.access) guardar(datos);
  return datos; // {segundo_factor: "verificar"|"configurar", desafio} cuando falta el código
}

/** Pasos del segundo factor sin sesión todavía (con el desafío que dejó la contraseña). */
export async function pasoSegundoFactor(paso, datos) {
  const r = await fetch(`${API}/api/auth/2fa/${paso}/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(datos),
  });
  const cuerpo = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(cuerpo.error || cuerpo.detail || "No se pudo completar.");
  if (cuerpo.access) guardar(cuerpo);
  return cuerpo;
}

async function refrescar() {
  const r = await fetch(`${API}/api/auth/refresh/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh: tokens?.refresh }),
  });
  if (!r.ok) {
    guardar(null);
    throw new Error("La sesión expiró");
  }
  guardar({ ...tokens, access: (await r.json()).access });
}

export async function api(ruta, opciones = {}, reintento = true) {
  const r = await fetch(`${API}${ruta}`, {
    ...opciones,
    headers: {
      // Un cuerpo en texto es JSON; los archivos (FormData) llevan su propio tipo.
      ...(typeof opciones.body === "string" ? { "Content-Type": "application/json" } : {}),
      ...(opciones.headers || {}),
      Authorization: `Bearer ${tokens?.access}`,
      ...(empresaActiva && !opciones.sinEmpresa ? { "X-Empresa": empresaActiva } : {}),
    },
  });
  if (r.status === 401 && reintento && tokens?.refresh) {
    await refrescar();
    return api(ruta, opciones, false);
  }
  if (!r.ok) {
    const cuerpo = await r.json().catch(() => ({}));
    const error = new Error(mensajeDeError(cuerpo, r.status));
    error.campos = cuerpo; // errores por campo, para marcarlos en el formulario
    throw error;
  }
  if (r.status === 204) return null;
  return r.json();
}

export const enviar = (ruta, datos) =>
  api(ruta, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos) });

/** Texto legible del error que devuelve el backend ({error}, {detail} o errores por campo). */
function mensajeDeError(cuerpo, estado) {
  if (cuerpo.error) return cuerpo.error;
  if (cuerpo.detail) return cuerpo.detail;
  const campos = Object.values(cuerpo).flat().filter((v) => typeof v === "string");
  return campos.length ? campos.join(" ") : `No se pudo completar (error ${estado}).`;
}

/** Descarga un archivo protegido (con la sesión y la empresa activa) y lo guarda con el nombre dado. */
export async function descargar(ruta, nombre) {
  const r = await fetch(`${API}${ruta}`, {
    headers: { Authorization: `Bearer ${tokens?.access}`, ...(empresaActiva ? { "X-Empresa": empresaActiva } : {}) },
  });
  if (!r.ok) throw new Error(`No se pudo descargar (error ${r.status}).`);
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = nombre;
  a.click();
  URL.revokeObjectURL(url);
}

/** POST con JSON que devuelve un archivo (p. ej. el archivo plano de pagos al banco). Usa el nombre que envía el servidor. */
export async function descargarPost(ruta, datos, nombre = "archivo") {
  const r = await fetch(`${API}${ruta}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${tokens?.access}`,
      ...(empresaActiva ? { "X-Empresa": empresaActiva } : {}) },
    body: JSON.stringify(datos),
  });
  if (!r.ok) {
    let msg = `No se pudo generar (error ${r.status}).`;
    try { const j = await r.json(); msg = j.error || j.detail || Object.values(j).flat().join(" ") || msg; } catch { /* sin cuerpo JSON */ }
    throw new Error(msg);
  }
  const m = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "");
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = m ? m[1] : nombre;
  a.click();
  URL.revokeObjectURL(url);
}
