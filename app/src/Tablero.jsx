import { useEffect, useState } from "react";
import { api } from "./api";
import { TableroCaja, TableroContador, TableroGerente, TableroGrupo, TableroRestaurantero } from "./TablerosRol";
import "./estilos/tablero.css";

/** Inicio de la empresa: recordatorios, indicadores del mes contra el anterior, tendencia y ventas del POS. */
const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const corto = (v) => {
  const n = Number(v || 0), a = Math.abs(n);
  return a >= 1e9 ? `${(n / 1e9).toFixed(1)} mil M` : a >= 1e6 ? `${(n / 1e6).toFixed(1)} M` : a >= 1e3 ? `${(n / 1e3).toFixed(0)} mil` : n.toFixed(0);
};
const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

export default function Tablero({ empresa, ir }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [rol, setRol] = useState("resumen");
  useEffect(() => { api("/api/tablero/").then(setD).catch((e) => setError(e.message)); }, [empresa.id]);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="centro">Cargando…</p>;
  const m = d.modulos || [];
  const roles = [["resumen", "Resumen"], ["gerente", "Gerente"],
    ...(m.includes("POS") && m.includes("COST") ? [["restaurantero", "Restaurantero"]] : []),
    ...(m.includes("POS") ? [["caja", "Caja"]] : []), ["contador", "Contador (todas)"], ["grupo", "Grupo consolidado"]];
  return (
    <section className="tablero-inicio">
      <h2>{d.empresa} <small>al {d.hoy}</small></h2>
      <div className="roles-tablero">{roles.map(([id, n]) => (
        <button key={id} className={rol === id ? "tab activa" : "tab"} onClick={() => setRol(id)}>{n}</button>))}</div>
      {rol === "gerente" && <TableroGerente ir={ir} />}
      {rol === "restaurantero" && <TableroRestaurantero />}
      {rol === "caja" && <TableroCaja />}
      {rol === "contador" && <TableroContador />}
      {rol === "grupo" && <TableroGrupo />}
      {rol === "resumen" && <div className="rejilla-inicio">
        <aside className="tarjeta recordatorios">
          <h4>Recordatorios</h4>
          {d.recordatorios.length === 0 ? <p className="sub">Todo al día. 👌</p> : (
            <ul>{d.recordatorios.map((r) => (
              <li key={r.texto} className={`n-${r.nivel}`}><button className="enlace" onClick={() => ir(r.ir)}><b>{r.n}</b> {r.texto}</button></li>
            ))}</ul>
          )}
        </aside>
        <div className="principal">
          {d.contable && <Contable c={d.contable} />}
          {d.pos && <Pos p={d.pos} />}
          {!d.contable && !d.pos && <p className="tarjeta sub">Los indicadores aparecen cuando la empresa tiene activa la contabilidad en Kaizen o el POS.</p>}
        </div>
      </div>}
    </section>
  );
}

function Cambio({ v, buenoSiSube = true }) {
  if (v == null) return <small className="cambio">sin mes anterior</small>;
  const bueno = buenoSiSube ? v >= 0 : v <= 0;
  return <small className={`cambio ${bueno ? "bien" : "mal"}`}>{v >= 0 ? "▲" : "▼"} {Math.abs(v)} % vs. mes anterior</small>;
}

function Contable({ c }) {
  const max = Math.max(1, ...c.tendencia.flatMap((m) => [Number(m.ingresos), Number(m.gastos) + Number(m.costos)]));
  return (
    <>
      <div className="kpis-inicio">
        {c.kpis.map((k) => (
          <div key={k.clave} className="tarjeta kpi">
            <small>{k.nombre}</small><b>{pesos(k.valor)}</b><Cambio v={k.cambio} buenoSiSube={k.bueno_si_sube} />
          </div>
        ))}
        <div className="tarjeta kpi"><small>Margen neto del mes</small><b>{c.margen == null ? "—" : `${c.margen} %`}</b></div>
      </div>
      <div className="kpis-inicio">
        {c.saldos.map((s) => <div key={s.clave} className="tarjeta kpi saldo"><small>{s.nombre}</small><b>{pesos(s.valor)}</b></div>)}
      </div>
      <div className="tarjeta">
        <h4>Ingresos frente a costos y gastos · últimos 12 meses</h4>
        <svg viewBox="0 0 720 220" className="grafica" role="img" aria-label="Ingresos, costos y gastos por mes">
          {c.tendencia.map((m, i) => {
            const x = 20 + i * 58, hi = (Number(m.ingresos) / max) * 170, hg = ((Number(m.gastos) + Number(m.costos)) / max) * 170;
            const [a, mes] = m.mes.split("-");
            return (
              <g key={m.mes}>
                <title>{`${MESES[mes - 1]} ${a}: ingresos ${pesos(m.ingresos)} · costos y gastos ${pesos(Number(m.gastos) + Number(m.costos))} · utilidad ${pesos(m.utilidad)}`}</title>
                <rect x={x} y={190 - hi} width="22" height={hi} className="barra-ingreso" rx="3" />
                <rect x={x + 24} y={190 - hg} width="22" height={hg} className="barra-gasto" rx="3" />
                <text x={x + 23} y="208" textAnchor="middle">{MESES[mes - 1]}</text>
              </g>
            );
          })}
        </svg>
        <p className="leyenda"><span className="l-ingreso" /> Ingresos <span className="l-gasto" /> Costos y gastos · pase el mouse para ver cada mes</p>
      </div>
    </>
  );
}

function Pos({ p }) {
  const max = Math.max(1, ...p.ultimos_30.map((d) => Number(d.total)));
  return (
    <div className="tarjeta">
      <h4>Ventas del punto de venta</h4>
      <div className="kpis-inicio">
        <div className="kpi"><small>Hoy</small><b>{pesos(p.hoy.total)}</b><small>{p.hoy.ventas} ventas</small></div>
        <div className="kpi"><small>En lo que va del mes</small><b>{pesos(p.mes.total)}</b><Cambio v={p.cambio} /></div>
        <div className="kpi"><small>Ticket promedio</small><b>{pesos(p.ticket_promedio)}</b><small>{p.mes.n} ventas</small></div>
        <div className="kpi"><small>Propinas del mes</small><b>{pesos(p.mes.propinas)}</b></div>
      </div>
      <svg viewBox="0 0 600 120" className="grafica" role="img" aria-label="Ventas de los últimos 30 días">
        {p.ultimos_30.map((d, i) => {
          const h = (Number(d.total) / max) * 95;
          return <g key={d.dia}><title>{`${d.dia}: ${pesos(d.total)} (${d.ventas} ventas)`}</title>
            <rect x={5 + i * 19.8} y={100 - h} width="15" height={h} className="barra-ingreso" rx="2" /></g>;
        })}
        <text x="5" y="116">hace 30 días</text><text x="595" y="116" textAnchor="end">hoy · máx {corto(max)}</text>
      </svg>
    </div>
  );
}
