import { useEffect, useState } from "react";
import { api } from "./api";

const pesos = (v) => (v == null ? "—" : `$ ${Math.round(Number(v)).toLocaleString("es-CO")}`);
const pct = (v) => (v == null ? "—" : `${Number(v).toLocaleString("es-CO", { maximumFractionDigits: 1 })} %`);
const num = (v) => Number(v || 0).toLocaleString("es-CO", { maximumFractionDigits: 1 });
const hoy = () => new Date().toISOString().slice(0, 10);
const inicioMes = () => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1).toISOString().slice(0, 10); };
const FORMATO = { pesos, pct, numero: num };

function Fechas({ f, setF, alCambiar }) {
  return (
    <form className="fila filtros-tablero" onSubmit={(e) => (e.preventDefault(), alCambiar())}>
      <input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} />
      <input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} />
      <button className="secundario">Ver</button>
    </form>
  );
}

function Kpi({ k }) {
  const fmt = FORMATO[k.formato] || pesos;
  return (
    <div className={`kpi-rol s-${k.semaforo || "neutro"}`}>
      <span>{k.nombre}</span><b>{fmt(k.valor)}</b>
      {k.cambio != null && <small className={Number(k.cambio) >= 0 ? "sube" : "baja"}>{Number(k.cambio) >= 0 ? "▲" : "▼"} {pct(Math.abs(k.cambio))} vs. periodo anterior</small>}
      {k.meta != null && <small>meta ≤ {pct(k.meta)}</small>}
    </div>
  );
}

function usarTablero(ruta, f) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const cargar = () => api(`${ruta}${ruta.includes("?") ? "&" : "?"}${new URLSearchParams(f)}`).then((x) => (setD(x), setError(null))).catch((e) => setError(e.message));
  return [d, error, cargar];
}

export function TableroGerente({ ir }) {
  const [f, setF] = useState({ desde: inicioMes(), hasta: hoy() });
  const [d, error, cargar] = usarTablero("/api/tableros/?rol=gerente", f);
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="centro">Cargando…</p>;
  const c = d.contable, r = d.restaurante, fl = d.flujo;
  return (
    <div className="tablero-rol">
      <Fechas f={f} setF={setF} alCambiar={cargar} />
      <div className="kpis-rol">
        {c?.kpis.map((k) => <Kpi key={k.clave} k={{ ...k, formato: "pesos", semaforo: k.cambio == null ? null : (k.bueno_si_sube ? Number(k.cambio) >= 0 : Number(k.cambio) <= 0) ? "verde" : "rojo" }} />)}
        {r && <Kpi k={{ nombre: "Prime cost", valor: r.prime_cost_pct, formato: "pct", semaforo: r.semaforo_prime, meta: d.metas.prime_cost }} />}
        {r && <Kpi k={{ nombre: "Food cost real", valor: r.food_cost_real, formato: "pct", semaforo: r.semaforo_food, meta: d.metas.food_cost }} />}
        {r && <Kpi k={{ nombre: "Punto de equilibrio", valor: r.punto_equilibrio, formato: "pesos" }} />}
      </div>
      {fl && (
        <div className="tarjeta flujo">
          <h4>Caja en los próximos 30 días</h4>
          <div className="flujo-pasos">
            <div><span>Disponible hoy</span><b>{pesos(fl.disponible)}</b></div>
            <div className="mas"><span>+ Cobros de cartera</span><b>{pesos(fl.cobros)}</b></div>
            <div className="menos"><span>− Proveedores</span><b>{pesos(fl.pagos_proveedores)}</b></div>
            <div className="menos"><span>− Pagos programados</span><b>{pesos(fl.pagos_programados)}</b></div>
            <div className={`total ${Number(fl.proyectado) < 0 ? "negativo" : ""}`}><span>= Proyectado</span><b>{pesos(fl.proyectado)}</b></div>
          </div>
        </div>
      )}
      <div className="tarjeta">
        <h4>Lo más importante hoy</h4>
        {d.alertas.length === 0 ? <p className="sub">Sin alertas.</p> : (
          <ul className="alertas-rol">{d.alertas.map((a) => (
            <li key={a.texto} className={`n-${a.nivel}`}><button className="enlace" onClick={() => ir?.(a.ir)}><b>{a.n}</b> {a.texto}</button></li>))}</ul>)}
      </div>
    </div>
  );
}

