import { useEffect, useState } from "react";
import { api } from "./api";

const pesos = (v) => (v == null ? "—" : `$ ${Math.round(Number(v)).toLocaleString("es-CO")}`);
const pct = (v) => (v == null ? "—" : `${Number(v).toLocaleString("es-CO", { maximumFractionDigits: 2 })} %`);
const num = (v) => Number(v || 0).toLocaleString("es-CO", { maximumFractionDigits: 2 });
const hoy = () => new Date().toISOString().slice(0, 10);
const inicioMes = () => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1).toISOString().slice(0, 10); };
const COLOR_CLASE = { Estrella: "e-APR", "Caballo de batalla": "e-REV", Enigma: "e-REV", Perro: "e-PEN", "Sin costo": "" };

function Kpi({ titulo, valor, detalle, alerta }) {
  return (
    <div className={`kpi ${alerta ? "kpi-alerta" : ""}`}>
      <span>{titulo}</span><b>{valor}</b>{detalle && <small>{detalle}</small>}
    </div>
  );
}

function Barras({ filas, etiqueta, valor }) {
  const max = Math.max(...filas.map((f) => Number(f[valor]) || 0), 1);
  return (
    <div className="barras">
      {filas.map((f) => (
        <div key={f[etiqueta]} className="barra-fila">
          <span>{f[etiqueta]}</span>
          <div className="barra-fondo"><div className="barra-valor" style={{ width: `${(Number(f[valor]) / max) * 100}%` }} /></div>
          <b>{pesos(f[valor])}</b>
        </div>
      ))}
    </div>
  );
}

