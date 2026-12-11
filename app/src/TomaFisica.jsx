import { useEffect, useState } from "react";
import { api, descargar, enviar } from "./api";

const pesos = (v) => (v == null ? "—" : `$ ${Math.round(Number(v)).toLocaleString("es-CO")}`);
const pct = (v) => (v == null ? "—" : `${Number(v).toLocaleString("es-CO", { maximumFractionDigits: 2 })} %`);
const num = (v) => (v == null ? "—" : Number(v).toLocaleString("es-CO", { maximumFractionDigits: 4 }));
const hoy = () => new Date().toISOString().slice(0, 10);
const haceDias = (n) => new Date(Date.now() - (n - 1) * 864e5).toISOString().slice(0, 10);

/** Clasificación ABC y toma física del inventario (conteo ciego, diferencias valorizadas, ajuste y asiento). */
export default function TomaFisica({ setMensaje }) {
  const [vista, setVista] = useState("tomas");
  return (
    <div className="tarjeta informes-costos toma-fisica">
      <div className="subtabs">
        {[["tomas", "Tomas físicas"], ["abc", "Clasificación ABC"]].map(([id, n]) => (
          <button key={id} type="button" className={vista === id ? "tab activa" : "tab"} onClick={() => setVista(id)}>{n}</button>))}
      </div>
      {vista === "abc" ? <Abc setMensaje={setMensaje} /> : <Tomas setMensaje={setMensaje} />}
    </div>
  );
}

function Abc({ setMensaje }) {
  const [f, setF] = useState({ desde: haceDias(90), hasta: hoy() });
  const [d, setD] = useState(null);
  const cargar = () => api(`/api/inventario/abc/?${new URLSearchParams(f)}`).then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <form className="fila filtros" onSubmit={(e) => (e.preventDefault(), cargar())}>
        <label>Desde<input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} /></label>
        <label>Hasta<input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} /></label>
        <button>Consultar</button>
      </form>
      <p className="ayuda">Pareto por el costo de lo que sale del inventario (ventas, producción y ensambles): <b>A</b> suma el 80 %,
        <b> B</b> el siguiente 15 % y <b>C</b> el resto y lo que no se movió. La clase dice cada cuánto contar.</p>
      {d && (
        <>
          <div className="kpis">
            {d.resumen.map((r) => (
              <div key={r.clase} className="kpi"><span>Clase {r.clase} · {r.frecuencia}</span><b>{r.productos} productos</b>
                <small>{pct(r.participacion)} de las salidas · inventario {pesos(r.valor_existencia)}</small></div>))}
          </div>
          <table className="tabla"><thead><tr><th>Clase</th><th>Producto</th><th>Grupo</th><th className="num">Salidas al costo</th>
            <th className="num">Part.</th><th className="num">Acum.</th><th className="num">Existencia</th><th className="num">Valor</th></tr></thead>
            <tbody>{d.filas.map((x) => (
              <tr key={x.id} className={x.sin_movimiento ? "fila-alerta" : ""}>
                <td><b>{x.clase}</b></td><td>{x.producto}{x.sin_movimiento && <small> · sin movimiento</small>}</td><td>{x.grupo}</td>
                <td className="num">{pesos(x.salidas)}</td><td className="num">{pct(x.participacion)}</td><td className="num">{pct(x.acumulado)}</td>
                <td className="num">{num(x.existencia)} {x.unidad}</td><td className="num">{pesos(x.valor_existencia)}</td></tr>))}
            </tbody></table>
        </>
      )}
    </>
  );
}

