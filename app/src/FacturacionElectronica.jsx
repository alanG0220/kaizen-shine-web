import { useEffect, useState } from "react";
import { api, descargar } from "./api";
import "./estilos/fe.css";

const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const fecha = (v) => (v ? new Date(v).toLocaleString("es-CO", { dateStyle: "medium", timeStyle: "short" }) : "");

/** Habilitación y emisión de documentos electrónicos con el software propio de Kaizen. */
export default function FacturacionElectronica({ empresa }) {
  const [r, setR] = useState(null);
  const [mensaje, setMensaje] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  const [notaDe, setNotaDe] = useState(null); // factura sobre la que se hace una nota
  const cargar = () => api("/api/fe/").then(setR).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []);
  if (!r) return <p className="vacio">{mensaje?.error || "Cargando…"}</p>;
  const puede = ["Administrador", "Contador"].includes(empresa.rol);
  const accion = async (fn, ok) => {
    setOcupado(true);
    setMensaje(null);
    try {
      const x = await fn();
      if (x?.estado !== undefined && x.documentos) setR(x); else await cargar();
      setMensaje({ ok: typeof ok === "function" ? ok(x) : ok });
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setOcupado(false);
    }
  };
  const pasos = [
    ["Registrar el software «Kaizen» en el portal de la DIAN (Facturador → Software propio)", !!r.software_id],
    ["Cargar el ID del software, el PIN y el TestSetId", !!r.software_id && r.tiene_pin && !!r.test_set_id],
    ["Cargar el certificado de firma digital (.p12)", !!r.certificado],
    ["Enviar el set de pruebas y esperar la aceptación", r.documentos.some((d) => d.set_pruebas && d.estado === "ACE")],
    ["Solicitar en MUISCA la resolución de facturación y cargarla con su clave técnica", r.resoluciones.some((x) => x.activa && x.tiene_clave)],
    ["Pasar a producción", r.ambiente === "1"],
  ];

  return (
    <section className="fe">
      <div className="tarjeta estado-fe">
        <div><h3>Facturación electrónica</h3><span className="sub">Software propio Kaizen · {r.ambiente_nombre}</span></div>
        <span className={`estado-pill e-${r.estado}`}>{r.estado_nombre}</span>
      </div>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}

      <div className="fe-grid">
        <div className="tarjeta">
          <h4>Pasos para habilitar la empresa</h4>
          <ol className="pasos">{pasos.map(([t, ok], i) => <li key={i} className={ok ? "hecho" : ""}><span>{ok ? "✓" : i + 1}</span>{t}</li>)}</ol>
          {r.faltantes.length > 0 && <p className="ayuda">Falta: {r.faltantes.join(", ")}.</p>}
        </div>
        {puede && <Credenciales r={r} ocupado={ocupado} accion={accion} />}
      </div>

      {puede && (
        <div className="tarjeta">
          <div className="barra"><h4>Set de pruebas (ambiente de habilitación)</h4></div>
          <SetPruebas r={r} ocupado={ocupado} accion={accion} />
        </div>
      )}

      <Resoluciones r={r} puede={puede} ocupado={ocupado} accion={accion} />

      <div className="tarjeta">
        <h4>Documentos enviados</h4>
        {r.documentos.length === 0 ? <p className="sub">Aún no hay documentos.</p> : (
          <table className="tabla-fe">
            <thead><tr><th>Número</th><th>Fecha</th><th>Adquirente</th><th>Total</th><th>Estado</th><th /></tr></thead>
            <tbody>
              {r.documentos.map((d) => (
                <tr key={d.id}>
                  <td><b>{d.numero}</b><br /><small className="sub">{d.set_pruebas ? "Set de pruebas · " : ""}{d.tipo}{d.referencia ? ` de ${d.referencia}` : ""}</small></td>
                  <td>{fecha(d.fecha)}</td><td>{d.adquirente}</td><td>{pesos(d.total)}</td>
                  <td><span className={`estado-pill e-${d.estado}`}>{d.estado_nombre}</span>
                    {(d.respuesta || d.errores.length > 0) && <details><summary>Respuesta DIAN</summary><p>{d.respuesta}</p><ul>{d.errores.map((x, i) => <li key={i}>{x}</li>)}</ul></details>}</td>
                  <td className="acciones-doc">
                    <button className="enlace" disabled={ocupado} onClick={() => accion(() => api(`/api/fe/documentos/${d.id}/consultar/`, { method: "POST" }), "Estado actualizado.")}>Consultar</button>
                    {["ERR", "REC"].includes(d.estado) && <button className="enlace" disabled={ocupado} onClick={() => accion(() => api(`/api/fe/documentos/${d.id}/reenviar/`, { method: "POST" }), "Reenviado.")}>Reenviar</button>}
                    {puede && d.codigo_tipo === "01" && (d.estado === "ACE" || (d.set_pruebas && d.estado === "ENV")) &&
                      <button className="enlace" disabled={ocupado} onClick={() => setNotaDe(d)}>Nota</button>}
                    <a className="enlace" href="#" onClick={(e) => (e.preventDefault(), descargar(`/api/fe/documentos/${d.id}/xml/`, `${d.numero}.xml`).catch((x) => setMensaje({ error: x.message })))}>XML</a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {notaDe && <NotaFactura factura={notaDe} cerrar={() => setNotaDe(null)}
        guardar={(cuerpo) => accion(() => api(`/api/fe/documentos/${notaDe.id}/nota/`, { method: "POST", body: JSON.stringify(cuerpo) }),
          (x) => (setNotaDe(null), `Se emitió la ${x.tipo.toLowerCase()} ${x.numero} (${x.estado_nombre.toLowerCase()}).`))} ocupado={ocupado} />}

      {empresa.rol === "Administrador" && (
        <div className="tarjeta ambiente">
          <h4>Ambiente</h4>
          <p className="ayuda">En habilitación los documentos no tienen efecto fiscal. Pase a producción cuando la DIAN haya aceptado el set de pruebas y tenga la resolución vigente.</p>
          <button className={r.ambiente === "1" ? "secundario" : ""} disabled={ocupado}
            onClick={() => confirm(r.ambiente === "1" ? "¿Volver al ambiente de habilitación?" : "¿Pasar a producción? Desde ahora las facturas tienen efecto fiscal.")
              && accion(() => api("/api/fe/ambiente/", { method: "POST", body: JSON.stringify({ ambiente: r.ambiente === "1" ? "2" : "1" }) }), "Ambiente actualizado.")}>
            {r.ambiente === "1" ? "Volver a habilitación" : "Pasar a producción"}
          </button>
        </div>
      )}
    </section>
  );
}

function Credenciales({ r, ocupado, accion }) {
  const [f, setF] = useState({ software_id: r.software_id, pin: "", test_set_id: r.test_set_id, clave: "", clave_llave: "" });
  const [modo, setModo] = useState("llave"); // "llave": .key + .cer de la entidad · "p12": archivo .p12/.pfx
  const [archivos, setArchivos] = useState({});
  const guardar = (e) => {
    e.preventDefault();
    const fd = new FormData();
    Object.entries(f).forEach(([k, v]) => v && fd.append(k, v));
    Object.entries(archivos).forEach(([k, v]) => v && fd.append(k, v));
    accion(() => api("/api/fe/credenciales/", { method: "POST", body: fd }), "Datos guardados de forma cifrada.")
      .then(() => (setF({ ...f, pin: "", clave: "", clave_llave: "" }), setArchivos({})));
  };
  const archivo = (k, acepta) => <input type="file" accept={acepta} onChange={(e) => setArchivos({ ...archivos, [k]: e.target.files[0] })} />;
  return (
    <form className="tarjeta form-fe" onSubmit={guardar} autoComplete="off">
      <h4>Datos del portal DIAN y certificado</h4>
      <label>ID del software<input value={f.software_id} onChange={(e) => setF({ ...f, software_id: e.target.value })} /></label>
      <label>PIN del software<input type="password" autoComplete="new-password" placeholder={r.tiene_pin ? "Guardado (escriba para cambiarlo)" : ""} value={f.pin} onChange={(e) => setF({ ...f, pin: e.target.value })} /></label>
      <label>TestSetId<input value={f.test_set_id} onChange={(e) => setF({ ...f, test_set_id: e.target.value })} /></label>
      <fieldset className="modo-certificado">
        <legend>Certificado de firma {r.certificado && <small className="sub">· actual: {r.certificado.titular}, vence {r.certificado.vence}</small>}</legend>
        <label className="campo-si"><input type="radio" checked={modo === "llave"} onChange={() => (setModo("llave"), setArchivos({}))} />
          Llave privada (.key) + certificado de la entidad (.cer/.crt/.p7b)</label>
        <label className="campo-si"><input type="radio" checked={modo === "p12"} onChange={() => (setModo("p12"), setArchivos({}))} />
          Archivo .p12 / .pfx con su clave</label>
        {modo === "llave" ? (
          <>
            <label>Llave privada generada con la CSR (.key){archivo("llave", ".key,.pem,.txt")}</label>
            <label>Certificado que envió la entidad{archivo("certificado", ".cer,.crt,.pem,.p7b")}</label>
            <label>Clave de la llave (solo si la llave tiene clave)<input type="password" autoComplete="new-password" value={f.clave_llave} onChange={(e) => setF({ ...f, clave_llave: e.target.value })} /></label>
            <p className="ayuda">Kaizen revisa que la llave corresponda al certificado y arma el .p12 cifrado. La llave no se vuelve a mostrar.</p>
          </>
        ) : (
          <>
            <label>Archivo .p12 / .pfx{archivo("archivo", ".p12,.pfx")}</label>
            <label>Clave del certificado<input type="password" autoComplete="new-password" value={f.clave} onChange={(e) => setF({ ...f, clave: e.target.value })} /></label>
          </>
        )}
      </fieldset>
      <p className="ayuda">El PIN, el certificado y su clave se guardan cifrados y nunca se vuelven a mostrar.</p>
      <button disabled={ocupado}>Guardar</button>
    </form>
  );
}

const CONCEPTOS = {
  NC: { 1: "Devolución parcial de bienes o servicio no aceptado", 2: "Anulación de la factura", 3: "Rebaja o descuento",
    4: "Ajuste de precio", 5: "Descuento por pronto pago", 6: "Descuento por volumen de ventas" },
  ND: { 1: "Intereses", 2: "Gastos por cobrar", 3: "Cambio del valor", 4: "Otros" },
};

/** Nota crédito o débito sobre una factura aceptada. La anulación total copia las líneas de la factura. */
function NotaFactura({ factura, cerrar, guardar, ocupado }) {
  const [f, setF] = useState({ clase: "NC", concepto: "2", descripcion: "" });
  const [lineas, setLineas] = useState([{ descripcion: "", cantidad: 1, precio: "", iva: 19 }]);
  const anulacion = f.clase === "NC" && f.concepto === "2";
  const cambiar = (i, k, v) => setLineas(lineas.map((l, j) => (j === i ? { ...l, [k]: v } : l)));
  const total = lineas.reduce((t, l) => t + Number(l.cantidad || 0) * Number(l.precio || 0) * (1 + Number(l.iva || 0) / 100), 0);
  return (
    <div className="modal" onClick={cerrar}>
      <form className="tarjeta nota-fe" onClick={(e) => e.stopPropagation()} onSubmit={(e) => (e.preventDefault(),
        guardar({ ...f, lineas: anulacion ? [] : lineas.map((l) => ({ ...l, cantidad: Number(l.cantidad), iva: Number(l.iva || 0) })) }))}>
        <h3>Nota sobre la factura {factura.numero}</h3>
        <p className="sub">{factura.adquirente} · total {pesos(factura.total)}</p>
        <div className="campos">
          <label>Tipo<select value={f.clase} onChange={(e) => setF({ ...f, clase: e.target.value, concepto: e.target.value === "NC" ? "2" : "1" })}>
            <option value="NC">Nota crédito (disminuye)</option><option value="ND">Nota débito (aumenta)</option></select></label>
          <label>Concepto DIAN<select value={f.concepto} onChange={(e) => setF({ ...f, concepto: e.target.value })}>
            {Object.entries(CONCEPTOS[f.clase]).map(([k, v]) => <option key={k} value={k}>{k}. {v}</option>)}</select></label>
          <label className="ancho">Descripción (opcional)<input maxLength={500} value={f.descripcion} onChange={(e) => setF({ ...f, descripcion: e.target.value })} /></label>
        </div>
        {anulacion ? <p className="ayuda">Se anula la factura completa: la nota repite todas sus líneas y sus impuestos.</p> : (
          <>
            <table className="tabla-fe">
              <thead><tr><th>Descripción</th><th>Cantidad</th><th>Precio sin impuestos</th><th>IVA %</th><th /></tr></thead>
              <tbody>
                {lineas.map((l, i) => (
                  <tr key={i}>
                    <td><input required value={l.descripcion} onChange={(e) => cambiar(i, "descripcion", e.target.value)} /></td>
                    <td><input type="number" min="0.01" step="0.01" required value={l.cantidad} onChange={(e) => cambiar(i, "cantidad", e.target.value)} /></td>
                    <td><input type="number" min="0" step="0.01" required value={l.precio} onChange={(e) => cambiar(i, "precio", e.target.value)} /></td>
                    <td><select value={l.iva} onChange={(e) => cambiar(i, "iva", e.target.value)}><option value={19}>19</option><option value={5}>5</option><option value={0}>0</option></select></td>
                    <td>{lineas.length > 1 && <button type="button" className="enlace" onClick={() => setLineas(lineas.filter((_, j) => j !== i))}>Quitar</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button type="button" className="enlace" onClick={() => setLineas([...lineas, { descripcion: "", cantidad: 1, precio: "", iva: 19 }])}>+ Línea</button>
            <p className="sub">Total de la nota: <b>{pesos(total)}</b></p>
          </>
        )}
        <div className="acciones">
          <button type="button" className="secundario" onClick={cerrar}>Cancelar</button>
          <button disabled={ocupado}>{ocupado ? "Enviando…" : "Emitir y enviar a la DIAN"}</button>
        </div>
      </form>
    </div>
  );
}

function SetPruebas({ r, ocupado, accion }) {
  const [cantidad, setCantidad] = useState(8);
  const [notas, setNotas] = useState(0);
  const enviados = r.documentos.filter((d) => d.set_pruebas);
  return (
    <div className="set-pruebas">
      <p className="ayuda">Envía facturas de prueba (consumidor final, rango SETP de la DIAN) al TestSetId de la empresa. Indique la cantidad que pide el portal.
        Luego use «Consultar» en cada documento; cuando el portal de la DIAN muestre el set como aceptado, la empresa queda habilitada.</p>
      <label>Facturas a enviar <input type="number" min="1" max="30" value={cantidad} onChange={(e) => setCantidad(e.target.value)} /></label>
      <label>Notas crédito y débito (una de cada por factura) <input type="number" min="0" max={cantidad} value={notas} onChange={(e) => setNotas(e.target.value)} /></label>
      <button disabled={ocupado || r.faltantes.length > 0 || !r.test_set_id}
        onClick={() => accion(() => api("/api/fe/set-pruebas/", { method: "POST", body: JSON.stringify({ cantidad: Number(cantidad), notas: Number(notas) }) }),
          (x) => `Se enviaron ${x.enviados} documentos al set de pruebas.${x.errores?.length ? ` ${x.errores.length} con error de conexión: use «Reenviar».` : ""}`)}>
        {ocupado ? "Enviando…" : "Enviar set de pruebas"}
      </button>
      {enviados.length > 0 && <span className="sub">{enviados.filter((d) => d.estado === "ACE").length} de {enviados.length} aceptadas.</span>}
    </div>
  );
}

function Resoluciones({ r, puede, ocupado, accion }) {
  const vacia = { tipo_documento: "01", numero_resolucion: "", fecha_resolucion: "", prefijo: "", desde: "", hasta: "", vigencia_desde: "", vigencia_hasta: "", clave_tecnica: "", activa: true };
  const [f, setF] = useState(null);
  const guardar = (e) => {
    e.preventDefault();
    accion(() => api("/api/fe/resoluciones/", { method: "POST", body: JSON.stringify(f) }), "Resolución guardada.").then(() => setF(null));
  };
  const campo = (k, t, tipo = "text") => <label>{t}<input type={tipo} required={k !== "prefijo" && k !== "clave_tecnica"} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></label>;
  return (
    <div className="tarjeta">
      <div className="barra"><h4>Resoluciones de numeración</h4>{puede && !f && <button className="secundario" onClick={() => setF(vacia)}>+ Resolución</button>}</div>
      {f && (
        <form className="form-resolucion" onSubmit={guardar}>
          <label>Documento<select value={f.tipo_documento} onChange={(e) => setF({ ...f, tipo_documento: e.target.value })}>
            <option value="01">Factura electrónica de venta</option><option value="20">Documento equivalente POS</option><option value="05">Documento soporte</option></select></label>
          {campo("numero_resolucion", "Número de resolución")}{campo("fecha_resolucion", "Fecha", "date")}{campo("prefijo", "Prefijo")}
          {campo("desde", "Desde", "number")}{campo("hasta", "Hasta", "number")}{campo("vigencia_desde", "Vigencia desde", "date")}{campo("vigencia_hasta", "Vigencia hasta", "date")}
          <label>Clave técnica<input type="password" autoComplete="new-password" value={f.clave_tecnica} onChange={(e) => setF({ ...f, clave_tecnica: e.target.value })} /></label>
          <div className="acciones"><button type="button" className="secundario" onClick={() => setF(null)}>Cancelar</button><button disabled={ocupado}>Guardar</button></div>
        </form>
      )}
      {r.resoluciones.length === 0 ? <p className="sub">Sin resoluciones. La de pruebas se crea sola al enviar el set.</p> : (
        <table className="tabla-fe">
          <thead><tr><th>Documento</th><th>Resolución</th><th>Rango</th><th>Último usado</th><th>Vence</th><th>Clave técnica</th></tr></thead>
          <tbody>{r.resoluciones.map((x) => (
            <tr key={x.id} className={x.activa ? "" : "inactiva"}><td>{x.tipo}</td><td>{x.numero}</td><td>{x.prefijo}{x.desde} – {x.prefijo}{x.hasta}</td>
              <td>{x.actual || "—"}</td><td>{x.vigencia_hasta}</td><td>{x.tiene_clave ? "Cargada" : <span className="error">Falta</span>}</td></tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}
