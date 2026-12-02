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
  guardar(await r.json());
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
      ...(opciones.headers || {}),
      Authorization: `Bearer ${tokens?.access}`,
      ...(empresaActiva && !opciones.sinEmpresa ? { "X-Empresa": empresaActiva } : {}),
    },
  });
  if (r.status === 401 && reintento && tokens?.refresh) {
    await refrescar();
    return api(ruta, opciones, false);
  }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `Error ${r.status}`);
  return r.json();
}

export const enviar = (ruta, datos) =>
  api(ruta, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos) });
