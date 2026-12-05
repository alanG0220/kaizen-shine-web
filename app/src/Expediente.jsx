import { useEffect, useState } from "react";
import { api } from "./api";

const fecha = (v) => (v ? new Date(v.length <= 10 ? `${v}T00:00:00` : v).toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }) : "—");
const TIPOS = [["REU", "Reunión"], ["LLA", "Llamada"], ["WA", "WhatsApp"], ["COR", "Correo"], ["ENT", "Entrega de información"], ["NOV", "Novedad"], ["NOT", "Nota"]];
const SUBCARPETAS = ["01 Legal", "02 Tributario", "03 Estados financieros", "04 Informes mensuales", "05 Laboral", "07 Gestión del cliente"];

const GENERAL = [["empresa", "Nombre de la empresa"], ["nit", "NIT"], ["actividad", "Actividad económica"], ["representante_legal", "Representante legal"],
  ["contacto", "Persona de contacto"], ["cargo_contacto", "Cargo"], ["celular", "Celular"], ["correo", "Correo electrónico"], ["direccion", "Dirección"]];
const TABLAS = {
  responsables: { titulo: "Responsables", cols: [["cargo", "Cargo"], ["nombre", "Nombre"], ["funcion", "Función"]] },
  documentos: { titulo: "Documentos que entrega el cliente", cols: [["documento", "Documento"], ["frecuencia", "Frecuencia"], ["responsable", "Responsable"], ["medio", "Medio de entrega"]] },
  fechas: { titulo: "Fechas importantes", cols: [["actividad", "Actividad"], ["fecha", "Fecha"]] },
  accesos: { titulo: "Accesos (sin contraseñas)", cols: [["plataforma", "Plataforma"], ["usuario", "Usuario"], ["responsable", "Responsable"]] },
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

export function Carpeta({ url }) {
  if (!url) return <p className="sub">Sin carpeta vinculada. Pegue el enlace de la carpeta de Drive del cliente en la pestaña Ficha (Contacto).</p>;
  return (
    <div>
      <p><a href={url} target="_blank" rel="noreferrer">Abrir la carpeta del cliente en Drive ↗</a></p>
      <p className="ayuda">Estructura de la carpeta: {SUBCARPETAS.join(" · ")}. Los soportes (RUT, declaraciones, estados financieros, nómina) siguen en Drive; aquí se lleva la gestión.</p>
    </div>
  );
}
