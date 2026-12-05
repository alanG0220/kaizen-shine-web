import { Fragment, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "./api";
import FichasClientes from "./FichasClientes";
import "./estilos/tareas.css";

const fechaCorta = (v) => (v ? new Date(`${v}T00:00:00`).toLocaleDateString("es-CO", { day: "2-digit", month: "short" }) : "—");
const fechaLarga = (v) => (v ? new Date(v).toLocaleString("es-CO", { dateStyle: "medium", timeStyle: "short" }) : "");
const pesos = (v) => (v == null || v === "" ? "" : Number(v).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 }));
const patch = (id, datos) => api(`/api/tareas/${id}/`, { method: "PATCH", body: JSON.stringify(datos) });
const post = (ruta, datos) => api(ruta, { method: "POST", body: JSON.stringify(datos) });

const AGRUPAR = [
  { id: "periodo", nombre: "Periodo" },
  { id: "alerta", nombre: "Alerta" },
  { id: "estado", nombre: "Estado" },
  { id: "analista", nombre: "Analista" },
  { id: "obligacion", nombre: "Obligación" },
];
const URGENTES = "Vencida,Vence hoy,Vence en 7 días";

export function Avatar({ persona, pequeno }) {
  if (!persona) return <span className={`avatar vacio ${pequeno ? "pequeno" : ""}`} title="Sin asignar">+</span>;
  const tono = [...persona.nombre].reduce((s, c) => s + c.charCodeAt(0), 0) % 360;
  return (
    <span className={`avatar ${pequeno ? "pequeno" : ""}`} style={{ background: `hsl(${tono} 55% 45%)` }} title={`${persona.nombre} · ${persona.rol}`}>
      {persona.iniciales}
    </span>
  );
}

/** Etiqueta de estado de color; al hacer clic despliega los estados para cambiarlo (menú flotante). */
function Estado({ tarea, estados, cambiar }) {
  const [menu, setMenu] = useState(null);
  useEffect(() => {
    if (!menu) return;
    const cerrar = () => setMenu(null);
    // Se activa un instante después de abrir: ni el clic que lo abrió ni el desplazamiento
    // que hace el navegador para mostrar el botón deben cerrarlo.
    const id = setTimeout(() => {
      window.addEventListener("click", cerrar);
      window.addEventListener("scroll", cerrar, true);
    }, 200);
    window.addEventListener("keydown", cerrar);
    return () => {
      clearTimeout(id);
      window.removeEventListener("click", cerrar);
      window.removeEventListener("scroll", cerrar, true);
      window.removeEventListener("keydown", cerrar);
    };
  }, [menu]);
  function abrir(e) {
    e.stopPropagation();
    if (menu) return setMenu(null);
    const r = e.currentTarget.getBoundingClientRect();
    const alto = estados.length * 37 + 16;
    const arriba = r.bottom + alto > window.innerHeight ? Math.max(8, r.top - alto) : r.bottom + 4;
    setMenu({ top: arriba, left: Math.min(window.innerWidth - 220, Math.max(8, r.left + r.width / 2 - 105)) });
  }
  return (
    <>
      <div className={`celda-estado e-${tarea.estado}`} style={{ background: tarea.estado_color }} onClick={abrir}>
        {tarea.estado_nombre}
      </div>
      {menu && createPortal(
        <div className="selector-estado" style={menu} onClick={(e) => e.stopPropagation()}>
          {estados.map((e) => (
            <button key={e.id} className={`e-${e.id}`} style={{ background: e.color, outline: e.id === tarea.estado ? "2px solid #323338" : "none" }}
              onClick={() => (setMenu(null), e.id !== tarea.estado && cambiar(tarea, { estado: e.id }))}>
              {e.nombre}
            </button>
          ))}
        </div>,
        document.body, // fuera de la celda y de cualquier <label>, que reenviaría el clic al menú
      )}
    </>
  );
}

function Bateria({ tareas, estados }) {
  const total = tareas.length || 1;
  return (
    <div className="bateria" title="Distribución por estado">
      {estados.map((e) => {
        const n = tareas.filter((t) => t.estado === e.id).length;
        return n ? <span key={e.id} style={{ width: `${(100 * n) / total}%`, background: e.color }} title={`${e.nombre}: ${n}`} /> : null;
      })}
    </div>
  );
}

/**
 * Control de tareas de la firma, estilo tablero: un tablero por responsabilidad (Retención, IVA, PILA,
 * Contabilidad mensual…), grupos plegables, estados de color, responsables, fechas y alertas,
 * vista Kanban y carga medible por analista.
 */
