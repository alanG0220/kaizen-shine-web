import { useEffect, useState } from "react";
import { api, descargar, enviar } from "./api";
import { fechaLocal } from "./fechas";

const pesos = (v) => (v == null ? "—" : Number(v).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 }));
const IMPUESTOS = [["fuente", "Retención en la fuente (350)"], ["iva", "IVA (300)"], ["inc", "Impuesto al consumo (310)"],
  ["reteica", "ReteICA Bogotá"], ["ica", "ICA Bogotá"], ["simple", "Anticipo régimen simple (2593)"], ["simple_anual", "Declaración anual régimen simple (260)"],
  ["icui", "Comestibles ultraprocesados (340)"], ["ibua", "Bebidas azucaradas (335)"]];

function mesAnterior() {
  const h = new Date();
  const d = new Date(h.getFullYear(), h.getMonth() - 1, 1);
  const f = new Date(h.getFullYear(), h.getMonth(), 0);
  const iso = (x) => fechaLocal(x);
  return [iso(d), iso(f)];
}

/** Borrador de la declaración desde los libros: renglones y valor a pagar (a miles). */
export function LiquidacionImpuestos({ setMensaje }) {
  const [desde, hasta] = mesAnterior();
  const [f, setF] = useState({ impuesto: "fuente", desde, hasta, tarifa: "" });
  const [r, setR] = useState(null);
  const liquidar = () => api(`/api/contabilidad/impuestos/liquidacion/?${new URLSearchParams(f)}`).then(setR)
    .catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { liquidar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const c = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const pdf = () => descargar(`/api/contabilidad/impuestos/liquidacion/?${new URLSearchParams({ ...f, formato: "pdf" })}`,
    `borrador-${r?.formulario || f.impuesto}-${f.desde.slice(0, 7)}.pdf`).catch((e) => setMensaje({ error: e.message }));
  const cambiarGrupo = (cuenta, grupo) => enviar("/api/contabilidad/impuestos/grupos-simple/", { [cuenta]: Number(grupo) })
    .then(liquidar).catch((e) => setMensaje({ error: e.message }));
  return (
    <div className="tarjeta">
      <h4>Liquidación de impuestos desde la contabilidad</h4>
      <div className="rejilla">
        <label>Impuesto <select value={f.impuesto} onChange={c("impuesto")}>{IMPUESTOS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select></label>
        <label>Desde <input type="date" value={f.desde} onChange={c("desde")} /></label>
        <label>Hasta <input type="date" value={f.hasta} onChange={c("hasta")} /></label>
        {(f.impuesto === "ica" || f.impuesto.startsWith("simple")) &&
          <label>Tarifa {f.impuesto === "ica" ? "(por mil)" : "(%)"} <input value={f.tarifa} onChange={c("tarifa")} placeholder={f.impuesto === "ica" ? "Ej. 11.04" : "Ej. 1.8"} /></label>}
        <div className="acciones"><button onClick={liquidar}>Liquidar</button>
          {r && <button className="secundario" onClick={pdf}>Borrador PDF</button>}</div>
      </div>
      {r && (
        <>
          <table className="tabla"><tbody>
            {r.renglones.map((x) => <tr key={x.nombre}><td>{x.nombre}</td><td className="num">{pesos(x.valor)}</td></tr>)}
            <tr><td><b>Total según libros</b></td><td className="num"><b>{pesos(r.total)}</b></td></tr>
            <tr><td><b>Valor a declarar (a miles)</b></td><td className="num"><b>{pesos(r.a_pagar)}</b></td></tr>
          </tbody></table>
          {r.notas.map((n) => <p key={n} className="ayuda">⚠ {n}</p>)}
          {r.cuentas_simple?.length > 0 && (
            <details>
              <summary>Grupo del SIMPLE de cada cuenta de ingresos </summary>
              <table className="tabla"><thead><tr><th>Cuenta</th><th className="num">Ingresos</th><th>Grupo (art. 908)</th></tr></thead>
                <tbody>{r.cuentas_simple.map((x) => (
                  <tr key={x.cuenta}><td>{x.cuenta} {x.nombre}</td><td className="num">{pesos(x.valor)}</td>
                    <td><select value={x.grupo} onChange={(e) => cambiarGrupo(x.cuenta, e.target.value)}>
                      {Object.entries(r.grupos_simple).map(([g, n]) => <option key={g} value={g}>{g}. {n}</option>)}</select></td></tr>
                ))}</tbody></table>
              <p className="ayuda">Queda guardado para esta empresa. Si hay ingresos de varios grupos, la tarifa que se usa es la más alta (art. 908 par. 5).</p>
            </details>
          )}
          <p className="ayuda">Es el borrador desde los libros: el contador lo revisa y presenta en el portal correspondiente. Lo declarado se registra en la tarea (valor pagado y número de formulario) y se compara en Administración › Declaraciones.</p>
        </>
      )}
    </div>
  );
}

const COLOR = { "Conciliada": "ok", "No aplica": "", "Diferencia con libros": "error", "Vencida sin declarar": "error", "Pendiente de declarar": "", "Sin tarea": "" };

/** Control y auditoría: lo de libros frente a lo declarado en cada periodo, con el acumulado del año. */
export function ConciliacionDeclaraciones({ empresa }) {
  const [anio, setAnio] = useState(new Date().getFullYear());
  const [tarifas, setTarifas] = useState({ tarifa_ica: "", tarifa_simple: "" });
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const cargar = () => api(`/api/contabilidad/impuestos/conciliacion/?${new URLSearchParams({ anio, ...tarifas })}`).then(setD).catch((e) => setError(e.message));
  useEffect(() => { if (empresa) cargar(); }, [anio, empresa?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!empresa) return <p className="sub">Elija una empresa para ver sus declaraciones.</p>;
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p>Cargando…</p>;
  return (
    <div className="tarjeta">
      <h4>Conciliación de declaraciones · {empresa.razon_social}</h4>
      <div className="rejilla">
        <label>Año <input type="number" value={anio} onChange={(e) => setAnio(e.target.value)} /></label>
        <label>Tarifa ICA (por mil) <input value={tarifas.tarifa_ica} onChange={(e) => setTarifas({ ...tarifas, tarifa_ica: e.target.value })} /></label>
        <label>Tarifa simple (%) <input value={tarifas.tarifa_simple} onChange={(e) => setTarifas({ ...tarifas, tarifa_simple: e.target.value })} /></label>
        <div className="acciones"><button className="secundario" onClick={cargar}>Recalcular</button></div>
      </div>
      <h5>Acumulado del año</h5>
      <table className="tabla"><thead><tr><th>Impuesto</th><th className="num">Según libros</th><th className="num">Declarado</th><th className="num">Diferencia</th><th>Periodos</th><th>Alertas</th></tr></thead>
        <tbody>{d.resumen.map((r) => (
          <tr key={r.impuesto}><td>{r.nombre}</td><td className="num">{pesos(r.libros)}</td><td className="num">{pesos(r.declarado)}</td>
            <td className={`num ${Number(r.diferencia) ? "error" : ""}`}>{pesos(r.diferencia)}</td><td>{r.conciliados} de {r.periodos} conciliados</td>
            <td className={r.alertas ? "error" : ""}>{r.alertas || "—"}</td></tr>
        ))}</tbody></table>
      <h5>Por periodo</h5>
      <table className="tabla"><thead><tr><th>Impuesto</th><th>Periodo</th><th className="num">Libros</th><th className="num">Declarado</th><th className="num">Diferencia</th><th>Formulario</th><th>Presentada</th><th>Estado</th></tr></thead>
        <tbody>{d.filas.map((f, i) => (
          <tr key={i}><td>{f.nombre} <small>({f.formulario})</small></td><td>{f.periodo}</td><td className="num">{pesos(f.libros)}</td>
            <td className="num">{pesos(f.declarado)}</td><td className={`num ${f.diferencia && Math.abs(f.diferencia) > 1000 ? "error" : ""}`}>{pesos(f.diferencia)}</td>
            <td>{f.numero_formulario || "—"}</td><td>{f.presentada || "—"}</td><td className={COLOR[f.estado]}>{f.estado}{f.notas.length > 0 && <small title={f.notas.join(" ")}> ⓘ</small>}</td></tr>
        ))}</tbody></table>
      <p className="ayuda">«Declarado» es el valor pagado registrado en la tarea de la obligación (Tareas). Diferencias de más de $1.000 o tareas vencidas sin declarar quedan en rojo para revisión.</p>
    </div>
  );
}
