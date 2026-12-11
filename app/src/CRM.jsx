import { useEffect, useState } from "react";
import { api } from "./api";
import "./estilos/crm.css";

/** CRM de Kaizen BG: tablero de prospectos por etapa, seguimiento y embudo. Solo el equipo de Kaizen. */
const ABIERTAS = ["NUE", "CON", "DEM", "PRO", "NEG"];
const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const json = (ruta, metodo, datos) => api(ruta, { method: metodo, body: JSON.stringify(datos), sinEmpresa: true });
const VACIO = { nombre: "", nit: "", contacto: "", cargo: "", telefono: "", correo: "", ciudad: "", sector: "", sistema_actual: "",
  origen: "OTR", modulos: [], empresas: 1, valor_mensual: "", proxima_accion: "", fecha_proxima: "", notas: "" };

export default function CRM() {
  const [lista, setLista] = useState(null);
  const [res, setRes] = useState(null);
  const [q, setQ] = useState("");
  const [abierto, setAbierto] = useState(null);
  const [nuevo, setNuevo] = useState(null);
  const [mensaje, setMensaje] = useState(null);
  const cargar = () => {
    api(`/api/crm/prospectos/?q=${encodeURIComponent(q)}`, { sinEmpresa: true }).then(setLista).catch((e) => setMensaje({ error: e.message }));
    api("/api/crm/resumen/", { sinEmpresa: true }).then(setRes).catch(() => {});
  };
  useEffect(() => { cargar(); }, [q]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!lista || !res) return <p className="centro">Cargando…</p>;
  const etapas = res.etapa_opciones;
  const mover = (p, etapa) => {
    const datos = { etapa };
    if (etapa === "PER") {
      const motivo = window.prompt("¿Por qué se perdió? (precio, se quedó con otro programa, no respondió…)");
      if (!motivo) return;
      datos.motivo_perdida = motivo;
    }
    json(`/api/crm/prospectos/${p.id}/`, "PATCH", datos).then(cargar).catch((e) => setMensaje({ error: e.message }));
  };
  return (
    <section className="crm">
      <div className="fila barra">
        <h2>CRM · Prospectos de Kaizen BG</h2>
        <div className="acciones">
          <input placeholder="Buscar nombre, NIT, contacto…" value={q} onChange={(e) => setQ(e.target.value)} />
          <button onClick={() => setNuevo({ ...VACIO })}>+ Prospecto</button>
        </div>
      </div>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      <div className="kpis">
        <div><small>En el embudo (mensual)</small><b>{pesos(res.abiertos_valor)}</b></div>
        <div className={res.vencidos ? "alerta" : ""}><small>Seguimientos vencidos</small><b>{res.vencidos}</b></div>
        <div><small>Sin próxima acción</small><b>{res.sin_proxima}</b></div>
        <div><small>Conversión 12 meses</small><b>{res.conversion == null ? "—" : `${res.conversion} %`}</b></div>
        <div><small>Ganado 12 meses (mensual)</small><b>{pesos(res.ganado_mensual_12m)}</b></div>
      </div>
      <div className="tablero">
        {etapas.map((e) => {
          const items = lista.filter((p) => p.etapa === e.codigo);
          return (
            <div key={e.codigo} className={`columna c-${e.codigo}`}>
              <h4>{e.nombre} <small>{items.length} · {pesos(items.reduce((s, p) => s + Number(p.valor_mensual || 0), 0))}</small></h4>
              {items.map((p) => (
                <div key={p.id} className={`tarjeta-crm ${p.vencido ? "vencida" : ""}`} onClick={() => setAbierto(p.id)}>
                  <b>{p.nombre}</b>
                  <small>{[p.contacto, p.ciudad, p.sistema_actual && `usa ${p.sistema_actual}`].filter(Boolean).join(" · ")}</small>
                  {p.modulos.length > 0 && <small>{p.modulos.join(" · ")} · {pesos(p.valor_mensual)}</small>}
                  {p.proxima_accion && <small className="proxima">{p.vencido ? "⚠ " : "→ "}{p.proxima_accion}{p.fecha_proxima && ` (${p.fecha_proxima})`}</small>}
                  {ABIERTAS.includes(p.etapa) && (
                    <select value="" onClick={(ev) => ev.stopPropagation()} onChange={(ev) => ev.target.value && mover(p, ev.target.value)}>
                      <option value="">Mover a…</option>
                      {etapas.filter((x) => x.codigo !== p.etapa).map((x) => <option key={x.codigo} value={x.codigo}>{x.nombre}</option>)}
                    </select>
                  )}
                </div>
              ))}
            </div>
          );
        })}
      </div>
      <div className="aprendizaje">
        {res.origenes.length > 0 && <div><h5>¿De dónde llegan los que compran?</h5>
          <ul>{res.origenes.map((o) => <li key={o.origen}>{o.origen}: {o.ganados} ganados, {o.perdidos} perdidos</li>)}</ul></div>}
        {res.modulos_ganados.length > 0 && <div><h5>Módulos que más se venden</h5>
          <ul>{res.modulos_ganados.map((m) => <li key={m.modulo}>{m.modulo}: {m.n}</li>)}</ul></div>}
        {res.motivos_perdida.length > 0 && <div><h5>Por qué se pierden</h5>
          <ul>{res.motivos_perdida.map((m) => <li key={m.motivo_perdida}>{m.motivo_perdida}: {m.n}</li>)}</ul></div>}
      </div>
      {nuevo && <FormProspecto inicial={nuevo} res={res} cerrar={() => setNuevo(null)}
        guardar={(d) => json("/api/crm/prospectos/", "POST", d).then(() => (setNuevo(null), cargar()))} />}
      {abierto && <Detalle id={abierto} res={res} cerrar={() => (setAbierto(null), cargar())} />}
    </section>
  );
}

