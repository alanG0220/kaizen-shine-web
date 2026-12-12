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
  const [facturando, setFacturando] = useState(false);
  const [soporte, setSoporte] = useState(false);
  const vende = ["FACT", "POS"].some((m) => (empresa.modulos || []).includes(m));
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

      {puede && <CuentasFE setMensaje={setMensaje} />}

      <div className="tarjeta">
        <div className="barra"><h4>Documentos enviados</h4>
          <div className="acciones">
            {r.faltantes.length === 0 && vende && <button disabled={ocupado} onClick={() => setFacturando(true)}>+ Factura de venta</button>}
            {r.faltantes.length === 0 && <button className="secundario" disabled={ocupado} onClick={() => setSoporte(true)}>+ Documento soporte</button>}
          </div></div>
        {soporte && <NuevoSoporte ocupado={ocupado} cerrar={() => setSoporte(false)}
          emitir={(cuerpo) => accion(() => api("/api/fe/documentos-soporte/", { method: "POST", body: JSON.stringify(cuerpo) }),
            (x) => (setSoporte(false), `Documento soporte ${x.numero}: ${x.estado_nombre.toLowerCase()}.${x.estado === "ACE" ? " Si la empresa lleva la contabilidad en Kaizen, ya quedó causado." : ""}`))} />}
        {facturando && <NuevaFactura ocupado={ocupado} cerrar={() => setFacturando(false)}
          emitir={(cuerpo) => accion(() => api("/api/fe/facturas/", { method: "POST", body: JSON.stringify(cuerpo) }),
            (x) => (setFacturando(false), `Factura ${x.numero}: ${x.estado_nombre.toLowerCase()}.${x.estado === "ACE" ? " Si la empresa lleva la contabilidad en Kaizen, ya quedó contabilizada." : ""}`))} />}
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

const VACIA = { descripcion: "", cantidad: "1", precio: "", iva: "0", inc: "0" };
const num = (v) => String(Number(v));

