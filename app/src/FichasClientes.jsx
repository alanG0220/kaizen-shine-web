import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { Avatar } from "./Tareas";
import { Carpeta, InformeMensual, ManualOperativo, RutinaMes, Seguimiento } from "./Expediente";

const pesos = (v) => (v == null || v === "" ? "—" : Number(v).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 }));
const fechaCorta = (v) => (v ? new Date(`${v}T00:00:00`).toLocaleDateString("es-CO", { day: "2-digit", month: "short" }) : "—");

function Persona({ persona }) {
  if (!persona) return <span className="sub">—</span>;
  return <span className="persona-ficha"><Avatar persona={persona} pequeno />{persona.nombre}</span>;
}

/** Fichas de clientes: analista, revisor, obligaciones, correo de avisos y datos del servicio. */
export default function FichasClientes({ resumen, setMensaje, alCambiar }) {
  const [datos, setDatos] = useState(null);
  const [buscar, setBuscar] = useState("");
  const [filtro, setFiltro] = useState("activos");
  const [abierta, setAbierta] = useState(null);
  const [recarga, setRecarga] = useState(0);

  useEffect(() => {
    api("/api/tareas/clientes/").then(setDatos).catch((e) => setMensaje({ error: e.message }));
  }, [recarga]);

  const nombres = useMemo(() => {
    const m = {};
    for (const b of resumen.tableros) for (const o of b.obligaciones) m[o.id] = o.nombre;
    return m;
  }, [resumen]);

  if (!datos) return <p className="vacio">Cargando clientes…</p>;
  const b = buscar.trim().toLowerCase();
  const clientes = datos.clientes.filter((c) =>
    (filtro === "todos" || (filtro === "activos" ? c.activa : filtro === "sin-correo" ? c.activa && !c.correo_avisos : c.activa && !c.analista))
    && (!b || c.cliente.toLowerCase().includes(b) || c.nit.startsWith(b)));
  const cuenta = (f) => datos.clientes.filter((c) => c.activa && f(c)).length;
  async function vincularCarpetas(e) {
    const archivo = e.target.files[0];
    e.target.value = "";
    if (!archivo) return;
    const fd = new FormData();
    fd.append("archivo", archivo);
    try {
      const r = await api("/api/tareas/clientes/carpetas/", { method: "POST", body: fd });
      setMensaje({ ok: `Carpetas vinculadas: ${r.vinculadas.length}.${r.sin_cliente.length ? ` Sin cliente en la plataforma: ${r.sin_cliente.join(", ")}.` : ""}` });
      setRecarga((n) => n + 1);
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }

  return (
    <div className="fichas-layout">
      <div className="clientes-ficha">
        <div className="barra-tablero">
          <input className="buscar" value={buscar} onChange={(e) => setBuscar(e.target.value)} placeholder="🔍 Buscar cliente o NIT" />
          <div className="vistas">
            {[["activos", "Activos"], ["sin-correo", `Sin correo (${cuenta((c) => !c.correo_avisos)})`],
              ["sin-analista", `Sin analista (${cuenta((c) => !c.analista)})`], ["todos", "Todos"]].map(([id, nombre]) => (
              <button key={id} className={filtro === id ? "activa" : ""} onClick={() => setFiltro(id)}>{nombre}</button>
            ))}
          </div>
          {datos.administra && (
            <label className="boton secundario" title="Excel con dos columnas: nombre de la carpeta («CLIENTE SAS - NIT») y enlace de Drive">
              Vincular carpetas de Drive (Excel)<input type="file" accept=".xlsx" hidden onChange={vincularCarpetas} />
            </label>
          )}
        </div>
        <div className="desliza">
          <table className="tabla-fichas">
            <thead>
              <tr>
                <th>Cliente</th><th>Analista</th><th>Revisor</th><th>Obligaciones</th><th>Correo para avisos</th>
                <th>Abiertas</th>{datos.administra && <th>Honorario</th>}
              </tr>
            </thead>
            <tbody>
              {clientes.map((c) => (
                <tr key={c.empresa_id} className={(abierta === c.empresa_id ? "elegida " : "") + (c.activa ? "" : "inactiva")}
                  onClick={() => setAbierta(c.empresa_id)}>
                  <td><b>{c.cliente}</b><br /><small className="sub">NIT {c.nit}{c.dv ? `-${c.dv}` : ""}{c.regimen ? ` · ${c.regimen}` : ""}</small></td>
                  <td><Persona persona={c.analista} /></td>
                  <td><Persona persona={c.revisor} /></td>
                  <td title={c.obligaciones.map((o) => nombres[o]).join(", ")}>{c.obligaciones.length}</td>
                  <td>{c.correo_avisos || <span className="falta">Falta</span>}</td>
                  <td>{c.abiertas}{c.vencidas > 0 && <b className="contador alerta-roja" title="Vencidas">{c.vencidas}</b>}</td>
                  {datos.administra && <td>{pesos(c.honorario_mensual)}{c.cobro ? <small className="sub"> {c.cobro}</small> : null}</td>}
                </tr>
              ))}
            </tbody>
          </table>
          {!clientes.length && <p className="vacio">No hay clientes con ese filtro.</p>}
        </div>
      </div>
      {abierta && (
        <Ficha key={abierta} id={abierta} datos={datos} resumen={resumen} cerrar={() => setAbierta(null)}
          alGuardar={() => (setRecarga((n) => n + 1), alCambiar())} setMensaje={setMensaje} />
      )}
    </div>
  );
}

function Ficha({ id, datos, resumen, cerrar, alGuardar, setMensaje }) {
  const [f, setF] = useState(null);
  const [form, setForm] = useState(null);
  const [reasignar, setReasignar] = useState(true);
  const [cerrarQuitadas, setCerrarQuitadas] = useState(true);
  const [errores, setErrores] = useState({});
  const [guardando, setGuardando] = useState(false);
  const [pestana, setPestana] = useState("ficha");
  const administra = datos.administra;

  const llenar = (r) => {
    setF(r);
    setForm({
      tipo_persona: r.tipo_persona, regimen: r.regimen, analista: r.analista?.id ?? "", revisor: r.revisor?.id ?? "",
      obligaciones: new Set(r.obligaciones), correo_avisos: r.correo_avisos, contacto: r.contacto,
      observaciones: r.observaciones, carpeta_drive: r.carpeta_drive || "", boveda_url: r.boveda_url || "", honorario_mensual: r.honorario_mensual ?? "", cobro: r.cobro ?? "", factura: r.factura ?? "",
    });
  };
  useEffect(() => {
    api(`/api/tareas/clientes/${id}/`).then(llenar).catch((e) => setMensaje({ error: e.message }));
  }, [id]);
  if (!f || !form) return <aside className="detalle-tarea"><p className="sub">Cargando…</p></aside>;

  const cambia = (campo) => (e) => setForm({ ...form, [campo]: e.target.value });
  const alternar = (o) => {
    const s = new Set(form.obligaciones);
    s.has(o) ? s.delete(o) : s.add(o);
    setForm({ ...form, obligaciones: s });
  };
  const quitadas = f.obligaciones.filter((o) => !form.obligaciones.has(o)).length;
  const cambioDePersona = administra && (String(form.analista) !== String(f.analista?.id ?? "") || String(form.revisor) !== String(f.revisor?.id ?? ""));

  async function guardar(e) {
    e.preventDefault();
    const cuerpo = { correo_avisos: form.correo_avisos, contacto: form.contacto, observaciones: form.observaciones, carpeta_drive: form.carpeta_drive };
    if (f.ve_boveda) cuerpo.boveda_url = form.boveda_url;
    if (administra) {
      Object.assign(cuerpo, {
        tipo_persona: form.tipo_persona, regimen: form.regimen,
        analista: form.analista === "" ? null : Number(form.analista), revisor: form.revisor === "" ? null : Number(form.revisor),
        obligaciones: [...form.obligaciones], cobro: form.cobro, factura: form.factura,
        honorario_mensual: form.honorario_mensual === "" ? null : form.honorario_mensual,
        reasignar_abiertas: cambioDePersona && reasignar, cerrar_quitadas: cerrarQuitadas,
      });
    }
    setGuardando(true);
    setErrores({});
    try {
      const r = await api(`/api/tareas/clientes/${id}/`, { method: "PATCH", body: JSON.stringify(cuerpo) });
      llenar(r);
      const extra = [r.tareas_creadas ? `${r.tareas_creadas} tareas nuevas de los periodos vigentes` : "",
        r.tareas_no_aplica ? `${r.tareas_no_aplica} tareas abiertas pasaron a «No aplica»` : ""].filter(Boolean).join("; ");
      setMensaje({ ok: `Ficha de ${f.cliente} guardada.${extra ? ` ${extra}.` : ""}` });
      alGuardar();
    } catch (err) {
      setErrores(err.campos || {});
      setMensaje({ error: err.message });
    } finally {
      setGuardando(false);
    }
  }
  const error = (c) => errores[c] && <small className="error">{[].concat(errores[c]).join(" ")}</small>;

  return (
    <aside className={`detalle-tarea ficha-cliente${pestana === "ficha" ? "" : " ancha"}`}>
      <div className="cabeza-detalle">
        <div><h3>{f.cliente}</h3><span className="sub">NIT {f.nit}{f.dv ? `-${f.dv}` : ""}</span></div>
        <button className="cerrar-detalle" onClick={cerrar} title="Cerrar">✕</button>
      </div>
      <nav className="pestanas-ficha no-imprimir">
        {[["ficha", "Ficha"], ["rutina", "Rutina del mes"], ["manual", "Manual operativo"], ["seguimiento", "Seguimiento"], ["informe", "Informe mensual"], ["carpeta", "Carpeta"]].map(([k, n]) => (
          <button key={k} type="button" className={pestana === k ? "activa" : ""} onClick={() => setPestana(k)}>{n}</button>
        ))}
      </nav>
      {pestana === "rutina" && <RutinaMes id={id} setMensaje={setMensaje} />}
      {pestana === "manual" && <ManualOperativo id={id} setMensaje={setMensaje} />}
      {pestana === "seguimiento" && <Seguimiento id={id} integrantes={datos.integrantes} setMensaje={setMensaje} />}
      {pestana === "informe" && <InformeMensual id={id} administra={administra} setMensaje={setMensaje} />}
      {pestana === "carpeta" && <Carpeta url={f.carpeta_drive} boveda={f.ve_boveda ? f.boveda_url : null} />}
      {pestana === "ficha" && <>
      <form onSubmit={guardar} className="formulario-ficha">
        <h4>Equipo</h4>
        <div className="dos">
          <label>Analista
            <select disabled={!administra} value={form.analista} onChange={cambia("analista")}>
              <option value="">Sin asignar</option>
              {datos.integrantes.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
            </select>{error("analista")}
          </label>
          <label>Revisor
            <select disabled={!administra} value={form.revisor} onChange={cambia("revisor")}>
              <option value="">Sin asignar</option>
              {datos.integrantes.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
            </select>{error("revisor")}
          </label>
        </div>
        {cambioDePersona && f.tareas_abiertas.length > 0 && (
          <label className="campo-bool">
            <input type="checkbox" checked={reasignar} onChange={(e) => setReasignar(e.target.checked)} />
            Pasar también las {f.tareas_abiertas.length} tareas abiertas al nuevo responsable
          </label>
        )}

        <h4>Contacto</h4>
        <label>Correo para avisos de vencimiento
          <input type="email" value={form.correo_avisos} onChange={cambia("correo_avisos")} placeholder="contabilidad@cliente.com" />
          {error("correo_avisos")}
        </label>
        <label>Persona de contacto<input value={form.contacto} onChange={cambia("contacto")} maxLength={120} /></label>
        <label>Observaciones<textarea rows={3} value={form.observaciones} onChange={cambia("observaciones")} /></label>
        <label>Carpeta de Drive del cliente
          <input type="url" value={form.carpeta_drive} onChange={cambia("carpeta_drive")} placeholder="https://drive.google.com/drive/folders/…" />
          {error("carpeta_drive")}
        </label>
        {f.ve_boveda && (
          <label>Claves del cliente en Bitwarden (solo usted lo ve)
            <input type="url" value={form.boveda_url} onChange={cambia("boveda_url")} placeholder="https://vault.bitwarden.com/#/vault?folderId=…" />
            {error("boveda_url")}
            <small className="ayuda">Pegue el enlace de la carpeta del cliente en Bitwarden. Nunca escriba aquí una contraseña.</small>
          </label>
        )}

        <h4>Obligaciones</h4>
        <p className="ayuda">Con estas se generan las tareas de cada periodo. Al marcar una, se crean ya las tareas de los periodos que siguen vigentes.</p>
        {error("obligaciones")}
        <div className="obligaciones-ficha">
          {resumen.tableros.filter((b) => b.obligaciones.length).map((b) => (
            <fieldset key={b.id} disabled={!administra}>
              <legend><i className="punto" style={{ background: b.color }} />{b.nombre}</legend>
              {b.obligaciones.filter((o) => o.activa !== false || form.obligaciones.has(o.id)).map((o) => (
                <label key={o.id} className="campo-bool" title={o.activa === false ? "Obligación desactivada" : ""}>
                  <input type="checkbox" checked={form.obligaciones.has(o.id)} onChange={() => alternar(o.id)} />{o.nombre}
                </label>
              ))}
            </fieldset>
          ))}
        </div>

        {administra && quitadas > 0 && (
          <label className="campo-bool">
            <input type="checkbox" checked={cerrarQuitadas} onChange={(e) => setCerrarQuitadas(e.target.checked)} />
            Pasar a «No aplica» las tareas abiertas de las {quitadas} obligaciones que quita (no proceden según el contrato)
          </label>
        )}

        {administra && (
          <>
            <h4>Servicio</h4>
            <div className="dos">
              <label>Tipo de persona<input value={form.tipo_persona} onChange={cambia("tipo_persona")} maxLength={20} /></label>
              <label>Régimen<input value={form.regimen} onChange={cambia("regimen")} maxLength={20} /></label>
              <label>Honorario mensual<input type="number" min="0" step="1000" value={form.honorario_mensual} onChange={cambia("honorario_mensual")} />{error("honorario_mensual")}</label>
              <label>Cobro
                <select value={form.cobro} onChange={cambia("cobro")}>
                  <option value="">—</option><option>Mensual</option><option>Anual</option>
                  {form.cobro && !["Mensual", "Anual"].includes(form.cobro) && <option>{form.cobro}</option>}
                </select>
              </label>
            </div>
            <label>Quién factura<input value={form.factura} onChange={cambia("factura")} maxLength={120} /></label>
          </>
        )}
        <button disabled={guardando}>{guardando ? "Guardando…" : "Guardar ficha"}</button>
      </form>

      <h4>Tareas abiertas ({f.tareas_abiertas.length})</h4>
      {f.tareas_abiertas.length === 0 ? <p className="sub">Al día.</p> : (
        <ul className="tareas-ficha">
          {f.tareas_abiertas.map((t) => (
            <li key={t.id} className={t.alerta === "Vencida" ? "rojo" : ""}>
              <b>{t.obligacion}</b> · {t.periodo}<br />
              <small className="sub">{t.estado} · vence {fechaCorta(t.fecha_limite)}{t.analista ? ` · ${t.analista.nombre}` : ""}</small>
            </li>
          ))}
        </ul>
      )}
      </>}
    </aside>
  );
}
