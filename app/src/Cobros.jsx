import { useEffect, useState } from "react";
import { api } from "./api";
import "./estilos/cobros.css";

const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const json = (ruta, metodo, datos) => api(ruta, { method: metodo, body: JSON.stringify(datos), sinEmpresa: true });

/** Kaizen: precios por módulo, cómo se cobra (llave Bre-B / QR) y estado de las mensualidades. */
export default function Cobros() {
  const [vista, setVista] = useState("cobros");
  const [mensaje, setMensaje] = useState(null);
  return (
    <section className="cobros">
      <h2>Cobro de la mensualidad</h2>
      <div className="subtabs">
        {[["cobros", "Mensualidades"], ["precios", "Precios por módulo"], ["config", "Cómo se cobra"]].map(([id, n]) => (
          <button key={id} className={vista === id ? "tab activa" : "tab"} onClick={() => (setVista(id), setMensaje(null))}>{n}</button>
        ))}
      </div>
      {mensaje && <p className={mensaje.error ? "error" : "aviso-ok"}>{mensaje.texto}</p>}
      {vista === "cobros" && <Lista setMensaje={setMensaje} />}
      {vista === "precios" && <Precios setMensaje={setMensaje} />}
      {vista === "config" && <Config setMensaje={setMensaje} />}
    </section>
  );
}