/** Factura electrónica de venta: cliente, líneas con IVA o impoconsumo, contado o crédito. */
function NuevaFactura({ ocupado, cerrar, emitir }) {
  const [cliente, setCliente] = useState(null);
  const [q, setQ] = useState("");
  const [ops, setOps] = useState([]);
  const [nuevo, setNuevo] = useState(null);
  const [lineas, setLineas] = useState([{ ...VACIA }]);
  const [f, setF] = useState({ forma_pago: "1", medio_pago: "10", vence: "", nota: "" });
  const [error, setError] = useState(null);
  const [tarifas, setTarifas] = useState(null); // las de la tabla nacional que rige hoy (no van escritas en la pantalla)
  useEffect(() => { api("/api/tributario/tarifas/").then(setTarifas).catch(() => setTarifas({ iva: [], inc: [] })); }, []);
  const opcionesIva = ["0", ...(tarifas?.iva || []).map((x) => num(x.tarifa)).filter((x) => x !== "0")];
  const opcionesInc = ["0", ...(tarifas?.inc || []).map((x) => num(x.tarifa)).filter((x) => x !== "0")];
  const nombre = (lista, v) => (tarifas?.[lista] || []).find((x) => num(x.tarifa) === v)?.nombre;
  const buscar = (t) => {
    setQ(t);
    if (t.length < 2) return setOps([]);
    api(`/api/fe/clientes/?q=${encodeURIComponent(t)}`).then(setOps).catch(() => {});
  };
  const crear = () => api("/api/fe/clientes/", { method: "POST", body: JSON.stringify(nuevo) })
    .then((t) => (setCliente(t), setNuevo(null), setQ(`${t.nit} ${t.nombre}`))).catch((e) => setError(e.message));
  const cambiar = (i, k) => (e) => setLineas(lineas.map((l, j) => (j === i ? { ...l, [k]: e.target.value } : l)));
  const n = (v) => Number(v || 0);
  const tot = lineas.reduce((t, l) => {
    const base = n(l.cantidad) * n(l.precio);
    return { base: t.base + base, iva: t.iva + base * n(l.iva) / 100, inc: t.inc + base * n(l.inc) / 100 };
  }, { base: 0, iva: 0, inc: 0 });
  const enviar = (e) => {
    e.preventDefault();
    setError(null);
    if (!cliente) return setError("Elija o cree el cliente.");
    emitir({ tercero: cliente.id, ...f, lineas: lineas.filter((l) => l.precio !== "").map((l) => ({ ...l, cantidad: n(l.cantidad), precio: n(l.precio), iva: n(l.iva), inc: n(l.inc) })) });
  };
  return (
    <form className="nueva-factura" onSubmit={enviar}>
      <h5>Nueva factura electrónica de venta</h5>
      {tarifas && (tarifas.tabla
        ? <p className={tarifas.validada ? "sub" : "alerta"}>Tarifas de IVA e impoconsumo de «{tarifas.tabla}»{tarifas.validada ? "" : " (en borrador: pida al contador validarla)"}.</p>
        : <p className="alerta">No hay tabla nacional de tarifas vigente: solo se puede facturar sin impuestos hasta crearla.</p>)}
      <div className="busca-cliente">
        <label>Cliente
          <input value={q} onChange={(e) => (buscar(e.target.value), setCliente(null))} placeholder="NIT, cédula o nombre" />
        </label>
        {ops.length > 0 && !cliente && <ul>{ops.map((t) => <li key={t.id} onMouseDown={() => (setCliente(t), setQ(`${t.nit} ${t.nombre}`), setOps([]))}><b>{t.nit}</b> {t.nombre}</li>)}</ul>}
        {!cliente && !nuevo && <button type="button" className="enlace" onClick={() => setNuevo({ nit: q.replace(/\D/g, ""), nombre: "", tipo_persona: "1", correo: "", direccion: "", municipio: "" })}>+ Cliente nuevo</button>}
      </div>
      {nuevo && (
        <div className="rejilla-fe">
          <label>Tipo <select value={nuevo.tipo_persona} onChange={(e) => setNuevo({ ...nuevo, tipo_persona: e.target.value })}><option value="1">Persona jurídica (NIT)</option><option value="2">Persona natural (cédula)</option></select></label>
          <label>NIT o cédula (sin DV) <input value={nuevo.nit} onChange={(e) => setNuevo({ ...nuevo, nit: e.target.value })} /></label>
          <label>Nombre o razón social <input value={nuevo.nombre} onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} /></label>
          <label>Correo (recibe la factura) <input type="email" value={nuevo.correo} onChange={(e) => setNuevo({ ...nuevo, correo: e.target.value })} /></label>
          <label>Dirección <input value={nuevo.direccion} onChange={(e) => setNuevo({ ...nuevo, direccion: e.target.value })} /></label>
          <label>Municipio (código DANE) <input value={nuevo.municipio} placeholder="11001" onChange={(e) => setNuevo({ ...nuevo, municipio: e.target.value })} /></label>
          <div className="acciones"><button type="button" className="secundario" onClick={() => setNuevo(null)}>Cancelar</button><button type="button" onClick={crear}>Crear cliente</button></div>
        </div>
      )}
      <table className="tabla-fe lineas-fe">
        <thead><tr><th>Descripción</th><th>Cant.</th><th>Precio unitario sin impuestos</th><th>IVA %</th><th>INC %</th><th className="num">Subtotal</th><th /></tr></thead>
        <tbody>{lineas.map((l, i) => (
          <tr key={i}>
            <td><input required value={l.descripcion} onChange={cambiar(i, "descripcion")} /></td>
            <td><input type="number" min="0.01" step="any" value={l.cantidad} onChange={cambiar(i, "cantidad")} /></td>
            <td><input type="number" min="0" step="any" required value={l.precio} onChange={cambiar(i, "precio")} /></td>
            <td><select value={l.iva} onChange={cambiar(i, "iva")}>{opcionesIva.map((x) => <option key={x} value={x} title={nombre("iva", x)}>{x}{nombre("iva", x) ? ` · ${nombre("iva", x)}` : ""}</option>)}</select></td>
            <td><select value={l.inc} onChange={cambiar(i, "inc")}>{opcionesInc.map((x) => <option key={x} value={x} title={nombre("inc", x)}>{x}{nombre("inc", x) ? ` · ${nombre("inc", x)}` : ""}</option>)}</select></td>
            <td className="num">{pesos(n(l.cantidad) * n(l.precio))}</td>
            <td>{lineas.length > 1 && <button type="button" className="enlace" onClick={() => setLineas(lineas.filter((_, j) => j !== i))}>Quitar</button>}</td>
          </tr>
        ))}</tbody>
      </table>
      <button type="button" className="secundario" onClick={() => setLineas([...lineas, { ...VACIA }])}>+ Línea</button>
      <div className="rejilla-fe">
        <label>Forma de pago <select value={f.forma_pago} onChange={(e) => setF({ ...f, forma_pago: e.target.value })}><option value="1">Contado</option><option value="2">Crédito</option></select></label>
        {f.forma_pago === "2" && <label>Vence <input type="date" required value={f.vence} onChange={(e) => setF({ ...f, vence: e.target.value })} /></label>}
        <label>Medio de pago <select value={f.medio_pago} onChange={(e) => setF({ ...f, medio_pago: e.target.value })}>
          <option value="10">Efectivo</option><option value="42">Consignación bancaria</option><option value="47">Transferencia</option>
          <option value="48">Tarjeta crédito</option><option value="49">Tarjeta débito</option><option value="ZZZ">Otro</option></select></label>
        <label className="ancho">Nota <input value={f.nota} onChange={(e) => setF({ ...f, nota: e.target.value })} /></label>
      </div>
      <p className="totales-fe">Base {pesos(tot.base)} · IVA {pesos(tot.iva)} · INC {pesos(tot.inc)} · <b>Total {pesos(tot.base + tot.iva + tot.inc)}</b></p>
      {error && <p className="error">{error}</p>}
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button>
        <button disabled={ocupado}>{ocupado ? "Enviando a la DIAN…" : "Emitir factura"}</button></div>
    </form>
  );
}

