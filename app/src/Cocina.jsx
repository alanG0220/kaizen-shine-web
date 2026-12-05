import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import "./estilos/cocina.css";

/**
 * Panel de cocina: reemplaza (o acompaña) la comanda impresa. Cada zona (cocina caliente, fría, bar) ve sus pedidos
 * de la más antigua a la más nueva, con semáforo por tiempo de espera. Se actualiza solo cada 10 segundos.
 */
const BOTON = { PEN: "Empezar", IMP: "Lista ✓", LIS: "Entregada" };

function color(min, amarillo, rojo) {
  return min >= rojo ? "rojo" : min >= amarillo ? "amarillo" : "verde";
}

function pitido() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator();
    o.frequency.value = 880;
    o.connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.25);
  } catch { /* el navegador no permite sonido */ }
}

export default function Cocina() {
  const [d, setD] = useState(null);
  const [zona, setZona] = useState(() => { try { return localStorage.getItem("kaizen-zona") || ""; } catch { return ""; } });
  const [limites, setLimites] = useState({ amarillo: 10, rojo: 20 });
  const [tiempos, setTiempos] = useState(null);
  const [error, setError] = useState(null);
  const vistas = useRef(new Set());
  const cargar = () => api(`/api/pos/cocina/?zona=${zona}`).then((r) => {
    const nuevas = r.comandas.filter((c) => c.estado === "PEN" && !vistas.current.has(c.id));
    if (vistas.current.size && nuevas.length) pitido();
    r.comandas.forEach((c) => vistas.current.add(c.id));
    setD(r);
    setError(null);
  }).catch((e) => setError(e.message));
  useEffect(() => {
    vistas.current = new Set();
    cargar();
    const t = setInterval(cargar, 10000);
    return () => clearInterval(t);
  }, [zona]); // eslint-disable-line react-hooks/exhaustive-deps
  const elegirZona = (z) => { setZona(z); try { localStorage.setItem("kaizen-zona", z); } catch { /* sin almacenamiento */ } };
  const avanzar = (c) => api(`/api/pos/comandas/${c.id}/avanzar/`, { method: "POST", body: "{}" }).then(cargar).catch((e) => setError(e.message));
  if (!d) return <p className="centro">{error || "Cargando…"}</p>;
  const columnas = [["PEN", "Nuevas"], ["IMP", "En preparación"], ["LIS", "Listas para entregar"]];
  return (
    <section className="cocina">
      <div className="barra-cocina">
        <h2>Cocina</h2>
        <select value={zona} onChange={(e) => elegirZona(e.target.value)}>
          <option value="">Todas las zonas</option>
          {d.zonas.map((z) => <option key={z.id} value={z.id}>{z.nombre} · {z.punto}</option>)}
        </select>
        <label>Amarillo desde <input type="number" min="1" value={limites.amarillo} onChange={(e) => setLimites({ ...limites, amarillo: Number(e.target.value) })} /> min</label>
        <label>Rojo desde <input type="number" min="1" value={limites.rojo} onChange={(e) => setLimites({ ...limites, rojo: Number(e.target.value) })} /> min</label>
        <button className="secundario" onClick={() => api("/api/pos/cocina/tiempos/").then(setTiempos)}>Tiempos de la semana</button>
        {error && <span className="error">{error}</span>}
      </div>
      {tiempos && <p className="sub">{tiempos.length === 0 ? "Aún no hay comandas terminadas esta semana." :
        tiempos.map((t) => `${t.zona}: ${t.promedio_min} min en promedio (máx. ${t.max_min}) en ${t.comandas} comandas`).join(" · ")}</p>}
      <div className="columnas-cocina">
        {columnas.map(([estado, titulo]) => {
          const items = d.comandas.filter((c) => c.estado === estado);
          return (
            <div key={estado} className="col-cocina">
              <h3>{titulo} <small>{items.length}</small></h3>
              {items.map((c) => (
                <div key={c.id} className={`ticket ${estado === "LIS" ? "lista" : color(c.minutos, limites.amarillo, limites.rojo)}`}>
                  <div className="cabeza"><b>{c.mesa}</b><span>{c.minutos} min</span></div>
                  <small>{c.canal_nombre}{c.mesero && ` · ${c.mesero}`}{!zona && ` · ${c.zona}`}</small>
                  <ul>{c.lineas.map((l, i) => (
                    <li key={i}><b>{String(l.cantidad)} ×</b> {l.descripcion}
                      {l.selecciones.length > 0 && <div className="sel">{l.selecciones.join(", ")}</div>}
                      {l.observaciones && <div className="obs">⚠ {l.observaciones}</div>}</li>
                  ))}</ul>
                  <button onClick={() => avanzar(c)}>{BOTON[c.estado]}</button>
                </div>
              ))}
            </div>
          );
        })}
      </div>
    </section>
  );
}