function Tomas({ setMensaje }) {
  const [lista, setLista] = useState(null);
  const [abierta, setAbierta] = useState(null);
  const [nueva, setNueva] = useState({ clases: [], notas: "" });
  const cargar = () => api("/api/inventario/tomas/").then(setLista).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const abrir = (id) => api(`/api/inventario/tomas/${id}/`).then(setAbierta).catch((e) => setMensaje({ error: e.message }));
  const crear = (e) => {
    e.preventDefault();
    enviar("/api/inventario/tomas/", nueva)
      .then((t) => (setMensaje({ ok: `Toma ${t.numero} abierta con ${t.lineas} productos. El teórico quedó congelado.` }), setAbierta(t), cargar()))
      .catch((x) => setMensaje({ error: x.message }));
  };
  const marcar = (c) => setNueva({ ...nueva, clases: nueva.clases.includes(c) ? nueva.clases.filter((x) => x !== c) : [...nueva.clases, c] });
  if (abierta) return <DetalleToma t={abierta} setT={setAbierta} supervisa={lista?.supervisa} setMensaje={setMensaje} volver={() => (setAbierta(null), cargar())} />;
  return (
    <>
      {lista?.supervisa && (
        <form className="fila filtros" onSubmit={crear}>
          <span>Nueva toma: </span>
          {["A", "B", "C"].map((c) => <label key={c} className="en-linea"><input type="checkbox" checked={nueva.clases.includes(c)} onChange={() => marcar(c)} /> Clase {c}</label>)}
          <label>Notas<input value={nueva.notas} onChange={(e) => setNueva({ ...nueva, notas: e.target.value })} placeholder="Ej. cierre de mes" /></label>
          <button>Congelar y abrir conteo</button>
          <small className="ayuda">Sin clases marcadas se cuenta todo el inventario.</small>
        </form>
      )}
      {!lista ? <p className="vacio">Cargando…</p> : !lista.tomas.length ? <p className="vacio">Aún no hay tomas físicas.</p> : (
        <table className="tabla"><thead><tr><th>Número</th><th>Alcance</th><th>Estado</th><th className="num">Contados</th>
          <th className="num">Faltantes</th><th className="num">Sobrantes</th><th className="num">Exactitud</th><th /></tr></thead>
          <tbody>{lista.tomas.map((t) => (
            <tr key={t.id}><td>{t.numero}</td><td>{t.alcance}</td><td>{t.estado_nombre}</td><td className="num">{t.contadas}/{t.lineas}</td>
              <td className="num">{t.ciego ? "—" : pesos(t.faltante)}</td><td className="num">{t.ciego ? "—" : pesos(t.sobrante)}</td>
              <td className="num">{t.ciego ? "—" : pct(t.exactitud)}</td>
              <td><button className="enlace" onClick={() => abrir(t.id)}>{t.estado === "CON" ? "Contar" : "Ver"}</button></td></tr>))}
          </tbody></table>
      )}
    </>
  );
}