const NOMBRES_CUENTAS = { cuenta_ingresos: "Ingresos (41)", cuenta_devoluciones: "Devoluciones en ventas (4175)", cuenta_cartera: "Clientes, crédito (1305)",
  cuenta_contado: "Caja o banco, contado (11)", cuenta_tarjeta: "Ventas con tarjeta, por cobrar a la franquicia (1305)", cuenta_iva: "IVA generado (2408)", cuenta_inc: "Impoconsumo generado" };

/** Cuentas con las que se contabilizan las facturas de venta y sus notas. */
function CuentasFE({ setMensaje }) {
  const [d, setD] = useState(null);
  const [abierta, setAbierta] = useState(false);
  const [cambios, setCambios] = useState({});
  useEffect(() => { if (abierta) api("/api/fe/cuentas/").then(setD).catch((e) => setMensaje({ error: e.message })); }, [abierta]); // eslint-disable-line react-hooks/exhaustive-deps
  const guardar = (datos) => api("/api/fe/cuentas/", { method: "POST", body: JSON.stringify(datos) })
    .then((x) => (setD(x), setCambios({}), setMensaje({ ok: "Cuentas contables guardadas." }))).catch((e) => setMensaje({ error: e.message }));
  const faltan = d && Object.values(d).some((c) => !c.id);
  return (
    <div className="tarjeta">
      <div className="barra"><h4>Cuentas contables de las facturas</h4>
        <button className="secundario" onClick={() => setAbierta(!abierta)}>{abierta ? "Ocultar" : "Configurar"}</button></div>
      <p className="ayuda">Si la empresa lleva la contabilidad en Kaizen, cada factura y nota aceptada por la DIAN se contabiliza sola con estas cuentas
        (las ventas del POS se contabilizan con su propia configuración).</p>
      {abierta && d && <>
        <table className="tabla-fe"><tbody>{Object.entries(NOMBRES_CUENTAS).map(([k, n]) => (
          <tr key={k}><td>{n}</td><td>{d[k].texto || <span className="sub">Sin cuenta</span>}</td>
            <td><BuscaCuentaFE alElegir={(c) => setCambios({ ...cambios, [k]: c })} />{cambios[k] && <small className="sub">→ {cambios[k].texto}</small>}</td></tr>
        ))}</tbody></table>
        <div className="acciones">
          {faltan && <button type="button" className="secundario" onClick={() => guardar(Object.fromEntries(Object.entries(d).filter(([, c]) => !c.id && c.sugerida_id).map(([k, c]) => [k, c.sugerida_id])))}>Usar las sugeridas en las vacías</button>}
          <button type="button" disabled={!Object.keys(cambios).length} onClick={() => guardar(Object.fromEntries(Object.entries(cambios).map(([k, c]) => [k, c.id])))}>Guardar cambios</button>
        </div>
      </>}
    </div>
  );
}

function BuscaCuentaFE({ alElegir }) {
  const [q, setQ] = useState("");
  const [ops, setOps] = useState([]);
  const buscar = (t) => {
    setQ(t);
    if (!t) return setOps([]);
    api(`/api/contabilidad/cuentas/?q=${encodeURIComponent(t)}&movimiento=1`).then((r) => setOps(r.cuentas.slice(0, 10))).catch(() => setOps([]));
  };
  return (
    <div className="busca-cliente">
      <input value={q} onChange={(e) => buscar(e.target.value)} placeholder="Cambiar: código o nombre" />
      {ops.length > 0 && <ul>{ops.map((c) => <li key={c.id} onMouseDown={() => (alElegir({ id: c.id, texto: `${c.codigo} ${c.nombre}` }), setQ(`${c.codigo} ${c.nombre}`), setOps([]))}><b>{c.codigo}</b> {c.nombre}</li>)}</ul>}
    </div>
  );
}

