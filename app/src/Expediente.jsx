import { useEffect, useState } from "react";
import { api, descargar } from "./api";
import { fechaLocal } from "./fechas";

const fecha = (v) => (v ? new Date(v.length <= 10 ? `${v}T00:00:00` : v).toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }) : "—");
const corta = (v) => (v ? new Date(`${String(v).slice(0, 10)}T00:00:00`).toLocaleDateString("es-CO", { day: "numeric", month: "short" }) : "—");
const TIPOS = [["REU", "Reunión"], ["LLA", "Llamada"], ["WA", "WhatsApp"], ["COR", "Correo"], ["ENT", "Entrega de información"], ["NOV", "Novedad"], ["NOT", "Nota"]];
const SUBCARPETAS = ["01 Legal", "02 Tributario", "03 Estados financieros", "04 Informes mensuales", "05 Laboral", "07 Gestión del cliente"];

const GENERAL = [["empresa", "Nombre de la empresa"], ["nit", "NIT"], ["actividad", "Actividad económica"], ["representante_legal", "Representante legal"],
  ["contacto", "Persona de contacto"], ["cargo_contacto", "Cargo"], ["celular", "Celular"], ["correo", "Correo electrónico"], ["direccion", "Dirección"]];
const TABLAS = {
  responsables: { titulo: "Responsables", cols: [["cargo", "Cargo"], ["nombre", "Nombre"], ["funcion", "Función"]] },
  documentos: { titulo: "Documentos que entrega el cliente", cols: [["documento", "Documento"], ["frecuencia", "Frecuencia"], ["responsable", "Responsable"], ["medio", "Medio de entrega"]] },
  fechas: { titulo: "Fechas importantes", cols: [["actividad", "Actividad"], ["fecha", "Fecha"]] },
  accesos: { titulo: "Accesos (las claves están en Bitwarden)", cols: [["plataforma", "Plataforma"], ["usuario", "Usuario"], ["responsable", "Responsable"]] },
  indicadores: { titulo: "Indicadores", cols: [["indicador", "Indicador"], ["meta", "Meta"]] },
  cambios: { titulo: "Control de cambios", cols: [["version", "Versión"], ["fecha", "Fecha"], ["descripcion", "Descripción"], ["responsable", "Responsable"]] },
};
const VACIO = { general: {}, cabecera: {}, software: "", periodicidad: "", responsables: [], documentos: [], procedimientos: [], particularidades: [],
  fechas: [], accesos: [], observaciones: [], indicadores: [], cambios: [] };

function Tabla({ filas, cols, editar, cambiar }) {
  const fila = (i, c, v) => cambiar(filas.map((f, j) => (j === i ? { ...f, [c]: v } : f)));
  return (
    <table className="tabla-manual">
      <thead><tr>{cols.map(([, n]) => <th key={n}>{n}</th>)}{editar && <th />}</tr></thead>
      <tbody>
        {filas.map((f, i) => (
          <tr key={i}>
            {cols.map(([c]) => <td key={c}>{editar ? <input value={f[c] || ""} onChange={(e) => fila(i, c, e.target.value)} /> : f[c]}</td>)}
            {editar && <td><button type="button" className="enlace" onClick={() => cambiar(filas.filter((_, j) => j !== i))}>Quitar</button></td>}
          </tr>
        ))}
        {filas.length === 0 && <tr><td colSpan={cols.length + 1} className="sub">Sin registros.</td></tr>}
      </tbody>
      {editar && <tfoot><tr><td colSpan={cols.length + 1}><button type="button" className="enlace" onClick={() => cambiar([...filas, {}])}>+ Agregar fila</button></td></tr></tfoot>}
    </table>
  );
}

function Lista({ items, editar, cambiar }) {
  if (!editar) return items.length ? <ul>{items.map((t, i) => <li key={i}>{t}</li>)}</ul> : <p className="sub">Sin registros.</p>;
  return <textarea rows={Math.max(3, items.length + 1)} value={items.join("\n")} onChange={(e) => cambiar(e.target.value.split("\n"))} placeholder="Una por línea" />;
}