export function TableroRestaurantero({ puntos }) {
  const [f, setF] = useState({ desde: inicioMes(), hasta: hoy(), punto: "" });
  const [d, error, cargar] = usarTablero("/api/tableros/?rol=restaurantero", Object.fromEntries(Object.entries(f).filter(([, v]) => v)));
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="centro">Cargando…</p>;
  const maxHora = Math.max(...d.por_hora.map((h) => Number(h.ventas)), 1);
  const Platos = ({ titulo, lista }) => (
    <div className="tarjeta"><h4>{titulo}</h4>
      <table className="tabla"><tbody>{lista.map((p) => (
        <tr key={p.item}><td>{p.item}</td><td className="num">{num(p.unidades)} u</td><td className="num">{pesos(p.margen_total)}</td>
          <td className={`num ${Number(p.food_cost) > 35 ? "error" : ""}`}>{pct(p.food_cost)}</td></tr>))}</tbody></table></div>
  );
  return (
    <div className="tablero-rol">
      <div className="fila">
        <Fechas f={f} setF={setF} alCambiar={cargar} />
        {puntos?.length > 1 && <select value={f.punto} onChange={(e) => setF({ ...f, punto: e.target.value })}>
          <option value="">Todas las sedes</option>{puntos.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select>}
      </div>
      {d.avisos.map((a) => <p key={a} className="aviso">{a}</p>)}
      <div className="kpis-rol">{d.kpis.map((k) => <Kpi key={k.clave} k={k} />)}</div>
      <div className="dos-columnas-rol">
        <Platos titulo="Los 5 que más dejan" lista={d.mejores} />
        <Platos titulo="Los 5 que menos dejan" lista={d.peores} />
        <div className="tarjeta"><h4>Alzas de precio de compra</h4>
          {d.alzas.length === 0 ? <p className="sub">Sin alzas de 5 % o más.</p> : <ul>{d.alzas.map((a) => (
            <li key={a.producto}><b>{a.producto}</b>: {pct(a.variacion_pct)} ({pesos(a.anterior)} → {pesos(a.ultimo)})
              {a.recetas.some((x) => x.sobre_35) && <span className="error"> · recetas sobre 35 %</span>}</li>))}</ul>}</div>
        <div className="tarjeta"><h4>Mermas</h4>
          {d.mermas.length === 0 ? <p className="sub">Sin mermas registradas.</p> : <ul>{d.mermas.map((m) => <li key={m.producto}>{m.producto}: <b>{pesos(m.mermas)}</b></li>)}</ul>}</div>
        <div className="tarjeta"><h4>Ventas por hora</h4>
          {d.por_hora.map((h) => (
            <div key={h.hora} className="barra-hora"><span>{h.hora}:00</span><div><i style={{ width: `${(Number(h.ventas) / maxHora) * 100}%` }} /></div><b>{pesos(h.ventas)}</b></div>))}</div>
        <div className="tarjeta"><h4>Cocina</h4>
          {d.cocina.length === 0 ? <p className="sub">Sin comandas marcadas como listas.</p> : (
            <table className="tabla"><tbody>{d.cocina.map((c) => <tr key={c.estacion}><td>{c.estacion}</td><td className="num">{c.comandas} comandas</td>
              <td className={`num ${c.minutos_promedio > 20 ? "error" : ""}`}>{num(c.minutos_promedio)} min prom.</td></tr>)}</tbody></table>)}</div>
      </div>
    </div>
  );
}

export function TableroCaja() {
  const [d, error, cargar] = usarTablero("/api/tableros/?rol=cajero", {});
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="centro">Cargando…</p>;
  return (
    <div className="tablero-rol dos-columnas-rol">
      <div className="tarjeta"><h4>Turnos abiertos</h4>
        {d.turnos_abiertos.length === 0 ? <p className="sub">No hay turnos abiertos.</p> : (
          <table className="tabla"><tbody>{d.turnos_abiertos.map((t) => <tr key={`${t.punto}${t.abierto}`}><td>{t.punto}</td><td>{t.cajero}</td>
            <td className="num">{pesos(t.ventas)}</td><td className="num">{t.comensales} comensales</td></tr>)}</tbody></table>)}</div>
      <div className="tarjeta"><h4>Cuentas abiertas ({d.cuentas_abiertas.length})</h4>
        <table className="tabla"><tbody>{d.cuentas_abiertas.map((c) => <tr key={`${c.mesa}${c.creada}`}><td>{c.mesa || "Sin mesa"}</td><td>{c.punto}</td>
          <td className="num">{c.personas} pers.</td><td className="num">{pesos(c.total)}</td></tr>)}</tbody></table></div>
      <div className="tarjeta"><h4>Últimos cierres · diferencias {pesos(d.diferencias_10)}</h4>
        <table className="tabla"><thead><tr><th>Punto</th><th>Cajero</th><th className="num">Esperado</th><th className="num">Contado</th><th className="num">Diferencia</th></tr></thead>
          <tbody>{d.ultimos_cierres.map((c) => <tr key={`${c.punto}${c.cerrado}`}><td>{c.punto}</td><td>{c.cajero}</td><td className="num">{pesos(c.esperado)}</td>
            <td className="num">{pesos(c.contado)}</td><td className={`num ${Number(c.diferencia) ? "error" : ""}`}>{pesos(c.diferencia)}</td></tr>)}</tbody></table></div>
    </div>
  );
}

export function TableroContador({ abrirEmpresa }) {
  const [d, error, cargar] = usarTablero("/api/tableros/contador/", {});
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="centro">Cargando…</p>;
  return (
    <div className="tablero-rol">
      <div className="kpis-rol">
        <Kpi k={{ nombre: "Empresas en rojo", valor: d.en_rojo, formato: "numero", semaforo: d.en_rojo ? "rojo" : "verde" }} />
        <Kpi k={{ nombre: "Facturas por causar", valor: d.totales.por_causar, formato: "numero" }} />
        <Kpi k={{ nombre: "Obligaciones vencidas", valor: d.totales.vencidas, formato: "numero", semaforo: d.totales.vencidas ? "rojo" : "verde" }} />
        <Kpi k={{ nombre: "Vencen esta semana", valor: d.totales.esta_semana, formato: "numero" }} />
      </div>
      <table className="tabla tabla-contador">
        <thead><tr><th /><th>Empresa</th><th>Programa</th><th>Cierre {d.mes_anterior}</th><th className="num">Por causar</th>
          <th className="num">Pendientes</th><th className="num">Vencidas</th><th className="num">Esta semana</th></tr></thead>
        <tbody>{d.empresas.map((e) => (
          <tr key={e.id}><td><span className={`punto s-${e.estado}`} /></td>
            <td><button className="enlace" onClick={() => abrirEmpresa?.(e.id)}>{e.empresa}</button></td><td>{e.programa}</td>
            <td>{e.mes_anterior_cerrado == null ? "—" : e.mes_anterior_cerrado ? "Cerrado" : <span className="error">Abierto</span>}</td>
            <td className="num">{e.por_causar || ""}</td><td className="num">{e.pendientes_contables || ""}</td>
            <td className="num">{e.vencidas ? <b className="error">{e.vencidas}</b> : ""}</td><td className="num">{e.esta_semana || ""}</td></tr>))}</tbody>
      </table>
    </div>
  );
}

export function TableroGrupo() {
  const [empresas, setEmpresas] = useState([]);
  const [sel, setSel] = useState([]);
  const [f, setF] = useState({ desde: `${new Date().getFullYear()}-01-01`, hasta: hoy(), nivel: "4", eliminar: "1" });
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api("/api/tableros/contador/").then((x) => setEmpresas(x.empresas.filter((e) => e.mes_anterior_cerrado != null))).catch(() => {}); }, []);
  const consolidar = () => api(`/api/contabilidad/consolidado/?${new URLSearchParams({ ...f, empresas: sel.join(",") })}`)
    .then((x) => (setD(x), setError(null))).catch((e) => setError(e.message));
  return (
    <div className="tablero-rol">
      <p className="sub">Elija las empresas del grupo (mismo dueño o franquicias). Se suman cuenta por cuenta y, si lo marca, se eliminan los saldos entre ellas.</p>
      <div className="seleccion-grupo">{empresas.map((e) => (
        <label key={e.id} className="campo-si"><input type="checkbox" checked={sel.includes(e.id)}
          onChange={() => setSel(sel.includes(e.id) ? sel.filter((x) => x !== e.id) : [...sel, e.id])} /> {e.empresa}</label>))}</div>
      <div className="fila filtros-tablero">
        <input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} />
        <input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} />
        <select value={f.nivel} onChange={(e) => setF({ ...f, nivel: e.target.value })}><option value="1">Clase</option><option value="2">Grupo</option>
          <option value="4">Cuenta</option><option value="6">Subcuenta</option></select>
        <label className="campo-si"><input type="checkbox" checked={f.eliminar === "1"} onChange={(e) => setF({ ...f, eliminar: e.target.checked ? "1" : "" })} /> Eliminar operaciones entre empresas</label>
        <button disabled={sel.length < 2} onClick={consolidar}>Consolidar</button>
      </div>
      {error && <p className="error">{error}</p>}
      {d && (
        <>
          {d.diferencias_reciprocas.length > 0 && <p className="aviso">Las operaciones entre empresas no cruzan: {d.diferencias_reciprocas.map((x) =>
            `${x.entre.join(" ↔ ")} (${pesos(x.diferencia)})`).join("; ")}. Revise antes de eliminar.</p>}
          <div className="desplazable">
            <table className="tabla">
              <thead><tr><th>Estado</th>{d.empresas.map((e) => <th key={e.id} className="num">{e.empresa}</th>)}<th className="num">Consolidado</th></tr></thead>
              <tbody>{["activos", "pasivos", "patrimonio", "ingresos", "costos", "gastos", "utilidad"].map((k) => (
                <tr key={k} className={k === "utilidad" ? "total" : ""}><td>{d.resumen[k].nombre}</td>
                  {d.empresas.map((e) => <td key={e.id} className="num">{pesos(d.resumen[k].por_empresa[e.id] || 0)}</td>)}
                  <td className="num"><b>{pesos(d.resumen[k].consolidado)}</b></td></tr>))}</tbody>
            </table>
            <h4>Detalle por cuenta</h4>
            <table className="tabla">
              <thead><tr><th>Cuenta</th>{d.empresas.map((e) => <th key={e.id} className="num">{e.empresa}</th>)}<th className="num">Eliminación</th><th className="num">Consolidado</th></tr></thead>
              <tbody>{d.filas.map((r) => (
                <tr key={r.codigo}><td>{r.codigo} {r.nombre}</td>{d.empresas.map((e) => <td key={e.id} className="num">{pesos(r.por_empresa[e.id] || 0)}</td>)}
                  <td className="num">{Number(r.eliminacion) ? pesos(r.eliminacion) : ""}</td><td className="num"><b>{pesos(r.consolidado)}</b></td></tr>))}</tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}


