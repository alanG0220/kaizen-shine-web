import { useEffect, useState } from "react";
import { api, descargar } from "./api";

const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const json = (ruta, metodo, datos) => api(ruta, { method: metodo, body: JSON.stringify(datos) });

/** Exógena nacional y distrital: resumen por formato, Excel para el prevalidador y reglas de conceptos validadas. */
export default function Exogena({ puede, setMensaje }) {
  const [anio, setAnio] = useState(new Date().getFullYear() - (new Date().getMonth() < 3 ? 1 : 0));
  const [d, setD] = useState(null);
  const [config, setConfig] = useState(false);
  const cargar = () => api(`/api/contabilidad/exogena/?anio=${anio}`).then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, [anio]); // eslint-disable-line react-hooks/exhaustive-deps
  if (config) return <Reglas puede={puede} setMensaje={setMensaje} cerrar={() => (setConfig(false), cargar())} />;
  const bajar = (solo) => descargar(`/api/contabilidad/exogena/?anio=${anio}&formato=xlsx${solo ? `&solo=${solo}` : ""}`, `exogena-${anio}${solo ? `-${solo}` : ""}.xlsx`)
    .catch((e) => setMensaje({ error: e.message }));
  return (
    <div className="tarjeta">
      <div className="barra-cartera"><h4>Información exógena · año gravable <input type="number" value={anio} onChange={(e) => setAnio(e.target.value)} style={{ width: 80 }} /></h4>
        <div className="acciones"><button className="secundario" onClick={() => setConfig(true)}>Conceptos y topes</button><button onClick={() => bajar()}>Descargar todo (Excel)</button></div></div>
      {d && !d.validada && <p className="error">Los conceptos y topes son los sugeridos por Kaizen y aún no están validados por el contador: revíselos en «Conceptos y topes» contra la resolución vigente antes de presentar.</p>}
      {d?.validada && <p className="aviso-ok">Conceptos validados por {d.validada_por}.</p>}
      {d && d.personas_naturales > 0 && <p className="ayuda">⚠ {d.personas_naturales} registros de personas naturales: revise que apellidos y nombres hayan quedado bien separados.</p>}
      {d && (d.formatos.length === 0 ? <p className="sub">No hay movimientos con tercero en el año.</p> : (
        <table className="tabla"><thead><tr><th>Formato</th><th>Registros</th><th>Totales</th><th /></tr></thead>
          <tbody>{d.formatos.map((f) => (
            <tr key={f.formato}><td><b>{f.formato.replace("D-", "Distrital ")}</b> · {f.nombre}</td><td>{f.registros}</td>
              <td><small>{f.columnas.map((c, i) => Number(f.totales[i]) ? `${c}: ${pesos(f.totales[i])}` : null).filter(Boolean).join(" · ")}</small></td>
              <td><button className="enlace" onClick={() => bajar(f.formato)}>Excel</button></td></tr>
          ))}</tbody></table>
      ))}
      <p className="ayuda">Nacional: Resolución DIAN 000227 de 2025 (Título 3) con sus modificaciones (Res. 000233 de 2025 y 000033 de 2026). Distrital Bogotá: según la última resolución de la Secretaría de Hacienda (año gravable 2025, Res. DDI-024115 de 2026; la del 2026 se expide a mitad de 2027). El Excel trae las columnas del formato para pasarlas al prevalidador. Lo que no supera el tope se agrupa en cuantías menores (222222222).</p>
    </div>
  );
}

function Reglas({ puede, setMensaje, cerrar }) {
  const [c, setC] = useState(null);
  useEffect(() => { api("/api/contabilidad/exogena/configuracion/").then(setC); }, []);
  if (!c) return <p>Cargando…</p>;
  const guardar = (extra = {}) => json("/api/contabilidad/exogena/configuracion/", "PUT", { mapeo: c.mapeo, topes: c.topes, ...extra })
    .then((r) => (setC({ ...c, ...r }), setMensaje({ ok: extra.validar ? "Conceptos validados." : "Guardado." }))).catch((e) => setMensaje({ error: e.message }));
  const cambiar = (i, k) => (e) => setC({ ...c, mapeo: c.mapeo.map((m, j) => (j === i ? { ...m, [k]: e.target.value } : m)) });
  return (
    <div className="tarjeta">
      <button className="enlace" onClick={cerrar}>← Exógena</button>
      <h4>Conceptos por cuenta y topes</h4>
      <p className="sub">Cada regla dice: las cuentas que empiezan por «Cuenta» van al «Formato» con el «Concepto». Gana la regla de prefijo más largo.</p>
      <table className="tabla"><thead><tr><th>Formato</th><th>Cuenta (prefijo)</th><th>Concepto</th><th /></tr></thead>
        <tbody>{c.mapeo.map((m, i) => (
          <tr key={i}><td><select value={m.formato} onChange={cambiar(i, "formato")} disabled={!puede}>{c.formatos.map((f) => <option key={f.formato} value={f.formato}>{f.formato}</option>)}</select></td>
            <td><input value={m.prefijo} onChange={cambiar(i, "prefijo")} disabled={!puede} /></td>
            <td><input value={m.concepto} onChange={cambiar(i, "concepto")} disabled={!puede} /></td>
            <td>{puede && <button className="enlace" onClick={() => setC({ ...c, mapeo: c.mapeo.filter((_, j) => j !== i) })}>Quitar</button>}</td></tr>
        ))}</tbody></table>
      {puede && <button className="enlace" onClick={() => setC({ ...c, mapeo: [...c.mapeo, { formato: "1001", prefijo: "", concepto: "" }] })}>+ regla</button>}
      <h5>Topes de cuantías menores (por debajo se agrupan)</h5>
      <div className="rejilla">{c.formatos.map((f) => (
        <label key={f.formato}>{f.formato} <input type="number" value={c.topes[f.formato] ?? 0} disabled={!puede}
          onChange={(e) => setC({ ...c, topes: { ...c.topes, [f.formato]: e.target.value } })} /></label>
      ))}</div>
      {puede && <div className="acciones">
        <button className="secundario" onClick={() => guardar()}>Guardar</button>
        <button onClick={() => guardar({ validar: true })}>Guardar y validar como contador</button>
        <button className="secundario" onClick={() => window.confirm("¿Volver a los conceptos sugeridos por Kaizen?") && guardar({ restablecer: true })}>Restablecer sugeridos</button>
      </div>}
      {c.validada_por && <p className="aviso-ok">Validada por {c.validada_por}. Cualquier cambio quita la validación hasta volver a validar.</p>}
    </div>
  );
}