export function ManualOperativo({ id, setMensaje }) {
  const [d, setD] = useState(null);
  const [m, setM] = useState(null);
  const [editar, setEditar] = useState(false);
  const [avisos, setAvisos] = useState([]);
  const [ocupado, setOcupado] = useState(false);

  const cargar = () => api(`/api/tareas/clientes/${id}/manual/`).then((r) => { setD(r); setM({ ...VACIO, ...(r.manual || {}) }); }).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, [id]);
  if (!d || !m) return <p className="sub">Cargando…</p>;
  const vacio = !d.actualizado;
  const pon = (k) => (v) => setM({ ...m, [k]: v });

  async function importar(e) {
    const archivo = e.target.files[0];
    e.target.value = "";
    if (!archivo) return;
    if (!vacio && !window.confirm("Se reemplaza el manual actual por el del Word. ¿Continuar?")) return;
    const fd = new FormData();
    fd.append("archivo", archivo);
    fd.append("registrar", "1");
    setOcupado(true);
    try {
      const r = await api(`/api/tareas/clientes/${id}/manual/importar/`, { method: "POST", body: fd });
      setAvisos(r.avisos || []);
      setMensaje({ ok: "Manual operativo importado." });
      await cargar();
    } catch (err) {
      setMensaje({ error: err.message });
    } finally {
      setOcupado(false);
    }
  }
  async function guardar() {
    setOcupado(true);
    try {
      const limpio = { ...m, particularidades: m.particularidades.filter(Boolean), observaciones: m.observaciones.filter(Boolean) };
      await api(`/api/tareas/clientes/${id}/manual/`, { method: "PUT", body: JSON.stringify({ manual: limpio }) });
      setEditar(false);
      setMensaje({ ok: "Manual guardado." });
      await cargar();
    } catch (err) {
      setMensaje({ error: err.message });
    } finally {
      setOcupado(false);
    }
  }
  const procedimiento = (i, v) => pon("procedimientos")(m.procedimientos.map((p, j) => (j === i ? v : p)));

  return (
    <div className="manual-operativo">
      <div className="acciones-manual no-imprimir">
        <label className="boton secundario">{ocupado ? "Leyendo…" : "Importar manual (.docx)"}
          <input type="file" accept=".docx" hidden disabled={ocupado} onChange={importar} />
        </label>
        {!editar && <button type="button" onClick={() => setEditar(true)}>{vacio ? "Escribirlo aquí" : "Editar"}</button>}
        {editar && <><button type="button" disabled={ocupado} onClick={guardar}>Guardar manual</button>
          <button type="button" className="secundario" onClick={() => { setEditar(false); cargar(); }}>Cancelar</button></>}
        {!vacio && !editar && <button type="button" className="secundario" onClick={() => window.print()}>Imprimir / PDF</button>}
      </div>
      {avisos.map((a) => <p key={a} className="aviso">{a}</p>)}
      <p className="ayuda">Las contraseñas no se guardan aquí: de cada acceso quedan la plataforma, el usuario y el responsable. La clave va en el gestor de contraseñas de la firma.</p>
      {vacio && !editar ? <p className="sub">Este cliente aún no tiene manual. Importe el Word de su carpeta «07 Gestión del cliente» o escríbalo aquí.</p> : (
        <>
          <p className="sub">
            {["codigo", "version", "fecha", "elaboro", "reviso", "aprobo"].map((k) => m.cabecera[k] && `${{ codigo: "Código", version: "Versión", fecha: "Fecha", elaboro: "Elaboró", reviso: "Revisó", aprobo: "Aprobó" }[k]}: ${m.cabecera[k]}`).filter(Boolean).join(" · ")}
            {d.actualizado && ` · actualizado ${fecha(d.actualizado)}`}
          </p>
          <h4>Información general</h4>
          <dl className="datos-manual">
            {GENERAL.map(([k, n]) => (
              <div key={k}><dt>{n}</dt><dd>{editar ? <input value={m.general[k] || ""} onChange={(e) => pon("general")({ ...m.general, [k]: e.target.value })} /> : m.general[k] || "—"}</dd></div>
            ))}
            <div><dt>Software contable</dt><dd>{editar ? <input value={m.software} onChange={(e) => pon("software")(e.target.value)} /> : m.software || "—"}</dd></div>
            <div><dt>Entrega de información</dt><dd>{editar ? <input value={m.periodicidad} onChange={(e) => pon("periodicidad")(e.target.value)} /> : m.periodicidad || "—"}</dd></div>
          </dl>
          {["responsables", "documentos"].map((k) => <section key={k}><h4>{TABLAS[k].titulo}</h4><Tabla filas={m[k]} cols={TABLAS[k].cols} editar={editar} cambiar={pon(k)} /></section>)}
          <h4>Procedimientos</h4>
          {m.procedimientos.map((p, i) => (
            <details key={i} open={editar}>
              <summary>{editar ? <input value={p.nombre} onChange={(e) => procedimiento(i, { ...p, nombre: e.target.value })} /> : p.nombre} <small className="sub">({p.pasos.length} pasos)</small></summary>
              <Tabla filas={p.pasos} cols={[["paso", "Paso"], ["actividad", "Actividad"], ["responsable", "Responsable"], ["evidencia", "Evidencia"]]} editar={editar}
                cambiar={(pasos) => procedimiento(i, { ...p, pasos })} />
              {editar && <button type="button" className="enlace" onClick={() => pon("procedimientos")(m.procedimientos.filter((_, j) => j !== i))}>Quitar procedimiento</button>}
            </details>
          ))}
          {editar && <button type="button" className="enlace" onClick={() => pon("procedimientos")([...m.procedimientos, { nombre: "Nuevo procedimiento", pasos: [] }])}>+ Agregar procedimiento</button>}
          <h4>Particularidades del cliente</h4>
          <Lista items={m.particularidades} editar={editar} cambiar={pon("particularidades")} />
          {["fechas", "accesos"].map((k) => <section key={k}><h4>{TABLAS[k].titulo}</h4><Tabla filas={m[k]} cols={TABLAS[k].cols} editar={editar} cambiar={pon(k)} /></section>)}
          <h4>Observaciones importantes</h4>
          <Lista items={m.observaciones} editar={editar} cambiar={pon("observaciones")} />
          {["indicadores", "cambios"].map((k) => <section key={k}><h4>{TABLAS[k].titulo}</h4><Tabla filas={m[k]} cols={TABLAS[k].cols} editar={editar} cambiar={pon(k)} /></section>)}
        </>
      )}
    </div>
  );
}