export default function Tareas() {
  const [resumen, setResumen] = useState(null);
  const [tareas, setTareas] = useState([]);
  const [seccion, setSeccion] = useState({ tipo: "mias" });
  const [vista, setVista] = useState("tabla");
  const [agrupar, setAgrupar] = useState("periodo");
  const [buscar, setBuscar] = useState("");
  const [persona, setPersona] = useState("");
  const [periodo, setPeriodo] = useState("");
  const [ocultarCumplidas, setOcultarCumplidas] = useState(true);
  const [plegados, setPlegados] = useState(new Set());
  const [abierta, setAbierta] = useState(null);
  const [mensaje, setMensaje] = useState(null);
  const [cargando, setCargando] = useState(false);
  const [recarga, setRecarga] = useState(0);

  useEffect(() => {
    api("/api/tareas/resumen/").then((r) => {
      setResumen(r);
      if (!r.yo) setSeccion((s) => (s.tipo === "mias" ? { tipo: "urgentes" } : s));
    }).catch((e) => setMensaje({ error: e.message }));
  }, [recarga]);

  useEffect(() => {
    if (seccion.tipo === "equipo" || seccion.tipo === "clientes") return;
    const q = new URLSearchParams();
    if (seccion.tipo === "tablero") q.set("tablero", seccion.id);
    if (seccion.tipo === "mias") q.set("mias", "1");
    if (seccion.tipo === "urgentes") q.set("alerta", URGENTES);
    if (persona && seccion.tipo !== "mias") q.set("analista", persona);
    if (periodo) q.set("periodo", periodo);
    if (buscar.trim()) q.set("buscar", buscar.trim());
    if (ocultarCumplidas && seccion.tipo !== "urgentes") q.set("abiertas", "1");
    setCargando(true);
    const t = setTimeout(() => {
      api(`/api/tareas/?${q}`).then(setTareas).catch((e) => setMensaje({ error: e.message })).finally(() => setCargando(false));
    }, buscar ? 250 : 0);
    return () => clearTimeout(t);
  }, [seccion, persona, periodo, buscar, ocultarCumplidas, recarga]);

  async function cambiar(tarea, datos) {
    setMensaje(null);
    try {
      const nueva = await patch(tarea.id, datos);
      setTareas((ts) => ts.map((t) => (t.id === nueva.id ? nueva : t)));
      if (abierta?.id === nueva.id) setAbierta(nueva);
      api("/api/tareas/resumen/").then(setResumen).catch(() => {});
      return nueva;
    } catch (e) {
      setMensaje({ error: e.message });
      return null;
    }
  }

  const grupos = useMemo(() => {
    if (!resumen) return [];
    const mapa = new Map();
    const clave = {
      periodo: (t) => [t.periodo, t.periodo, "#579bfc"],
      alerta: (t) => [t.alerta, t.alerta, t.alerta_color],
      estado: (t) => [t.estado, t.estado_nombre, t.estado_color],
      analista: (t) => [t.analista?.id || 0, t.analista?.nombre || "Sin analista", "#a25ddc"],
      obligacion: (t) => [t.obligacion, t.obligacion, resumen.tableros.find((b) => b.id === t.tablero_id)?.color || "#579bfc"],
    }[agrupar];
    for (const t of tareas) {
      const [id, nombre, color] = clave(t);
      if (!mapa.has(id)) mapa.set(id, { id, nombre, color, tareas: [] });
      mapa.get(id).tareas.push(t);
    }
    const lista = [...mapa.values()];
    const orden = {
      alerta: (g) => resumen.alertas.findIndex((a) => a.nombre === g.id),
      estado: (g) => resumen.estados.findIndex((e) => e.id === g.id),
    }[agrupar];
    const primeraFecha = (g) => Math.min(...g.tareas.map((t) => (t.fecha_limite ? new Date(t.fecha_limite).getTime() : Infinity)));
    return lista.sort((a, b) => (orden ? orden(a) - orden(b) : agrupar === "periodo" ? primeraFecha(a) - primeraFecha(b) : String(a.nombre).localeCompare(b.nombre)));
  }, [tareas, agrupar, resumen]);

  if (!resumen) return <p className="vacio">{mensaje?.error || "Cargando el control de tareas…"}</p>;

  const tablero = seccion.tipo === "tablero" ? resumen.tableros.find((b) => b.id === seccion.id) : null;
  const titulo = { mias: "Mi trabajo", urgentes: "Urgentes", equipo: "Carga del equipo", clientes: "Clientes" }[seccion.tipo] || tablero?.nombre;
  const mias = resumen.yo && resumen.equipo.find((p) => p.id === resumen.yo.id);
  const metricas = tablero || (seccion.tipo === "mias" && mias) || resumen.general;
  const ir = (s) => (setSeccion(s), setAbierta(null), setPersona(s.persona || ""), setMensaje(null));

  return (
    <section className="monday">
      <aside className="espacio">
        <h3>Control de tareas</h3>
        {resumen.yo && (
          <button className={seccion.tipo === "mias" ? "lado activo" : "lado"} onClick={() => ir({ tipo: "mias" })}>
            <span>👤 Mi trabajo</span>
          </button>
        )}
        <button className={seccion.tipo === "urgentes" ? "lado activo" : "lado"} onClick={() => ir({ tipo: "urgentes" })}>
          <span>🔥 Urgentes</span>
          <b className="contador alerta-roja">{resumen.general.vencidas + resumen.general.hoy + resumen.general.semana}</b>
        </button>
        <button className={seccion.tipo === "equipo" ? "lado activo" : "lado"} onClick={() => ir({ tipo: "equipo" })}>
          <span>📊 Carga del equipo</span>
        </button>
        <button className={seccion.tipo === "clientes" ? "lado activo" : "lado"} onClick={() => ir({ tipo: "clientes" })}>
          <span>🗂 Clientes</span>
        </button>
        <h4>Tableros</h4>
        {resumen.tableros.filter((b) => b.total).map((b) => (
          <button key={b.id} className={tablero?.id === b.id ? "lado activo" : "lado"} onClick={() => ir({ tipo: "tablero", id: b.id })}>
            <span><i className="punto" style={{ background: b.color }} />{b.nombre}</span>
            {b.vencidas > 0 ? <b className="contador alerta-roja" title="Vencidas">{b.vencidas}</b> : <b className="contador">{b.pendientes}</b>}
          </button>
        ))}
      </aside>

      <div className="tablero-principal">
        <div className="cabeza-tablero">
          <h2>{titulo}</h2>
          <div className="indicadores">
            <span><b>{metricas.total}</b> tareas</span>
            <span><b>{metricas.cumplimiento}%</b> cumplidas</span>
            {metricas.a_tiempo_pct != null && <span><b>{metricas.a_tiempo_pct}%</b> a tiempo</span>}
            <span className="rojo"><b>{metricas.vencidas}</b> vencidas</span>
            <span className="naranja"><b>{metricas.hoy + metricas.semana}</b> en 7 días</span>
            {metricas.clientes > 0 && <span><b>{metricas.clientes}</b> clientes</span>}
          </div>
        </div>
        {mensaje?.error && <p className="error">{mensaje.error}</p>}
        {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}

        {seccion.tipo === "clientes" ? (
          <FichasClientes resumen={resumen} setMensaje={setMensaje} alCambiar={() => setRecarga((n) => n + 1)} />
        ) : seccion.tipo === "equipo" ? (
          <Equipo resumen={resumen} ver={(id) => ir({ tipo: "urgentes", persona: String(id) })}
            alCambiar={() => setRecarga((n) => n + 1)} setMensaje={setMensaje} />
        ) : (
          <>
            <div className="barra-tablero">
              <div className="vistas">
                <button className={vista === "tabla" ? "activa" : ""} onClick={() => setVista("tabla")}>▤ Tabla</button>
                <button className={vista === "kanban" ? "activa" : ""} onClick={() => setVista("kanban")}>▥ Kanban</button>
              </div>
              <input className="buscar" value={buscar} onChange={(e) => setBuscar(e.target.value)} placeholder="🔍 Buscar cliente, NIT u obligación" />
              {seccion.tipo !== "mias" && (
                <div className="personas-filtro">
                  {resumen.equipo.filter((p) => p.activo && p.total).map((p) => (
                    <button key={p.id} className={String(p.id) === persona ? "activa" : ""} onClick={() => setPersona(String(p.id) === persona ? "" : String(p.id))}>
                      <Avatar persona={p} pequeno />
                    </button>
                  ))}
                </div>
              )}
              <select value={periodo} onChange={(e) => setPeriodo(e.target.value)}>
                <option value="">Todos los periodos</option>
                {resumen.periodos.map((p) => <option key={p}>{p}</option>)}
              </select>
              {vista === "tabla" && (
                <label className="agrupar">Agrupar por
                  <select value={agrupar} onChange={(e) => setAgrupar(e.target.value)}>
                    {AGRUPAR.map((a) => <option key={a.id} value={a.id}>{a.nombre}</option>)}
                  </select>
                </label>
              )}
              {seccion.tipo !== "urgentes" && (
                <label className="check-linea">
                  <input type="checkbox" checked={ocultarCumplidas} onChange={(e) => setOcultarCumplidas(e.target.checked)} /> Ocultar cumplidas
                </label>
              )}
            </div>

            {cargando && !tareas.length ? <p className="vacio">Cargando…</p> : tareas.length === 0 ? (
              <p className="vacio">{seccion.tipo === "mias" ? "No tiene tareas abiertas. 🎉" : "No hay tareas con estos filtros."}</p>
            ) : vista === "kanban" ? (
              <Kanban tareas={tareas} estados={resumen.estados} abrir={setAbierta} cambiar={cambiar} />
            ) : (
              <div className="grupos">
                {grupos.map((g) => {
                  const plegado = plegados.has(g.id);
                  return (
                    <div key={g.id} className="grupo" style={{ "--color": g.color }}>
                      <div className="cabeza-grupo" onClick={() => {
                        const s = new Set(plegados);
                        s.has(g.id) ? s.delete(g.id) : s.add(g.id);
                        setPlegados(s);
                      }}>
                        <span className="flecha">{plegado ? "▸" : "▾"}</span>
                        <b>{g.nombre}</b>
                        <span className="sub">{g.tareas.length} {g.tareas.length === 1 ? "tarea" : "tareas"}</span>
                        <Bateria tareas={g.tareas} estados={resumen.estados} />
                      </div>
                      {!plegado && (
                        <div className="desliza"><table className="tabla-tareas">
                          <thead>
                            <tr>
                              <th className="col-check" title="Entregado">✓</th>
                              <th>Cliente</th>
                              {agrupar !== "obligacion" && <th>Obligación</th>}
                              {agrupar !== "periodo" && <th>Periodo</th>}
                              <th className="col-persona">Analista</th>
                              <th className="col-persona">Revisor</th>
                              <th className="col-estado">Estado</th>
                              <th className="col-fecha">Fecha límite</th>
                              <th className="col-fecha">Interna</th>
                              <th className="col-icono" title="Soporte">📎</th>
                              <th className="col-icono" title="Actualizaciones">💬</th>
                            </tr>
                          </thead>
                          <tbody>
                            {g.tareas.map((t) => (
                              <tr key={t.id} className={abierta?.id === t.id ? "abierta" : ""} onClick={() => setAbierta(t)}>
                                <td className="col-check" onClick={(e) => e.stopPropagation()}>
                                  <input type="checkbox" checked={t.entregado} onChange={(e) => cambiar(t, { entregado: e.target.checked })} />
                                </td>
                                <td className="cliente"><b>{t.cliente}</b></td>
                                {agrupar !== "obligacion" && <td>{t.obligacion}</td>}
                                {agrupar !== "periodo" && <td className="sub">{t.periodo}</td>}
                                <td className="col-persona"><Avatar persona={t.analista} /></td>
                                <td className="col-persona"><Avatar persona={t.revisor} /></td>
                                <td className="col-estado"><Estado tarea={t} estados={resumen.estados} cambiar={cambiar} /></td>
                                <td className="col-fecha">
                                  <span className="chip-fecha" style={{ borderColor: t.alerta_color, color: t.alerta_color }}
                                    title={`${t.alerta}${t.dias != null && !t.cumplida ? ` · ${t.dias} días` : ""}`}>
                                    {t.cumplida ? "✓ " : t.alerta === "Vencida" ? "⚠ " : ""}{fechaCorta(t.fecha_limite)}
                                  </span>
                                </td>
                                <td className="col-fecha sub">{fechaCorta(t.fecha_interna)}</td>
                                <td className="col-icono" onClick={(e) => e.stopPropagation()}>
                                  {t.soporte ? <a href={t.soporte} target="_blank" rel="noreferrer" title="Abrir soporte">📎</a> : ""}
                                </td>
                                <td className="col-icono sub">{t.observaciones ? "💬" : ""}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table></div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>

      {abierta && (
        <Detalle key={abierta.id} tarea={abierta} resumen={resumen} cambiar={cambiar} cerrar={() => setAbierta(null)}
          alRevisar={(t) => (setTareas((ts) => ts.map((x) => (x.id === t.id ? t : x))), setAbierta(t), setRecarga((n) => n + 1))}
          setMensaje={setMensaje} />
      )}
    </section>
  );
}

function Kanban({ tareas, estados, abrir, cambiar }) {
  const [sobre, setSobre] = useState(null);
  return (
    <div className="kanban">
      {estados.map((e) => {
        const columna = tareas.filter((t) => t.estado === e.id);
        return (
          <div key={e.id} className={sobre === e.id ? "columna sobre" : "columna"}
            onDragOver={(ev) => (ev.preventDefault(), setSobre(e.id))} onDragLeave={() => setSobre(null)}
            onDrop={(ev) => {
              setSobre(null);
              const t = tareas.find((x) => String(x.id) === ev.dataTransfer.getData("text/plain"));
              if (t && t.estado !== e.id) cambiar(t, { estado: e.id });
            }}>
            <div className="cabeza-columna" style={{ background: e.color }}>{e.nombre} <span>{columna.length}</span></div>
            {columna.slice(0, 80).map((t) => (
              <div key={t.id} className="tarjeta-tarea" draggable onDragStart={(ev) => ev.dataTransfer.setData("text/plain", t.id)} onClick={() => abrir(t)}>
                <b>{t.cliente}</b>
                <span>{t.obligacion} · {t.periodo}</span>
                <div className="pie-tarjeta">
                  <Avatar persona={t.analista} pequeno />
                  <span className="chip-fecha" style={{ borderColor: t.alerta_color, color: t.alerta_color }}>{fechaCorta(t.fecha_limite)}</span>
                </div>
              </div>
            ))}
            {columna.length > 80 && <p className="sub">y {columna.length - 80} más…</p>}
          </div>
        );
      })}
    </div>
  );
}

function Detalle({ tarea, resumen, cambiar, cerrar, alRevisar, setMensaje }) {
  const [comentarios, setComentarios] = useState([]);
  const [texto, setTexto] = useState("");
  const [obs, setObs] = useState("");
  const [campos, setCampos] = useState({
    fecha_presentacion: tarea.fecha_presentacion || "", numero_formulario: tarea.numero_formulario,
    valor_pagado: tarea.valor_pagado ?? "", soporte: tarea.soporte, observaciones: tarea.observaciones,
  });
  const yo = resumen.yo;
  const puedeRevisar = yo && (["Gerente", "Jefe de calidad", "Revisor"].includes(yo.rol) || yo.id === tarea.revisor?.id);

  useEffect(() => {
    api(`/api/tareas/${tarea.id}/comentarios/`).then(setComentarios).catch(() => setComentarios([]));
  }, [tarea.id, tarea.estado, tarea.entregado, tarea.revisado_por?.id]);

  const guardar = (campo) => {
    const valor = campos[campo] === "" && ["fecha_presentacion", "valor_pagado"].includes(campo) ? null : campos[campo];
    const actual = tarea[campo] ?? (campo === "valor_pagado" || campo === "fecha_presentacion" ? null : "");
    if (String(valor ?? "") !== String(actual ?? "")) cambiar(tarea, { [campo]: valor });
  };
  async function revisar(aprobada) {
    try {
      const t = await post(`/api/tareas/${tarea.id}/revisar/`, { aprobada, observacion: obs });
      setObs("");
      alRevisar(t);
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }
  async function comentar(e) {
    e.preventDefault();
    if (!texto.trim()) return;
    setComentarios(await post(`/api/tareas/${tarea.id}/comentarios/`, { texto }));
    setTexto("");
  }

  return (
    <aside className="detalle-tarea">
      <div className="cabeza-detalle">
        <div>
          <h3>{tarea.cliente}</h3>
          <p className="sub">{tarea.obligacion} · {tarea.periodo} · NIT {tarea.nit}</p>
        </div>
        <button className="cerrar-detalle" onClick={cerrar} title="Cerrar">✕</button>
      </div>
      <div className="campos-detalle">
        <div className="campo">Estado <Estado tarea={tarea} estados={resumen.estados} cambiar={cambiar} /></div>
        <label>Entregada
          <input type="checkbox" checked={tarea.entregado} onChange={(e) => cambiar(tarea, { entregado: e.target.checked })} />
        </label>
        {["analista", "revisor"].map((c) => (
          <label key={c}>{c === "analista" ? "Analista" : "Revisor"}
            <select value={tarea[c]?.id || ""} onChange={(e) => cambiar(tarea, { [c]: e.target.value ? Number(e.target.value) : null })}>
              <option value="">Sin asignar</option>
              {resumen.equipo.filter((p) => p.activo).map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
            </select>
          </label>
        ))}
        <label>Fecha límite
          <span><span className="chip-fecha" style={{ borderColor: tarea.alerta_color, color: tarea.alerta_color }}>{fechaCorta(tarea.fecha_limite)}</span> {tarea.cumplida ? "Cumplida" : tarea.dias == null ? "Sin fecha" : tarea.dias < 0 ? `Vencida hace ${-tarea.dias} ${tarea.dias === -1 ? "día" : "días"}` : tarea.dias === 0 ? "Vence hoy" : `Faltan ${tarea.dias} ${tarea.dias === 1 ? "día" : "días"}`}</span>
        </label>
        <label>Fecha interna <span>{fechaCorta(tarea.fecha_interna)}</span></label>
        <label>Fecha de presentación
          <input type="date" value={campos.fecha_presentacion} onChange={(e) => setCampos({ ...campos, fecha_presentacion: e.target.value })} onBlur={() => guardar("fecha_presentacion")} />
        </label>
        <label>N.º de formulario
          <input value={campos.numero_formulario} onChange={(e) => setCampos({ ...campos, numero_formulario: e.target.value })} onBlur={() => guardar("numero_formulario")} />
        </label>
        <label>Valor pagado
          <input type="number" min="0" value={campos.valor_pagado} onChange={(e) => setCampos({ ...campos, valor_pagado: e.target.value })} onBlur={() => guardar("valor_pagado")} />
        </label>
        <label>Soporte (Drive)
          <span className="soporte">
            <input type="url" value={campos.soporte} placeholder="https://drive.google.com/…" onChange={(e) => setCampos({ ...campos, soporte: e.target.value })} onBlur={() => guardar("soporte")} />
            {tarea.soporte && <a href={tarea.soporte} target="_blank" rel="noreferrer">Abrir</a>}
          </span>
        </label>
        <label>Aviso al cliente
          <select value={tarea.aviso_cliente} onChange={(e) => cambiar(tarea, { aviso_cliente: e.target.value })}>
            <option value="PEN">Pendiente</option><option value="ENV">Enviado</option><option value="NA">No aplica</option>
          </select>
        </label>
        <label className="ancho">Observaciones
          <textarea rows="2" value={campos.observaciones} onChange={(e) => setCampos({ ...campos, observaciones: e.target.value })} onBlur={() => guardar("observaciones")} />
        </label>
      </div>

      {tarea.requiere_revision && (
        <div className="revision">
          <h4>Revisión</h4>
          {tarea.revisado_por ? (
            <p>✅ Revisada por <b>{tarea.revisado_por.nombre}</b> el {fechaCorta(tarea.fecha_revision)}{tarea.valor_pagado ? ` · ${pesos(tarea.valor_pagado)}` : ""}</p>
          ) : (
            <p className="sub">Sin revisión no se presenta. Revisor asignado: {tarea.revisor?.nombre || "sin asignar"}.</p>
          )}
          {puedeRevisar && !tarea.cumplida && (
            <div className="fila">
              <input value={obs} onChange={(e) => setObs(e.target.value)} placeholder="Observación (obligatoria para devolver)" />
              <button onClick={() => revisar(true)}>Aprobar</button>
              <button className="secundario" onClick={() => revisar(false)}>Devolver</button>
            </div>
          )}
        </div>
      )}

      <div className="actualizaciones">
        <h4>Actualizaciones</h4>
        <form onSubmit={comentar}>
          <textarea rows="2" value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Escriba una actualización para el equipo…" />
          <button disabled={!texto.trim()}>Publicar</button>
        </form>
        {comentarios.map((c) => (
          <div key={c.id} className="comentario">
            <b>{c.autor}</b> <span className="sub">{fechaLarga(c.creado)}</span>
            <p>{c.texto}</p>
          </div>
        ))}
        {comentarios.length === 0 && <p className="sub">Sin actualizaciones todavía.</p>}
      </div>
    </aside>
  );
}

function Equipo({ resumen, ver, alCambiar, setMensaje }) {
  const personas = resumen.equipo.filter((p) => p.total).sort((a, b) => b.vencidas - a.vencidas || b.pendientes - a.pendientes);
  const [obligacion, setObligacion] = useState("");
  const [periodo, setPeriodo] = useState("");
  const [archivo, setArchivo] = useState(null);
  const [resultado, setResultado] = useState(null);

  async function generar(e) {
    e.preventDefault();
    try {
      const r = await post("/api/tareas/generar/", { obligacion, periodo });
      setMensaje({ ok: `Se crearon ${r.creadas} tareas.${r.sin_fecha.length ? ` Sin fecha en el calendario: ${r.sin_fecha.join(", ")}.` : ""}` });
      alCambiar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  async function importar(e) {
    e.preventDefault();
    const fd = new FormData();
    fd.append("archivo", archivo);
    try {
      setResultado(await api("/api/tareas/importar/", { method: "POST", body: fd }));
      alCambiar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }

  return (
    <div className="equipo">
      <div className="tarjetas-equipo">
        {personas.map((p) => (
          <button key={p.id} className="tarjeta-persona" onClick={() => ver(p.id)} title="Ver sus urgentes">
            <div className="quien"><Avatar persona={p} /><div><b>{p.nombre}</b><span className="sub">{p.rol} · {p.clientes} clientes</span></div></div>
            <div className="barra-avance"><span style={{ width: `${p.cumplimiento}%` }} /></div>
            <dl>
              <dt>Cumplidas</dt><dd>{p.cumplidas} de {p.total} ({p.cumplimiento}%)</dd>
              <dt>A tiempo</dt><dd>{p.a_tiempo_pct == null ? "—" : `${p.a_tiempo_pct}%`}</dd>
              <dt className="rojo">Vencidas</dt><dd className="rojo">{p.vencidas}</dd>
              <dt className="naranja">En 7 días</dt><dd className="naranja">{p.hoy + p.semana}</dd>
              <dt>Pendientes</dt><dd>{p.pendientes}</dd>
            </dl>
          </button>
        ))}
      </div>
      {resumen.sin_analista && <p className="alerta">Hay {resumen.sin_analista.pendientes} tareas pendientes sin analista asignado.</p>}

      {resumen.administra && <Avisos setMensaje={setMensaje} alCambiar={alCambiar} />}
      {resumen.administra && <RecordatoriosEntregas setMensaje={setMensaje} />}
      {resumen.administra && <Responsabilidades setMensaje={setMensaje} alCambiar={alCambiar} />}
      {resumen.administra && (
        <div className="configurar">
          <form className="tarjeta" onSubmit={generar}>
            <h4>Generar un periodo nuevo</h4>
            <p className="ayuda">Crea las tareas para todos los clientes que tienen la obligación, con su analista, su revisor y la fecha del calendario.</p>
            <select required value={obligacion} onChange={(e) => setObligacion(e.target.value)}>
              <option value="">Obligación…</option>
              {resumen.tableros.map((b) => (
                <optgroup key={b.id} label={b.nombre}>
                  {b.obligaciones.filter((o) => o.activa !== false).map((o) => <option key={o.id} value={o.id}>{o.nombre}</option>)}
                </optgroup>
              ))}
            </select>
            <input required value={periodo} onChange={(e) => setPeriodo(e.target.value)} placeholder="Periodo, ej. Diciembre 2026" />
            <button>Generar tareas</button>
          </form>
          <Calendario setMensaje={setMensaje} alCambiar={alCambiar} />
          <form className="tarjeta" onSubmit={importar}>
            <h4>Importar el control de Google Sheets</h4>
            <p className="ayuda">En Google Sheets: Archivo → Descargar → Microsoft Excel (.xlsx). Se puede volver a importar: actualiza sin duplicar.</p>
            <input type="file" accept=".xlsx" onChange={(e) => setArchivo(e.target.files[0])} />
            <button disabled={!archivo}>Importar</button>
            {resultado && (
              <p className="aviso-ok">
                {resultado.tareas_nuevas} tareas nuevas, {resultado.tareas_actualizadas} actualizadas, {resultado.clientes_nuevos} clientes nuevos
                {resultado.fechas_recuperadas ? `, ${resultado.fechas_recuperadas} fechas recuperadas con el NIT` : ""}.
                {resultado.avisos.map((a, i) => <Fragment key={i}><br />• {a}</Fragment>)}
              </p>
            )}
          </form>
        </div>
      )}
    </div>
  );
}

function Calendario({ setMensaje, alCambiar }) {
  const [anio, setAnio] = useState(String(new Date().getFullYear() + 1));
  const [r, setR] = useState(null);
  async function cargar(e) {
    e.preventDefault();
    try {
      const res = await post("/api/tareas/calendario/", { anio });
      setR(res);
      setMensaje({ ok: `Calendario ${anio}: ${res.vencimientos} vencimientos y ${res.festivos} festivos cargados.` });
      alCambiar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  return (
    <form className="tarjeta" onSubmit={cargar}>
      <h4>Calendario de vencimientos</h4>
      <p className="ayuda">Calcula por reglas los festivos y las fechas DIAN (Decreto 2229 de 2023: día hábil 7 a 16 según el NIT), PILA, nómina electrónica, MinTIC y las fechas internas de contabilidad. No reemplaza las fechas ya cargadas.</p>
      <input type="number" min="2024" max="2100" value={anio} onChange={(e) => setAnio(e.target.value)} />
      <button>Cargar calendario {anio}</button>
      {r && (
        <div className="sub">
          {r.diferentes.length > 0 && <p className="alerta">Fechas ya cargadas que difieren de la regla (se respetaron): {r.diferentes.join(" · ")}</p>}
          <p>Pendientes de la resolución anual (se cargan cuando se publiquen): {r.pendientes_por_resolucion.join(", ")}.</p>
        </div>
      )}
    </form>
  );
}

function Avisos({ setMensaje, alCambiar }) {
  const [dias, setDias] = useState("7");
  const [previa, setPrevia] = useState(null);
  const [elegidos, setElegidos] = useState(new Set());
  const [enviando, setEnviando] = useState(false);

  async function ver() {
    try {
      const p = await api(`/api/tareas/avisos/?dias=${dias}`);
      setPrevia(p);
      setElegidos(new Set(p.filter((c) => c.correo).map((c) => c.empresa_id)));
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }
  async function mandar() {
    setEnviando(true);
    try {
      const r = await post("/api/tareas/avisos/", { dias, empresas: [...elegidos] });
      setMensaje({ ok: `Avisos enviados: ${r.enviados} clientes (${r.tareas_avisadas} obligaciones).`
        + (r.fallidos.length ? ` No se pudieron enviar: ${r.fallidos.join(", ")}.` : "") });
      setPrevia(null);
      alCambiar();
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setEnviando(false);
    }
  }
  const alternar = (id) => {
    const s = new Set(elegidos);
    s.has(id) ? s.delete(id) : s.add(id);
    setElegidos(s);
  };

  return (
    <div className="tarjeta avisos-clientes">
      <h4>✉️ Avisos de vencimiento a clientes</h4>
      <p className="ayuda">Un correo por cliente con sus obligaciones próximas a vencer, pidiendo la información antes de la fecha interna. Cada tarea queda con «Aviso al cliente: Enviado». También se puede programar a diario en el servidor.</p>
      <div className="fila">
        <label className="agrupar">Vencen en los próximos
          <select value={dias} onChange={(e) => (setDias(e.target.value), setPrevia(null))}>
            {["3", "7", "10", "15", "30"].map((d) => <option key={d} value={d}>{d} días</option>)}
          </select>
        </label>
        <button className="secundario" onClick={ver}>Ver a quién se avisa</button>
      </div>
      {previa && (previa.length === 0 ? <p className="sub">No hay avisos pendientes en ese plazo.</p> : (
        <>
          <table className="tabla-avisos">
            <tbody>
              {previa.map((c) => (
                <tr key={c.empresa_id} className={c.correo ? "" : "sin-correo"}>
                  <td><input type="checkbox" disabled={!c.correo} checked={elegidos.has(c.empresa_id)} onChange={() => alternar(c.empresa_id)} /></td>
                  <td><b>{c.cliente}</b><br /><small className="sub">{c.correo || "Sin correo para avisos: agréguelo en la ficha del cliente"}</small></td>
                  <td className="sub">{c.tareas.map((t) => `${t.obligacion} (${fechaCorta(t.fecha_limite)})`).join(" · ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <button disabled={!elegidos.size || enviando} onClick={mandar}>
            {enviando ? "Enviando…" : `Enviar ${elegidos.size} ${elegidos.size === 1 ? "aviso" : "avisos"}`}
          </button>
        </>
      ))}
    </div>
  );
}

function RecordatoriosEntregas({ setMensaje }) {
  const [previa, setPrevia] = useState(null);
  const [elegidos, setElegidos] = useState(new Set());
  const [enviando, setEnviando] = useState(false);
  async function ver() {
    try {
      const p = await api("/api/tareas/entregas/recordatorios/");
      setPrevia(p);
      setElegidos(new Set(p.filter((c) => c.correo).map((c) => c.empresa_id)));
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }
  async function mandar() {
    setEnviando(true);
    try {
      const r = await post("/api/tareas/entregas/recordatorios/", { empresas: [...elegidos] });
      setMensaje({ ok: `Recordatorios enviados: ${r.enviados} clientes (${r.documentos} documentos).`
        + (r.fallidos.length ? ` No se pudieron enviar: ${r.fallidos.join(", ")}.` : "") });
      setPrevia(null);
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setEnviando(false);
    }
  }
  const alternar = (id) => {
    const s = new Set(elegidos);
    s.has(id) ? s.delete(id) : s.add(id);
    setElegidos(s);
  };
  return (
    <div className="tarjeta avisos-clientes">
      <h4>📥 Información pendiente de los clientes</h4>
      <p className="ayuda">Según el manual operativo de cada cliente (documentos con frecuencia diaria, semanal, quincenal o mensual). Se recuerda cuando pasó la fecha esperada y no se ha marcado «Recibido» en la rutina del cliente: hasta 3 veces, cada 3 días. También corre a diario en el servidor.</p>
      <button className="secundario" onClick={ver}>Ver a quién se le recuerda</button>
      {previa && (previa.length === 0 ? <p className="sub">Nadie tiene información atrasada.</p> : (
        <>
          <table className="tabla-avisos">
            <tbody>
              {previa.map((c) => (
                <tr key={c.empresa_id} className={c.correo ? "" : "sin-correo"}>
                  <td><input type="checkbox" disabled={!c.correo} checked={elegidos.has(c.empresa_id)} onChange={() => alternar(c.empresa_id)} /></td>
                  <td><b>{c.cliente}</b><br /><small className="sub">{c.correo || "Sin correo para avisos: agréguelo en la ficha del cliente"}</small></td>
                  <td className="sub">{c.documentos.map((d) => `${d.documento} (${fechaCorta(d.desde)}–${fechaCorta(d.hasta)})`).join(" · ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <button disabled={!elegidos.size || enviando} onClick={mandar}>
            {enviando ? "Enviando…" : `Enviar ${elegidos.size} ${elegidos.size === 1 ? "recordatorio" : "recordatorios"}`}
          </button>
        </>
      ))}
    </div>
  );
}


/** Responsabilidades (tableros) y obligaciones de la firma: crear, editar, activar y desactivar desde el portal. */

const patchRuta = (ruta, datos) => api(ruta, { method: "PATCH", body: JSON.stringify(datos) });

function Responsabilidades({ setMensaje, alCambiar }) {
  const [d, setD] = useState(null);
  const [abierta, setAbierta] = useState(false);
  const [nuevoTablero, setNuevoTablero] = useState({ nombre: "", color: "#2c6e91" });
  const [nueva, setNueva] = useState({ responsabilidad: "", nombre: "", abreviatura: "", calculo: "DIG", dias_internos: 3, requiere_revision: true });
  const cargar = () => api("/api/tareas/tableros/").then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { if (abierta) cargar(); }, [abierta]); // eslint-disable-line react-hooks/exhaustive-deps
  const hecho = (texto) => (setMensaje({ ok: texto }), cargar(), alCambiar());
  const fallo = (e) => setMensaje({ error: e.message });

  const alternar = (ruta, item, nombre) => {
    if (item.activa) {
      const cerrar = window.confirm(`Desactivar «${nombre}»: deja de asignarse y de generar tareas.\n\n¿Pasar también sus tareas abiertas a «No aplica»? (Aceptar = sí, Cancelar = dejarlas abiertas)`);
      patchRuta(ruta, { activa: false, cerrar_abiertas: cerrar })
        .then((r) => hecho(`«${nombre}» desactivada${r.tareas_no_aplica ? `; ${r.tareas_no_aplica} tareas abiertas quedaron «No aplica»` : ""}.`)).catch(fallo);
    } else {
      patchRuta(ruta, { activa: true }).then(() => hecho(`«${nombre}» activada.`)).catch(fallo);
    }
  };
  return (
    <div className="tarjeta responsabilidades">
      <div className="barra-resp">
        <h4>Responsabilidades y obligaciones</h4>
        <button className="secundario" onClick={() => setAbierta(!abierta)}>{abierta ? "Ocultar" : "Administrar"}</button>
      </div>
      <p className="ayuda">Cree aquí las responsabilidades (tableros) y sus obligaciones, sin importar el control. A cada cliente se le asignan en su ficha
        (Clientes): al asignarle una obligación se le crean las tareas de los periodos vigentes, y al quitársela sus tareas abiertas quedan «No aplica».</p>
      {abierta && d && <>
        {d.tableros.map((t) => (
          <fieldset key={t.id} className={t.activa ? "" : "inactiva"}>
            <legend><i className="punto" style={{ background: t.color }} />{t.nombre}
              <button className="enlace" onClick={() => alternar(`/api/tareas/tableros/${t.id}/`, t, t.nombre)}>{t.activa ? "Desactivar" : "Activar"}</button></legend>
            <table className="tabla-resp"><tbody>
              {t.obligaciones.map((o) => (
                <tr key={o.id} className={o.activa ? "" : "inactiva"}>
                  <td>{o.nombre}{o.abreviatura && <small className="sub"> · {o.abreviatura}</small>}</td>
                  <td><small>{d.calculos.find((c) => c.id === o.calculo)?.nombre}</small></td>
                  <td><small>{o.dias_internos} días antes{o.requiere_revision ? " · con revisión" : ""}</small></td>
                  <td><small>{o.clientes} clientes</small></td>
                  <td><button className="enlace" onClick={() => alternar(`/api/tareas/obligaciones/${o.id}/`, o, o.nombre)}>{o.activa ? "Desactivar" : "Activar"}</button></td>
                </tr>
              ))}
              {t.obligaciones.length === 0 && <tr><td className="sub">Sin obligaciones.</td></tr>}
            </tbody></table>
          </fieldset>
        ))}
        <form className="fila-resp" onSubmit={(e) => (e.preventDefault(), post("/api/tareas/tableros/", nuevoTablero)
          .then(() => (setNuevoTablero({ nombre: "", color: "#2c6e91" }), hecho("Responsabilidad creada."))).catch(fallo))}>
          <b>Nueva responsabilidad</b>
          <input required placeholder="Ej. Medios magnéticos" value={nuevoTablero.nombre} onChange={(e) => setNuevoTablero({ ...nuevoTablero, nombre: e.target.value })} />
          <input type="color" value={nuevoTablero.color} onChange={(e) => setNuevoTablero({ ...nuevoTablero, color: e.target.value })} />
          <button>Crear</button>
        </form>
        <form className="fila-resp" onSubmit={(e) => (e.preventDefault(), post("/api/tareas/obligaciones/", nueva)
          .then(() => (setNueva({ ...nueva, nombre: "", abreviatura: "" }), hecho("Obligación creada. Asígnela a los clientes en su ficha y cargue sus fechas en el calendario."))).catch(fallo))}>
          <b>Nueva obligación</b>
          <select required value={nueva.responsabilidad} onChange={(e) => setNueva({ ...nueva, responsabilidad: e.target.value })}>
            <option value="">Responsabilidad…</option>
            {d.tableros.filter((t) => t.activa).map((t) => <option key={t.id} value={t.id}>{t.nombre}</option>)}
          </select>
          <input required placeholder="Nombre" value={nueva.nombre} onChange={(e) => setNueva({ ...nueva, nombre: e.target.value })} />
          <input placeholder="Abreviatura" maxLength={20} value={nueva.abreviatura} onChange={(e) => setNueva({ ...nueva, abreviatura: e.target.value })} />
          <select value={nueva.calculo} onChange={(e) => setNueva({ ...nueva, calculo: e.target.value })}>
            {d.calculos.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}
          </select>
          <label>Días antes <input type="number" min="0" max="30" value={nueva.dias_internos} onChange={(e) => setNueva({ ...nueva, dias_internos: e.target.value })} /></label>
          <label className="campo-bool"><input type="checkbox" checked={nueva.requiere_revision} onChange={(e) => setNueva({ ...nueva, requiere_revision: e.target.checked })} />Requiere revisión</label>
          <button>Crear</button>
        </form>
      </>}
    </div>
  );
}