function Lista({ setMensaje }) {
  const [d, setD] = useState(null);
  const [estado, setEstado] = useState("");
  const [periodo, setPeriodo] = useState("");
  const cargar = () => api(`/api/cobros/?estado=${estado}&periodo=${periodo}`, { sinEmpresa: true }).then(setD).catch((e) => setMensaje({ error: true, texto: e.message }));
  useEffect(() => { cargar(); }, [estado, periodo]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <p>Cargando…</p>;
  const cambiar = (c, nuevo) => {
    const nota = nuevo === "ANU" ? window.prompt("Motivo de la anulación") : nuevo === "PAG" ? window.prompt("¿Cómo se verificó el pago? (opcional)", "") : "";
    if (nuevo === "ANU" && !nota) return;
    json(`/api/cobros/${c.id}/`, "PATCH", { estado: nuevo, nota: nota || "" }).then(cargar).catch((e) => setMensaje({ error: true, texto: e.message }));
  };
  const generar = () => json("/api/cobros/", "POST", { periodo: periodo || undefined })
    .then((r) => (setMensaje({ texto: `Cobros generados: ${r.creados}.` }), cargar())).catch((e) => setMensaje({ error: true, texto: e.message }));
  return (
    <>
      <div className="kpis-cobro">
        <div className="tarjeta"><small>Por cobrar</small><b>{pesos(d.por_cobrar)}</b></div>
        <div className={`tarjeta ${d.vencidos ? "alerta" : ""}`}><small>Vencidos</small><b>{d.vencidos}</b></div>
        <div className="tarjeta"><small>Pagos reportados por revisar</small><b>{d.reportados}</b></div>
      </div>
      <div className="acciones">
        <select value={estado} onChange={(e) => setEstado(e.target.value)}>
          <option value="">Todos</option><option value="PEN">Pendientes</option><option value="REP">Reportados</option>
          <option value="PAG">Pagados</option><option value="ANU">Anulados</option></select>
        <input type="month" value={periodo} onChange={(e) => setPeriodo(e.target.value)} />
        <button className="secundario" onClick={generar}>Generar cobros {periodo || "del mes"}</button>
      </div>
      <p className="ayuda">Los pagos con la llave Bre-B se identifican solos al subir el extracto del banco de Kaizen BG en Contabilidad › Conciliación bancaria (cada cobro tiene unos pesos de diferencia).</p>
      <table className="tabla">
        <thead><tr><th>Mes</th><th>Organización</th><th>Detalle</th><th className="num">Valor a pagar</th><th>Vence</th><th>Estado</th><th /></tr></thead>
        <tbody>{d.cobros.map((c) => (
          <tr key={c.id} className={c.vencido ? "vencido" : ""}>
            <td>{c.periodo}</td><td>{c.organizacion}</td>
            <td><details><summary>{c.detalle.length} módulos</summary>{c.detalle.map((l, i) => <div key={i}><small>{l.empresa} · {l.nombre}: {pesos(l.valor)}</small></div>)}</details></td>
            <td className="num"><b>{pesos(c.valor_total)}</b></td><td>{c.vence}</td>
            <td>{c.estado_nombre}{c.reporte_cliente && <small><br />«{c.reporte_cliente}»</small>}{c.nota && <small><br />{c.nota}</small>}</td>
            <td>{c.estado !== "PAG" && c.estado !== "ANU" && <><button className="enlace" onClick={() => cambiar(c, "PAG")}>Marcar pagado</button> · <button className="enlace" onClick={() => cambiar(c, "ANU")}>Anular</button></>}</td>
          </tr>
        ))}</tbody>
      </table>
    </>
  );
}

function Precios({ setMensaje }) {
  const [p, setP] = useState(null);
  useEffect(() => { api("/api/cobros/precios/", { sinEmpresa: true }).then((r) => setP(r.precios)); }, []);
  if (!p) return <p>Cargando…</p>;
  const guardar = () => json("/api/cobros/precios/", "PUT", { precios: p }).then((r) => (setP(r.precios), setMensaje({ texto: "Precios guardados. Aplican desde el próximo cobro." })))
    .catch((e) => setMensaje({ error: true, texto: e.message }));
  return (
    <div className="tarjeta">
      <p className="sub">Precio mensual por empresa de cada módulo. En cero, el módulo no se cobra. Cada cliente paga solo los módulos que tiene activos (solo POS, solo contabilidad o todo).</p>
      <table className="tabla"><tbody>{p.map((x, i) => (
        <tr key={x.modulo}><td>{x.nombre}</td>
          <td><input type="number" min="0" step="1000" value={x.valor_mensual} onChange={(e) => setP(p.map((y, j) => (j === i ? { ...y, valor_mensual: e.target.value } : y)))} /></td></tr>
      ))}</tbody></table>
      <button onClick={guardar}>Guardar precios</button>
    </div>
  );
}

function Config({ setMensaje }) {
  const [c, setC] = useState(null);
  const cargar = () => api("/api/cobros/configuracion/", { sinEmpresa: true }).then(setC);
  useEffect(() => { cargar(); }, []);
  if (!c) return <p>Cargando…</p>;
  const k = (campo) => (e) => setC({ ...c, [campo]: e.target.value });
  const guardar = (extra = {}) => json("/api/cobros/configuracion/", "PUT", { ...c, ...extra }).then((r) => (setC(r), setMensaje({ texto: "Guardado." })))
    .catch((e) => setMensaje({ error: true, texto: e.message }));
  const qr = (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const lector = new FileReader();
    lector.onload = () => setC({ ...c, qr: lector.result });
    lector.readAsDataURL(f);
  };
  return (
    <div className="tarjeta">
      <p className="sub">El cliente paga con la llave Bre-B o el QR de Kaizen BG: el dinero llega directo a la cuenta, sin pasarela ni comisión de intermediario.</p>
      <div className="rejilla">
        <label>Llave Bre-B <input value={c.llave_breb} onChange={k("llave_breb")} placeholder="@kaizenbg o el NIT" /></label>
        <label>Titular <input value={c.titular} onChange={k("titular")} /></label>
        <label>Banco <input value={c.banco} onChange={k("banco")} /></label>
        <label>Día del mes en que se genera el cobro <input type="number" min="1" max="28" value={c.dia_corte} onChange={k("dia_corte")} /></label>
        <label>Días para pagar <input type="number" min="1" max="30" value={c.dias_plazo} onChange={k("dias_plazo")} /></label>
        <label>QR de negocio que entrega el banco <input type="file" accept="image/png,image/jpeg" onChange={qr} /></label>
        <label>Empresa Kaizen BG en la plataforma <select value={c.empresa_kaizen || ""} onChange={(e) => guardar({ empresa_kaizen: e.target.value || null, cuenta_bancos: null })}>
          <option value="">Elija…</option>{c.empresas.map((e) => <option key={e.id} value={e.id}>{e.texto}</option>)}</select></label>
        <label>Cuenta de bancos donde llegan los pagos <select value={c.cuenta_bancos || ""} onChange={(e) => setC({ ...c, cuenta_bancos: e.target.value || null })}>
          <option value="">Elija…</option>{c.bancos.map((b) => <option key={b.id} value={b.id}>{b.texto}</option>)}</select></label>
      </div>
      {c.qr && <img src={c.qr} alt="QR de pago" className="qr" />}
      <fieldset><legend>Organizaciones a las que no se cobra (Kaizen BG, pruebas, cortesías)</legend>
        {c.organizaciones.map((o) => <label key={o.id} className="opcion"><input type="checkbox" checked={c.exentas.includes(o.id)}
          onChange={() => setC({ ...c, exentas: c.exentas.includes(o.id) ? c.exentas.filter((x) => x !== o.id) : [...c.exentas, o.id] })} /> {o.texto}</label>)}
      </fieldset>
      <button onClick={() => guardar()}>Guardar</button>
    </div>
  );
}