function FormProspecto({ inicial, res, guardar, cerrar }) {
  const [d, setD] = useState(inicial);
  const [error, setError] = useState(null);
  const c = (k) => (e) => setD({ ...d, [k]: e.target.value });
  const enviar = (e) => {
    e.preventDefault();
    guardar({ ...d, valor_mensual: d.valor_mensual || 0, fecha_proxima: d.fecha_proxima || null }).catch((x) => setError(x.message));
  };
  const modulo = (codigo) => setD({ ...d, modulos: d.modulos.includes(codigo) ? d.modulos.filter((m) => m !== codigo) : [...d.modulos, codigo] });
  return (
    <div className="modal"><form className="tarjeta" onSubmit={enviar}>
      <h3>{d.id ? "Editar prospecto" : "Nuevo prospecto"}</h3>
      {error && <p className="error">{error}</p>}
      <div className="rejilla">
        <label>Empresa o negocio <input value={d.nombre} onChange={c("nombre")} required /></label>
        <label>NIT <input value={d.nit} onChange={c("nit")} /></label>
        <label>Contacto <input value={d.contacto} onChange={c("contacto")} /></label>
        <label>Cargo <input value={d.cargo} onChange={c("cargo")} /></label>
        <label>Teléfono / WhatsApp <input value={d.telefono} onChange={c("telefono")} /></label>
        <label>Correo <input type="email" value={d.correo} onChange={c("correo")} /></label>
        <label>Ciudad <input value={d.ciudad} onChange={c("ciudad")} /></label>
        <label>Sector <input value={d.sector} onChange={c("sector")} placeholder="Restaurante, tienda…" /></label>
        <label>Programa que usa hoy <input value={d.sistema_actual} onChange={c("sistema_actual")} placeholder="Programa contable o POS que usa hoy" /></label>
        <label>¿Cómo llegó? <select value={d.origen} onChange={c("origen")}>{res.origen_opciones.map((o) => <option key={o.codigo} value={o.codigo}>{o.nombre}</option>)}</select></label>
        <label>Empresas o puntos <input type="number" min="1" value={d.empresas} onChange={c("empresas")} /></label>
        <label>Valor mensual estimado <input type="number" min="0" value={d.valor_mensual} onChange={c("valor_mensual")} /></label>
        <label>Próxima acción <input value={d.proxima_accion} onChange={c("proxima_accion")} placeholder="Llamar, enviar demo…" /></label>
        <label>Fecha <input type="date" value={d.fecha_proxima || ""} onChange={c("fecha_proxima")} /></label>
      </div>
      <fieldset className="modulos-crm"><legend>Módulos que le interesan</legend>
        {res.catalogo.map((m) => <label key={m.codigo}><input type="checkbox" checked={d.modulos.includes(m.codigo)} onChange={() => modulo(m.codigo)} /> {m.nombre}</label>)}
      </fieldset>
      <label>Notas <textarea value={d.notas} onChange={c("notas")} /></label>
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button><button>Guardar</button></div>
    </form></div>
  );
}