/** Informes de gestión de costos: lo que el dueño mira cada semana para decidir. */
export default function InformesCostos({ setMensaje }) {
  const [f, setF] = useState({ desde: inicioMes(), hasta: hoy(), punto: "" });
  const [d, setD] = useState(null);
  const [vista, setVista] = useState("resumen");
  const [cargando, setCargando] = useState(false);
  const cargar = () => {
    setCargando(true);
    api(`/api/inventario/informes/?${new URLSearchParams(Object.fromEntries(Object.entries(f).filter(([, v]) => v)))}`)
      .then(setD).catch((e) => setMensaje({ error: e.message })).finally(() => setCargando(false));
  };
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const r = d?.resumen;
  return (
    <div className="tarjeta informes-costos">
      <form className="fila filtros" onSubmit={(e) => (e.preventDefault(), cargar())}>
        <label>Desde<input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} /></label>
        <label>Hasta<input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} /></label>
        {d?.puntos?.length > 1 && <label>Punto<select value={f.punto} onChange={(e) => setF({ ...f, punto: e.target.value })}>
          <option value="">Todos</option>{d.puntos.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select></label>}
        <button disabled={cargando}>{cargando ? "Calculando…" : "Consultar"}</button>
      </form>
      <div className="subtabs">
        {[["resumen", "Resumen"], ["menu", "Ingeniería de menú"], ["compras", "Precios de compra"], ["inventario", "Rotación y pedido"], ["tiempo", "Ventas y cocina"]]
          .map(([id, n]) => <button key={id} type="button" className={vista === id ? "tab activa" : "tab"} onClick={() => setVista(id)}>{n}</button>)}
      </div>
      {!d ? <p className="vacio">Cargando…</p> : (
        <>
          {vista === "resumen" && (
            <>
              {r.avisos.map((a) => <p key={a} className="aviso">{a}</p>)}
              <div className="kpis">
                <Kpi titulo="Ventas netas" valor={pesos(r.ventas_netas)} detalle={`${r.cuentas} cuentas`} />
                <Kpi titulo="Comensales" valor={num(r.comensales)} detalle={`ticket ${pesos(r.ticket_comensal)} por comensal`} />
                <Kpi titulo="Food cost teórico" valor={pct(r.food_cost_teorico)} detalle={pesos(r.costo_teorico)} />
                <Kpi titulo="Food cost real" valor={pct(r.food_cost_real)} detalle={pesos(r.costo_real)} alerta={Number(r.food_cost_real) > 35} />
                <Kpi titulo="Diferencia real − teórico" valor={pesos(r.diferencia_costo)} detalle={`${pct(r.diferencia_pct)} de las ventas`}
                  alerta={Number(r.diferencia_pct) > 2} />
                <Kpi titulo="Costo laboral" valor={pct(r.costo_laboral_pct)} detalle={pesos(r.costo_laboral)} />
                <Kpi titulo="Prime cost" valor={pct(r.prime_cost_pct)} detalle="materia prima + nómina (meta: ≤ 60–65 %)" alerta={Number(r.prime_cost_pct) > 65} />
                <Kpi titulo="Punto de equilibrio" valor={pesos(r.punto_equilibrio)} detalle={`gastos fijos ${pesos(r.gastos_fijos)}`} />
              </div>
              <p className="ayuda">Costo real = inventario inicial ({pesos(r.inventario_inicial)}) + compras ({pesos(r.compras)}) − inventario final
                ({pesos(r.inventario_final)}). La diferencia con el teórico es lo que se pierde en mermas, porciones de más o faltantes.</p>
            </>
          )}
          {vista === "menu" && (
            <>
              <p className="ayuda">Popularidad × margen (método Kasavana-Smith). Margen promedio {pesos(d.menu.margen_promedio)}; un plato es popular si vende
                al menos {num(d.menu.umbral_popularidad)} unidades (70 % del promedio). Food cost a costo de materia prima de hoy.</p>
              <table className="tabla"><thead><tr><th>Plato</th><th>Categoría</th><th className="num">Unidades</th><th className="num">Precio neto</th>
                <th className="num">Costo MP</th><th className="num">Food cost</th><th className="num">Margen</th><th>Clase</th><th>Qué hacer</th></tr></thead>
                <tbody>{d.menu.platos.map((p) => (
                  <tr key={p.item}><td>{p.item}</td><td>{p.categoria}</td><td className="num">{num(p.unidades)}</td><td className="num">{pesos(p.precio_neto)}</td>
                    <td className="num">{pesos(p.costo)}</td><td className={`num ${Number(p.food_cost) > 35 ? "error" : ""}`}>{pct(p.food_cost)}</td>
                    <td className="num">{pesos(p.margen_unitario)}</td><td><span className={`estado ${COLOR_CLASE[p.clase] || ""}`}>{p.clase}</span></td><td><small>{p.consejo}</small></td></tr>))}</tbody></table>
              <h4>Por categoría</h4>
              <table className="tabla"><thead><tr><th>Categoría</th><th className="num">Ventas netas</th><th className="num">Costo MP</th><th className="num">Food cost</th></tr></thead>
                <tbody>{d.menu.categorias.map((c) => <tr key={c.categoria}><td>{c.categoria}</td><td className="num">{pesos(c.ventas)}</td>
                  <td className="num">{pesos(c.costo)}</td><td className="num">{pct(c.food_cost)}</td></tr>)}</tbody></table>
            </>
          )}
          {vista === "compras" && (
            <>
              <p className="ayuda">Último costo de compra frente al anterior y al promedio. Las alzas de {num(d.compras.alerta_pct)} % o más muestran las recetas afectadas.</p>
              <table className="tabla"><thead><tr><th>Producto</th><th>Última compra</th><th className="num">Último</th><th className="num">Anterior</th>
                <th className="num">Variación</th><th className="num">Promedio</th><th>Recetas afectadas</th></tr></thead>
                <tbody>{d.compras.productos.map((p) => (
                  <tr key={p.producto} className={p.alerta ? "fila-alerta" : ""}><td>{p.producto} <small>({p.unidad})</small></td><td>{p.fecha} {p.referencia}</td>
                    <td className="num">{pesos(p.ultimo)}</td><td className="num">{pesos(p.anterior)}</td><td className="num">{pct(p.variacion_pct)}</td>
                    <td className="num">{pesos(p.promedio)}</td>
                    <td>{p.recetas.map((x) => <div key={x.receta} className={x.sobre_35 ? "error" : ""}><small>{x.receta}: {pct(x.food_cost)}</small></div>)}</td></tr>))}</tbody></table>
            </>
          )}
          {vista === "inventario" && (
            <>
              <p className="ayuda">Rotación = costo consumido ÷ inventario promedio del periodo ({d.inventario.dias} días). Pedido sugerido para {d.inventario.cobertura_dias} días
                según el consumo diario. Mermas del periodo: <b>{pesos(d.inventario.mermas_total)}</b>.</p>
              {d.inventario.sin_movimiento.length > 0 && <p className="aviso">Sin movimiento en el periodo: {d.inventario.sin_movimiento.slice(0, 12).join(", ")}
                {d.inventario.sin_movimiento.length > 12 ? ` y ${d.inventario.sin_movimiento.length - 12} más` : ""}.</p>}
              <h4>Por grupo</h4>
              <table className="tabla"><thead><tr><th>Grupo</th><th className="num">Consumo</th><th className="num">Inventario final</th><th className="num">Rotación</th>
                <th className="num">Días de inventario</th><th className="num">Mermas</th></tr></thead>
                <tbody>{d.inventario.grupos.map((g) => <tr key={g.grupo}><td>{g.grupo}</td><td className="num">{pesos(g.consumo)}</td><td className="num">{pesos(g.valor_final)}</td>
                  <td className="num">{num(g.rotacion)}</td><td className="num">{num(g.dias_inventario)}</td><td className="num">{pesos(g.mermas)}</td></tr>)}</tbody></table>
              <h4>Por producto</h4>
              <table className="tabla"><thead><tr><th>Producto</th><th className="num">Existencia</th><th className="num">Consumo diario</th>
                <th className="num">Pedido sugerido</th><th className="num">Días de inventario</th><th className="num">Mermas</th></tr></thead>
                <tbody>{d.inventario.productos.map((p) => <tr key={p.producto}><td>{p.producto} <small>({p.unidad})</small></td>
                  <td className="num">{num(p.existencia)}</td><td className="num">{num(p.consumo_diario)}</td><td className="num"><b>{num(p.pedido_sugerido)}</b></td>
                  <td className="num">{num(p.dias_inventario)}</td><td className="num">{pesos(p.mermas)}</td></tr>)}</tbody></table>
            </>
          )}
          {vista === "tiempo" && (
            <div className="dos-columnas">
              <div><h4>Ventas por hora</h4><Barras filas={d.tiempo.por_hora.map((h) => ({ ...h, hora: `${h.hora}:00` }))} etiqueta="hora" valor="ventas" /></div>
              <div><h4>Ventas por día</h4><Barras filas={d.tiempo.por_dia} etiqueta="dia" valor="ventas" /></div>
              <div><h4>Por canal</h4>
                <table className="tabla"><thead><tr><th>Canal</th><th className="num">Ventas</th><th className="num">Part.</th><th className="num">Comensales</th>
                  <th className="num">Ticket/comensal</th><th className="num">Propinas</th></tr></thead>
                  <tbody>{d.tiempo.por_canal.map((c) => <tr key={c.canal}><td>{c.canal}</td><td className="num">{pesos(c.ventas)}</td><td className="num">{pct(c.participacion)}</td>
                    <td className="num">{num(c.comensales)}</td><td className="num">{pesos(c.ticket_comensal)}</td><td className="num">{pesos(c.propinas)}</td></tr>)}</tbody></table></div>
              <div><h4>Tiempos de cocina</h4>
                {d.tiempo.cocina.length === 0 ? <p className="vacio">Sin comandas marcadas como listas en el periodo.</p> : (
                  <table className="tabla"><thead><tr><th>Estación</th><th className="num">Comandas</th><th className="num">Promedio (min)</th><th className="num">Máximo (min)</th></tr></thead>
                    <tbody>{d.tiempo.cocina.map((c) => <tr key={c.estacion}><td>{c.estacion}</td><td className="num">{c.comandas}</td>
                      <td className="num">{num(c.minutos_promedio)}</td><td className="num">{num(c.minutos_maximo)}</td></tr>)}</tbody></table>)}</div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