export function Seguimiento({ id, integrantes, setMensaje }) {
  const [items, setItems] = useState(null);
  const [form, setForm] = useState({ tipo: "REU", texto: "", compromiso: "", fecha_compromiso: "", responsable: "" });
  const [guardando, setGuardando] = useState(false);
  const cargar = () => api(`/api/tareas/clientes/${id}/seguimiento/`).then(setItems).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, [id]);
  const cambia = (c) => (e) => setForm({ ...form, [c]: e.target.value });

  async function agregar(e) {
    e.preventDefault();
    setGuardando(true);
    try {
      await api(`/api/tareas/clientes/${id}/seguimiento/`, { method: "POST", body: JSON.stringify({ ...form, responsable: form.responsable || null, fecha_compromiso: form.fecha_compromiso || null }) });
      setForm({ ...form, texto: "", compromiso: "", fecha_compromiso: "" });
      cargar();
    } catch (err) {
      setMensaje({ error: err.message });
    } finally {
      setGuardando(false);
    }
  }
  async function cumplir(s) {
    try {
      await api(`/api/tareas/seguimiento/${s.id}/`, { method: "PATCH", body: JSON.stringify({ cumplido: !s.cumplido }) });
      cargar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  const pendientes = (items || []).filter((s) => s.compromiso && !s.cumplido);

  return (
    <div className="seguimiento-cliente">
      <form onSubmit={agregar} className="formulario-ficha">
        <div className="dos">
          <label>Tipo<select value={form.tipo} onChange={cambia("tipo")}>{TIPOS.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></label>
          <label>Responsable del compromiso
            <select value={form.responsable} onChange={cambia("responsable")}>
              <option value="">—</option>{integrantes.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
            </select>
          </label>
        </div>
        <label>Qué pasó<textarea rows={3} required value={form.texto} onChange={cambia("texto")} placeholder="Ej.: reunión de cierre de noviembre; el cliente enviará extractos…" /></label>
        <div className="dos">
          <label>Compromiso<input value={form.compromiso} onChange={cambia("compromiso")} maxLength={300} /></label>
          <label>Para cuándo<input type="date" value={form.fecha_compromiso} onChange={cambia("fecha_compromiso")} /></label>
        </div>
        <button disabled={guardando}>{guardando ? "Guardando…" : "Registrar"}</button>
      </form>
      {pendientes.length > 0 && <p className="sub">{pendientes.length} compromisos pendientes{pendientes.some((s) => s.vencido) ? `, ${pendientes.filter((s) => s.vencido).length} vencidos` : ""}.</p>}
      {items === null ? <p className="sub">Cargando…</p> : items.length === 0 ? <p className="sub">Sin seguimientos registrados.</p> : (
        <ul className="bitacora">
          {items.map((s) => (
            <li key={s.id} className={s.vencido ? "rojo" : ""}>
              <small className="sub">{fecha(s.creado)} · {s.tipo_nombre}{s.usuario ? ` · ${s.usuario}` : ""}</small>
              <p>{s.texto}</p>
              {s.compromiso && (
                <label className="campo-bool">
                  <input type="checkbox" checked={s.cumplido} onChange={() => cumplir(s)} />
                  <span className={s.cumplido ? "tachado" : ""}>{s.compromiso}{s.fecha_compromiso ? ` — ${fecha(s.fecha_compromiso)}` : ""}{s.responsable ? ` · ${s.responsable.nombre}` : ""}</span>
                  {s.vencido && <b> Vencido</b>}
                </label>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Carpeta({ url, boveda }) {
  return (
    <div>
      {url ? (
        <>
          <p><a href={url} target="_blank" rel="noreferrer">Abrir la carpeta del cliente en Drive ↗</a></p>
          <p className="ayuda">Estructura de la carpeta: {SUBCARPETAS.join(" · ")}. Los soportes (RUT, declaraciones, estados financieros, nómina) siguen en Drive; aquí se lleva la gestión.</p>
        </>
      ) : <p className="sub">Sin carpeta vinculada. Pegue el enlace de la carpeta de Drive del cliente en la pestaña Ficha (Contacto).</p>}
      {boveda !== null && boveda !== undefined && (
        <>
          <h4>🔐 Claves del cliente</h4>
          {boveda ? <p><a href={boveda} target="_blank" rel="noreferrer">Abrir sus claves en Bitwarden ↗</a> <small className="sub">(pide su clave maestra)</small></p>
            : <p className="sub">Sin enlace. Cree la carpeta del cliente en Bitwarden y pegue su enlace en la pestaña Ficha.</p>}
        </>
      )}
    </div>
  );
}

export function RutinaMes({ id, setMensaje }) {
  const [periodo, setPeriodo] = useState(fechaLocal().slice(0, 7));
  const [d, setD] = useState(null);
  const [soportes, setSoportes] = useState([]);
  const cargar = (p = periodo) => {
    api(`/api/tareas/clientes/${id}/rutina/?periodo=${p}`).then(setD).catch((e) => setMensaje({ error: e.message }));
    api(`/api/tareas/clientes/${id}/soportes/`).then(setSoportes).catch(() => {});
  };
  async function revisar(s, recibido) {
    try {
      await api(`/api/tareas/soportes/${s.id}/`, { method: "PATCH", body: JSON.stringify({ revisado: true, marcar_recibido: recibido }) });
      cargar();
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }
  useEffect(() => { cargar(); }, [id, periodo]);

  async function marcar(ruta, campo, valor) {
    try {
      await api(ruta, { method: "PATCH", body: JSON.stringify({ [campo]: valor }) });
      cargar();
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }
  async function regenerar() {
    try {
      setD(await api(`/api/tareas/clientes/${id}/rutina/`, { method: "POST", body: JSON.stringify({ periodo }) }));
      setMensaje({ ok: "Rutina alineada con el manual actual (lo ya hecho se conserva)." });
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }
  if (!d) return <p className="sub">Cargando…</p>;
  const grupos = d.pasos.reduce((g, p) => ((g[p.procedimiento] ||= []).push(p), g), {});

  return (
    <div className="rutina-mes">
      <div className="acciones-manual">
        <label>Mes <input type="month" value={periodo} onChange={(e) => setPeriodo(e.target.value)} /></label>
        {d.tiene_manual && <button type="button" className="secundario" onClick={regenerar}>Actualizar desde el manual</button>}
      </div>
      {!d.tiene_manual ? <p className="sub">Primero importe o escriba el manual operativo del cliente: de sus procedimientos sale la rutina del mes y de sus documentos, los recordatorios.</p> : (
        <>
          <h4>Rutina del mes {d.avance.total > 0 && <small className="sub">— {d.avance.hechos} de {d.avance.total} ({d.avance.porcentaje}%)</small>}</h4>
          {d.avance.total > 0 && <div className="barra-avance"><i style={{ width: `${d.avance.porcentaje}%` }} /></div>}
          {Object.entries(grupos).map(([proc, pasos]) => (
            <details key={proc} open={pasos.some((p) => !p.hecho)}>
              <summary>{proc} <small className="sub">({pasos.filter((p) => p.hecho).length}/{pasos.length})</small></summary>
              {pasos.map((p) => (
                <label key={p.id} className="campo-bool paso-rutina">
                  <input type="checkbox" checked={p.hecho} onChange={() => marcar(`/api/tareas/rutina/${p.id}/`, "hecho", !p.hecho)} />
                  <span className={p.hecho ? "tachado" : ""}>{p.actividad}</span>
                  <small className="sub">{[p.responsable, p.evidencia && `evidencia: ${p.evidencia}`, p.hecho && p.hecho_por && `✓ ${p.hecho_por}`].filter(Boolean).join(" · ")}</small>
                </label>
              ))}
            </details>
          ))}
          {d.avance.total === 0 && <p className="sub">El manual no tiene procedimientos con pasos.</p>}

          <h4>Información que entrega el cliente</h4>
          <p className="ayuda">Marque «Recibido» cuando llegue. Lo atrasado se le recuerda al cliente por correo (hasta 3 veces, cada 3 días).</p>
          {d.entregas.length === 0 ? <p className="sub">Sin documentos periódicos en el manual.</p> : (
            <table className="tabla-manual">
              <thead><tr><th>Recibido</th><th>Documento</th><th>Periodo</th><th>Medio</th><th>Recordatorios</th></tr></thead>
              <tbody>
                {d.entregas.map((x) => (
                  <tr key={x.id} className={x.atrasado ? "rojo" : ""}>
                    <td><input type="checkbox" checked={x.recibido} onChange={() => marcar(`/api/tareas/entregas/${x.id}/`, "recibido", !x.recibido)} /></td>
                    <td>{x.documento} <small className="sub">{x.frecuencia}</small></td>
                    <td className="sin-salto">{x.desde === x.hasta ? corta(x.desde) : `${corta(x.desde)} – ${corta(x.hasta)}`}{x.atrasado && <b> Atrasado</b>}</td>
                    <td>{x.medio}</td>
                    <td>{x.avisos || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {soportes.length > 0 && (
            <>
              <h4>Archivos que subió el cliente {soportes.some((s) => !s.revisado) && <span className="contador alerta-roja">{soportes.filter((s) => !s.revisado).length} por revisar</span>}</h4>
              <table className="tabla-manual">
                <tbody>
                  {soportes.slice(0, 40).map((s) => {
                    const entrega = d.entregas.find((x) => x.id === s.entrega);
                    return (
                      <tr key={s.id}>
                        <td><button type="button" className="enlace" onClick={() => descargar(`/api/portal/soportes/${s.id}/archivo/`, s.nombre).catch((e) => setMensaje({ error: e.message }))}>{s.nombre}</button>
                          <br /><small className="sub">{entrega ? entrega.documento : s.descripcion || "Otros soportes"} · {fecha(s.creado)}{s.subido_por ? ` · ${s.subido_por}` : ""}</small></td>
                        <td>{s.revisado ? "✔ Revisado" : (
                          <>
                            <button type="button" className="secundario" onClick={() => revisar(s, false)}>Revisado</button>
                            {s.entrega && <button type="button" onClick={() => revisar(s, true)}>Revisado y recibido</button>}
                          </>
                        )}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </>
          )}
          {d.documentos_sin_frecuencia.length > 0 && <p className="sub">Sin recordatorio automático (frecuencia ocasional u otra): {d.documentos_sin_frecuencia.join(", ")}.</p>}
        </>
      )}
    </div>
  );
}

function mesAnterior() {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return fechaLocal(d).slice(0, 7);
}

export function InformeMensual({ id, administra, setMensaje }) {
  const [periodo, setPeriodo] = useState(mesAnterior());
  const [d, setD] = useState(null);
  const [obs, setObs] = useState("");
  const [historial, setHistorial] = useState([]);
  const [ocupado, setOcupado] = useState(false);
  const llenar = (r) => { setD(r); setObs(r.observaciones || ""); };
  const cargar = () => {
    api(`/api/tareas/clientes/${id}/informe/?periodo=${periodo}`).then(llenar).catch((e) => setMensaje({ error: e.message }));
    api(`/api/tareas/clientes/${id}/informes/`).then(setHistorial).catch(() => {});
  };
  useEffect(() => { cargar(); }, [id, periodo]);

  async function accion(a, confirmar) {
    if (confirmar && !window.confirm(confirmar)) return;
    setOcupado(true);
    try {
      const r = await api(`/api/tareas/clientes/${id}/informe/`, { method: "POST", body: JSON.stringify({ periodo, observaciones: obs, accion: a }) });
      llenar(r);
      setMensaje({ ok: { guardar: "Comentarios guardados.", emitir: "Informe emitido: quedó congelado.", enviar: `Informe enviado a ${r.enviado_a}.`, reabrir: "Informe reabierto como borrador." }[a] });
      api(`/api/tareas/clientes/${id}/informes/`).then(setHistorial).catch(() => {});
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setOcupado(false);
    }
  }
  function imprimir() {
    const w = window.open("", "_blank");
    w.document.write(`<html><head><title>Informe ${d.datos.cliente} ${d.periodo}</title></head><body>${d.html}</body></html>`);
    w.document.close();
    w.focus();
    w.print();
  }
  if (!d) return <p className="sub">Cargando…</p>;
  const emitido = d.estado === "EMI";

  return (
    <div className="informe-mensual">
      <div className="acciones-manual">
        <label>Mes <input type="month" value={periodo} onChange={(e) => setPeriodo(e.target.value)} /></label>
        <span className={`etiqueta ${emitido ? "verde" : ""}`}>{emitido ? `Emitido ${fecha(d.emitido_en)}` : "Borrador"}</span>
        {d.enviado_en && <small className="sub">Enviado a {d.enviado_a} el {fecha(d.enviado_en)}</small>}
      </div>
      {!emitido && (
        <label>Comentarios para el cliente (van al inicio del informe)
          <textarea rows={4} value={obs} onChange={(e) => setObs(e.target.value)} placeholder="Ej.: las ventas subieron 12 %; recuerde enviar los extractos antes del 5…" />
        </label>
      )}
      <div className="acciones-manual">
        {!emitido && <button type="button" className="secundario" disabled={ocupado} onClick={() => accion("guardar")}>Guardar comentarios</button>}
        {!emitido && <button type="button" disabled={ocupado} onClick={() => accion("emitir", "Al emitirlo, el informe queda congelado con las cifras de hoy. ¿Emitir?")}>Emitir</button>}
        <button type="button" disabled={ocupado} onClick={() => accion("enviar", emitido ? `¿Enviar el informe al correo del cliente?` : "Se emite (queda congelado) y se envía al correo del cliente. ¿Continuar?")}>
          {d.enviado_en ? "Reenviar al cliente" : "Enviar al cliente"}
        </button>
        <button type="button" className="secundario" onClick={imprimir}>Imprimir / PDF</button>
        {emitido && administra && <button type="button" className="secundario" disabled={ocupado} onClick={() => accion("reabrir", "Vuelve a borrador y se recalcula con las cifras actuales. ¿Reabrir?")}>Reabrir</button>}
      </div>
      {!d.datos.contable && <p className="ayuda">Este cliente no lleva la contabilidad en la plataforma: el informe trae impuestos, información recibida y compromisos. Los estados financieros adjúntelos desde su programa contable.</p>}
      <div className="vista-informe" dangerouslySetInnerHTML={{ __html: d.html }} />
      {historial.length > 0 && (
        <>
          <h4>Informes anteriores</h4>
          <ul className="historial-informes">
            {historial.map((h) => (
              <li key={h.id}><button type="button" className="enlace" onClick={() => setPeriodo(h.periodo)}>{h.periodo}</button> · {h.estado}{h.enviado_en ? ` · enviado ${fecha(h.enviado_en)}` : ""}</li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