function Detalle({ id, res, cerrar }) {
  const [p, setP] = useState(null);
  const [editar, setEditar] = useState(false);
  const [act, setAct] = useState({ tipo: "LLA", texto: "", proxima_accion: "", fecha_proxima: "" });
  const [error, setError] = useState(null);
  const ruta = `/api/crm/prospectos/${id}/`;
  const cargar = () => api(ruta, { sinEmpresa: true }).then(setP).catch((e) => setError(e.message));
  useEffect(() => { cargar(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!p) return null;
  if (editar) return <FormProspecto inicial={{ ...p, fecha_proxima: p.fecha_proxima || "" }} res={res} cerrar={() => setEditar(false)}
    guardar={(d) => json(ruta, "PATCH", d).then(() => (setEditar(false), cargar()))} />;
  const registrar = (e) => {
    e.preventDefault();
    const datos = { tipo: act.tipo, texto: act.texto, ...(act.proxima_accion ? { proxima_accion: act.proxima_accion } : {}),
      ...(act.fecha_proxima ? { fecha_proxima: act.fecha_proxima } : {}) };
    json(`${ruta}actividad/`, "POST", datos).then(() => (setAct({ tipo: "LLA", texto: "", proxima_accion: "", fecha_proxima: "" }), cargar()))
      .catch((x) => setError(x.message));
  };
  const wa = p.telefono && `https://wa.me/57${p.telefono.replace(/\D/g, "").replace(/^57/, "")}`;
  return (
    <div className="modal" onClick={cerrar}><div className="tarjeta detalle-crm" onClick={(e) => e.stopPropagation()}>
      <div className="fila barra"><h3>{p.nombre} <small>{p.etapa_nombre}</small></h3>
        <div className="acciones"><button className="secundario" onClick={() => setEditar(true)}>Editar</button><button className="secundario" onClick={cerrar}>Cerrar</button></div></div>
      {error && <p className="error">{error}</p>}
      <p>{[p.contacto && `${p.contacto}${p.cargo ? ` (${p.cargo})` : ""}`, p.telefono, p.correo, p.ciudad].filter(Boolean).join(" · ")}
        {wa && <> · <a href={wa} target="_blank" rel="noreferrer">Escribir por WhatsApp</a></>}</p>
      <p className="sub">{p.origen_nombre} · {p.sector || "sector sin definir"} · usa {p.sistema_actual || "—"} · {p.empresas} empresa(s) ·
        {" "}{p.modulos.join(", ") || "sin módulos"} · {pesos(p.valor_mensual)}/mes · responsable {p.responsable_nombre || "—"}</p>
      {p.empresa_nombre && <p className="aviso-ok">Cliente: {p.empresa_nombre}</p>}
      {p.motivo_perdida && <p className="error">Perdido: {p.motivo_perdida}</p>}
      {p.notas && <p>{p.notas}</p>}
      <form className="rejilla" onSubmit={registrar}>
        <label>Qué pasó <select value={act.tipo} onChange={(e) => setAct({ ...act, tipo: e.target.value })}>
          <option value="LLA">Llamada</option><option value="WA">WhatsApp</option><option value="COR">Correo</option>
          <option value="REU">Reunión</option><option value="DEM">Demostración</option><option value="NOT">Nota</option></select></label>
        <label className="ancho">Detalle <input value={act.texto} onChange={(e) => setAct({ ...act, texto: e.target.value })} required /></label>
        <label>Próxima acción <input value={act.proxima_accion} onChange={(e) => setAct({ ...act, proxima_accion: e.target.value })} /></label>
        <label>Fecha <input type="date" value={act.fecha_proxima} onChange={(e) => setAct({ ...act, fecha_proxima: e.target.value })} /></label>
        <div className="acciones"><button>Registrar</button></div>
      </form>
      <ul className="historial">{p.actividades.map((a) => (
        <li key={a.id}><small>{new Date(a.fecha).toLocaleString("es-CO")} · {a.tipo_nombre} · {a.usuario}</small><br />{a.texto}</li>
      ))}</ul>
    </div></div>
  );
}