/** Compra a un no obligado a facturar (persona natural, no residente…): la empresa emite el documento soporte. */
export function NuevoSoporte({ ocupado, cerrar, emitir }) {
  const [d, setD] = useState(null);
  const [vendedor, setVendedor] = useState(null);
  const [q, setQ] = useState("");
  const [ops, setOps] = useState([]);
  const [lineas, setLineas] = useState([{ descripcion: "", cantidad: "1", precio: "" }]);
  const [f, setF] = useState({ retefuente: "", forma_pago: "1", medio_pago: "10", no_residente: false, nota: "" });
  const [error, setError] = useState(null);
  useEffect(() => { api("/api/fe/documentos-soporte/").then(setD).catch((e) => setError(e.message)); }, []);
  const buscar = (t) => {
    setQ(t);
    if (t.length < 2) return setOps([]);
    api(`/api/fe/clientes/?q=${encodeURIComponent(t)}`).then(setOps).catch(() => {});
  };
  const base = lineas.reduce((s, l) => s + Number(l.cantidad || 0) * Number(l.precio || 0), 0);
  const cambiar = (i, k) => (e) => setLineas(lineas.map((l, j) => (j === i ? { ...l, [k]: e.target.value } : l)));
  if (!d) return <p className="sub">{error || "Cargando…"}</p>;
  const s = d.sugeridas;
  const enviar = (e) => {
    e.preventDefault();
    if (!vendedor) return setError("Elija el vendedor.");
    emitir({ tercero: vendedor.id, lineas, ...f, gasto: s.gasto?.id, por_pagar: s.por_pagar?.id,
      cuenta_retefuente: f.retefuente ? s.cuenta_retefuente?.id : undefined });
  };
  return (
    <form className="panel-activo" onSubmit={enviar}>
      <h5>Documento soporte · compra a un no obligado a facturar</h5>
      {error && <p className="error">{error}</p>}
      {d.resoluciones.length === 0 && <p className="error">Primero registre en Resoluciones una de tipo «Documento soporte» (se solicita en MUISCA).</p>}
      <label>Vendedor (NIT o cédula)
        <input value={q} onChange={(e) => buscar(e.target.value)} placeholder="Buscar tercero" />
        {ops.length > 0 && <ul className="busca-lista">{ops.map((t) => <li key={t.id} onMouseDown={() => (setVendedor(t), setQ(`${t.nit} ${t.nombre}`), setOps([]))}>{t.nit} {t.nombre}</li>)}</ul>}
      </label>
      {lineas.map((l, i) => (
        <div key={i} className="rejilla">
          <label>Descripción <input value={l.descripcion} onChange={cambiar(i, "descripcion")} required /></label>
          <label>Cantidad <input type="number" min="0.01" step="0.01" value={l.cantidad} onChange={cambiar(i, "cantidad")} /></label>
          <label>Valor unitario <input type="number" min="0" step="0.01" value={l.precio} onChange={cambiar(i, "precio")} required /></label>
        </div>
      ))}
      <button type="button" className="enlace" onClick={() => setLineas([...lineas, { descripcion: "", cantidad: "1", precio: "" }])}>+ línea</button>
      <div className="rejilla">
        <label>Retención en la fuente practicada <input type="number" min="0" step="1" value={f.retefuente} onChange={(e) => setF({ ...f, retefuente: e.target.value })} /></label>
        <label>Forma de pago <select value={f.forma_pago} onChange={(e) => setF({ ...f, forma_pago: e.target.value })}><option value="1">Contado</option><option value="2">Crédito</option></select></label>
        <label><input type="checkbox" checked={f.no_residente} onChange={(e) => setF({ ...f, no_residente: e.target.checked })} /> Vendedor no residente en Colombia</label>
      </div>
      <p className="ayuda">Valor {base.toLocaleString("es-CO")} · se causa al gasto {s.gasto?.texto || "—"}, por pagar {s.por_pagar?.texto || "—"}
        {f.retefuente ? `, retención ${s.cuenta_retefuente?.texto || "—"}` : ""}. Puede ajustar las cuentas luego con un comprobante.</p>
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button>
        <button disabled={ocupado || d.resoluciones.length === 0}>Firmar y enviar a la DIAN</button></div>
    </form>
  );
}