function DetalleToma({ t, setT, supervisa, setMensaje, volver }) {
  const [conteos, setConteos] = useState({});
  const enConteo = t.estado === "CON";
  const ruta = `/api/inventario/tomas/${t.id}`;
  const fallo = (e) => setMensaje({ error: e.message });
  const guardar = () => {
    const lista = Object.entries(conteos).map(([producto, contado]) => ({ producto: Number(producto), contado }));
    if (!lista.length) return;
    enviar(`${ruta}/conteo/`, { conteos: lista }).then((x) => (setT(x), setConteos({}), setMensaje({ ok: `${lista.length} conteos guardados.` }))).catch(fallo);
  };
  const importar = (archivo) => {
    const fd = new FormData();
    fd.append("archivo", archivo);
    api(`${ruta}/importar/`, { method: "POST", body: fd }).then((x) => (setT(x), setMensaje({ ok: "Conteo cargado desde Excel." }))).catch(fallo);
  };
  const accion = (paso, pregunta, datos = {}) => {
    if (pregunta && !confirm(pregunta)) return;
    enviar(`${ruta}/${paso}/`, datos).then((x) => (setT(x), setMensaje({ ok: paso === "aplicar" ? `Toma ${x.numero} aplicada: kárdex ajustado y asiento enviado a contabilidad.` : "Listo." }))).catch(fallo);
  };
  const pendientes = Object.keys(conteos).length;
  return (
    <>
      <div className="barra">
        <h4>Toma {t.numero} · {t.alcance} · {t.estado_nombre}</h4>
        <button className="secundario" onClick={volver}>‹ Volver</button>
      </div>
      {t.ciego && <p className="ayuda">Conteo ciego: cuente lo que hay en el estante sin mirar el sistema. Si no hay nada, escriba 0.</p>}
      {!t.ciego && (
        <div className="kpis">
          <div className="kpi"><span>Contados</span><b>{t.contadas} / {t.lineas}</b></div>
          <div className={`kpi ${Number(t.faltante) ? "kpi-alerta" : ""}`}><span>Faltantes</span><b>{pesos(t.faltante)}</b><small>{t.cuenta_faltante}</small></div>
          <div className="kpi"><span>Sobrantes</span><b>{pesos(t.sobrante)}</b><small>{t.cuenta_sobrante}</small></div>
          <div className="kpi"><span>Exactitud</span><b>{pct(t.exactitud)}</b><small>productos sin diferencia</small></div>
        </div>
      )}
      {enConteo && (
        <div className="fila filtros">
          <button className="secundario" onClick={() => descargar(`${ruta}/plantilla/`, `toma-${t.numero}.xlsx`).catch(fallo)}>Plantilla Excel</button>
          <label className="en-linea">Cargar conteo <input type="file" accept=".xlsx" onChange={(e) => e.target.files[0] && importar(e.target.files[0])} /></label>
          <button disabled={!pendientes} onClick={guardar}>Guardar {pendientes || ""} conteos</button>
          {supervisa && <>
            <button disabled={t.contadas < t.lineas} title={t.contadas < t.lineas ? "Faltan productos por contar" : ""}
              onClick={() => accion("aplicar", `¿Aplicar la toma ${t.numero}? Se ajusta el kárdex y se contabilizan faltantes ${pesos(t.faltante)} y sobrantes ${pesos(t.sobrante)}. No se puede deshacer.`)}>
              Aplicar ajustes</button>
            <button className="secundario" onClick={() => accion("anular", `¿Anular la toma ${t.numero}?`)}>Anular</button>
          </>}
        </div>
      )}
      <table className="tabla"><thead><tr><th>Producto</th><th>Grupo</th>{!t.ciego && <th className="num">Teórico</th>}<th className="num">Contado</th>
        {!t.ciego && <><th className="num">Diferencia</th><th className="num">Valor</th></>}<th>Observación</th>{enConteo && supervisa && <th />}</tr></thead>
        <tbody>{t.filas.map((x) => {
          const dif = Number(x.diferencia);
          return (
            <tr key={x.producto_id} className={!t.ciego && x.diferencia != null && dif !== 0 ? "fila-alerta" : ""}>
              <td>{x.producto} <small>{x.codigo}</small></td><td>{x.grupo}</td>
              {!t.ciego && <td className="num">{num(x.teorico)} {x.unidad}</td>}
              <td className="num">{enConteo
                ? <input className="cantidad" inputMode="decimal" value={conteos[x.producto_id] ?? (x.contado ?? "")}
                    onChange={(e) => setConteos({ ...conteos, [x.producto_id]: e.target.value })} />
                : num(x.contado)} {x.unidad}</td>
              {!t.ciego && <><td className="num">{x.diferencia == null ? "—" : num(x.diferencia)}</td><td className="num">{pesos(x.valor_diferencia)}</td></>}
              <td>{x.observacion}</td>
              {enConteo && supervisa && <td><button className="enlace" onClick={() => accion("quitar", `¿Quitar ${x.producto} de la toma?`, { producto: x.producto_id })}>Quitar</button></td>}
            </tr>);
        })}</tbody></table>
    </>
  );
}
