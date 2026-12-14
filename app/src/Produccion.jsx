import { Fragment, useEffect, useMemo, useState } from "react";
import { api, enviar } from "./api";
import InformesCostos from "./InformesCostos";
import TomaFisica from "./TomaFisica";
import "./estilos/produccion.css";

const pesos = (v) =>
  Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const num = (v) => Number(v || 0).toLocaleString("es-CO", { maximumFractionDigits: 3 });
const ESTADOS = [
  { id: "", nombre: "Todas" },
  { id: "PLA", nombre: "Planeadas" },
  { id: "PRO", nombre: "En proceso" },
  { id: "TER", nombre: "Terminadas" },
  { id: "ANU", nombre: "Anuladas" },
];
const TOLERANCIA = 5; // % de desviación frente a la receta estándar que se marca

/**
 * Producción en cocina: la orden nace con la receta estándar; al iniciarla se registran las cantidades
 * realmente usadas (rendimientos) y al terminarla la cantidad obtenida. Las desviaciones y la merma
 * quedan medidas, y el inventario pasa de materia prima a en proceso y a producto terminado.
 */
export default function Produccion({ empresa, inicial }) {
  const [vista, setVista] = useState(inicial || "ordenes");
  const [mensaje, setMensaje] = useState(null);
  const [recarga, setRecarga] = useState(0);
  const listo = (texto) => (setMensaje({ ok: texto }), setRecarga((n) => n + 1));

  return (
    <section className="produccion">
      <div className="barra">
        <h2>Producción</h2>
        <nav className="subtabs">
          {[["ordenes", "Órdenes"], ["nueva", "Nueva orden"], ["ensamble", "Ensamble"], ["recetas", "Recetas y costos"], ["existencias", "Existencias"], ["toma", "Toma física y ABC"], ["informes", "Informes"]].map(([id, n]) => (
            <button key={id} className={vista === id ? "tab activa" : "tab"} onClick={() => (setVista(id), setMensaje(null))}>{n}</button>
          ))}
        </nav>
      </div>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}
      {vista === "ordenes" && <Ordenes key={`${empresa.id}-${recarga}`} setMensaje={setMensaje} />}
      {vista === "nueva" && <NuevaOrden empresa={empresa} setMensaje={setMensaje}
        alCrear={(o) => (listo(`Orden ${o.numero} creada con la receta estándar.`), setVista("ordenes"))} />}
      {vista === "ensamble" && <Ensamble empresa={empresa} setMensaje={setMensaje}
        alCrear={(o) => (listo(`Ensamble ${o.numero}: ${num(o.cantidad_real)} ${o.unidad} de ${o.producto}.`), setVista("ordenes"))} />}
      {vista === "recetas" && <Recetas key={recarga} empresa={empresa} setMensaje={setMensaje} listo={listo} />}
      {vista === "informes" && <InformesCostos setMensaje={setMensaje} />}
      {vista === "toma" && <TomaFisica setMensaje={setMensaje} />}
      {vista === "existencias" && <Existencias key={recarga} empresa={empresa} setMensaje={setMensaje} listo={listo} />}
    </section>
  );
}

/** Recetas con su costo y % de costo sobre el precio de carta; importación del Excel de recetas. */
function Recetas({ empresa, setMensaje, listo }) {
  const [lista, setLista] = useState(null);
  const [resultado, setResultado] = useState(null);
  const [subiendo, setSubiendo] = useState(false);
  const [filtro, setFiltro] = useState("PLA");
  const [abierta, setAbierta] = useState(null);
  const [fichas, setFichas] = useState({});
  useEffect(() => { api("/api/inventario/recetas/").then(setLista).catch((e) => setMensaje({ error: e.message })); }, []);
  const puede = ["Administrador", "Contador"].includes(empresa.rol);

  async function importar(archivo) {
    if (!archivo) return;
    setSubiendo(true);
    setResultado(null);
    try {
      const fd = new FormData();
      fd.append("archivo", archivo);
      const r = await api("/api/inventario/importar-recetas/", { method: "POST", body: fd });
      setResultado(r);
      listo(`Recetas: ${r.recetas_creadas.length} nuevas y ${r.recetas_actualizadas.length} actualizadas. Ingredientes: ${r.productos_creados.length} nuevos.`);
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setSubiendo(false);
    }
  }

  function desplegar(r) {
    if (abierta === r.id) return setAbierta(null);
    setAbierta(r.id);
    if (!fichas[r.id]) api(`/api/inventario/recetas/${r.id}/costeo/`)
      .then((f) => setFichas((x) => ({ ...x, [r.id]: f })))
      .catch((e) => setFichas((x) => ({ ...x, [r.id]: { error: e.message } })));
  }

  if (!lista) return <p className="vacio">Cargando recetas…</p>;
  const visibles = lista.filter((r) => !filtro || r.tipo_codigo === filtro);
  const alerta = (pct) => pct != null && Number(pct) > 35;
  return (
    <div className="tarjeta recetas-costos">
      <div className="barra-recetas">
        <nav className="subtabs">
          {[["PLA", "Platos"], ["PRE", "Subrecetas"], ["", "Todas"]].map(([id, n]) => (
            <button key={id} className={filtro === id ? "tab activa" : "tab"} onClick={() => setFiltro(id)}>{n}</button>
          ))}
        </nav>
        {puede && (
          <label className="boton-archivo">{subiendo ? "Importando…" : "Importar Excel de recetas"}
            <input type="file" accept=".xlsx,.xlsm" hidden disabled={subiendo} onChange={(e) => importar(e.target.files[0])} />
          </label>
        )}
      </div>
      <p className="ayuda">Formato con la hoja BASE INGREDIENTES y una hoja por plato o subreceta («SUB-…»). Se puede volver a importar: actualiza sin duplicar.</p>
      {resultado && (resultado.errores.length > 0 || resultado.avisos.length > 0) && (
        <details open className="resultado-importacion">
          <summary>{resultado.errores.length} por corregir · {resultado.avisos.length} avisos</summary>
          <ul>{resultado.errores.map((x, i) => <li key={`e${i}`} className="error">{x}</li>)}
            {resultado.avisos.map((x, i) => <li key={`a${i}`}>{x}</li>)}</ul>
        </details>
      )}
      {visibles.length === 0 ? <p className="sub">No hay recetas.</p> : (
        <table className="tabla">
          <thead><tr><th>Código</th><th>Receta</th><th className="num">Costo porción</th><th className="num">Precio carta</th><th className="num">% costo</th></tr></thead>
          <tbody>
            {visibles.map((r) => (
              <Fragment key={r.id}>
              <tr className={abierta === r.id ? "fila-receta abierta" : "fila-receta"} onClick={() => desplegar(r)} title="Clic para ver la receta">
                <td><span className="flecha-receta">{abierta === r.id ? "▾" : "▸"}</span> {r.codigo}</td>
                <td>{r.nombre}{r.error && <><br /><small className="error">{r.error}</small></>}
                  {r.avisos?.length > 0 && <><br /><small className="sub">{r.avisos.join(" · ")}</small></>}</td>
                <td className="num">{r.error ? "—" : pesos(r.costo_porcion)}</td>
                <td className="num">{r.precio_carta ? pesos(r.precio_carta) : "—"}</td>
                <td className={alerta(r.costo_pct_carta) ? "num alto" : "num"}>{r.costo_pct_carta != null ? `${Number(r.costo_pct_carta).toFixed(1)} %` : "—"}</td>
              </tr>
              {abierta === r.id && (
                <tr className="detalle-receta"><td colSpan={5}><FichaReceta ficha={fichas[r.id]} /></td></tr>
              )}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
      <p className="ayuda">El % de costo es materia prima sobre el precio de carta sin impoconsumo. En rojo, los platos por encima del 35 %.</p>
    </div>
  );
}

/** Ingredientes de la receta con cantidades, rendimiento y costo (se despliega al hacer clic en la receta). */
function FichaReceta({ ficha }) {
  if (!ficha) return <p className="sub">Cargando la receta…</p>;
  if (ficha.error) return <p className="error">{ficha.error}</p>;
  const n = (v) => (v == null ? "—" : Number(v).toLocaleString("es-CO", { maximumFractionDigits: 3 }));
  return (
    <div className="ficha-receta">
      <table className="tabla">
        <thead><tr><th>Ingrediente</th><th>Unidad</th><th className="num">Cantidad bruta</th><th className="num">Cantidad neta</th>
          <th className="num">Rendimiento</th><th className="num">Costo unitario</th><th className="num">Costo</th></tr></thead>
        <tbody>
          {ficha.lineas.map((l, i) => (
            <tr key={i}>
              <td>{l.ingrediente}</td><td>{l.unidad}</td><td className="num">{n(l.bruto)}</td><td className="num">{n(l.neto)}</td>
              <td className="num">{l.rendimiento != null ? `${(Number(l.rendimiento) * 100).toFixed(0)} %` : "—"}</td>
              <td className="num">{pesos(l.costo_unitario)}{l.unidad_costo ? ` / ${l.unidad_costo}` : ""}</td>
              <td className="num">{pesos(l.costo)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr><td colSpan={6}>Materia prima</td><td className="num">{pesos(ficha.subtotal)}</td></tr>
          {Number(ficha.adicionales) > 0 && <tr><td colSpan={6}>Adicionales</td><td className="num">{pesos(ficha.adicionales)}</td></tr>}
          {Number(ficha.cif) > 0 && <tr><td colSpan={6}>Costos indirectos</td><td className="num">{pesos(ficha.cif)}</td></tr>}
          <tr><td colSpan={6}><b>Total receta · {n(ficha.porciones)} porción(es)</b></td><td className="num"><b>{pesos(ficha.total)}</b></td></tr>
          <tr><td colSpan={6}>Costo por porción · precio sugerido {pesos(ficha.precio_sugerido)}</td><td className="num">{pesos(ficha.costo_porcion)}</td></tr>
        </tfoot>
      </table>
      {ficha.avisos?.length > 0 && <p className="sub">{ficha.avisos.join(" · ")}</p>}
    </div>
  );
}

function Ordenes({ setMensaje }) {
  const [estado, setEstado] = useState("");
  const [ordenes, setOrdenes] = useState([]);
  const [abierta, setAbierta] = useState(null);

  useEffect(() => {
    api(`/api/inventario/produccion/${estado ? `?estado=${estado}` : ""}`).then(setOrdenes).catch((e) => setMensaje({ error: e.message }));
  }, [estado]);

  const actualizar = (o) => {
    setOrdenes((os) => os.map((x) => (x.id === o.id ? o : x)));
    setAbierta(o);
  };

  return (
    <div className="ordenes-produccion">
      <div className="categorias">
        {ESTADOS.map((e) => (
          <button key={e.id} className={estado === e.id ? "tab activa" : "tab"} onClick={() => setEstado(e.id)}>{e.nombre}</button>
        ))}
      </div>
      <div className="dos-columnas">
        <table className="tabla">
          <thead>
            <tr><th>Orden</th><th>Producto</th><th className="num">Planeado</th><th className="num">Obtenido</th><th className="num">Merma</th><th className="num">Costo real</th><th>Estado</th></tr>
          </thead>
          <tbody>
            {ordenes.map((o) => (
              <tr key={o.id} className={abierta?.id === o.id ? "clic abierta" : "clic"} onClick={() => setAbierta(o)}>
                <td><b>{o.numero}</b><br /><small className="sub">{o.tipo}</small></td>
                <td>{o.producto}</td>
                <td className="num">{num(o.cantidad_planeada)} {o.unidad}</td>
                <td className="num">{o.cantidad_real == null ? "—" : `${num(o.cantidad_real)} ${o.unidad}`}</td>
                <td className={`num ${Number(o.merma_pct) > TOLERANCIA ? "error" : ""}`}>{o.merma_pct == null ? "—" : `${num(o.merma_pct)} %`}</td>
                <td className="num">{Number(o.costo_real) ? pesos(o.costo_real) : Number(o.costo_estandar) ? pesos(o.costo_estandar) : "—"}</td>
                <td><span className={`pildora p-${o.estado}`}>{o.estado_nombre}</span></td>
              </tr>
            ))}
            {ordenes.length === 0 && <tr><td colSpan="7" className="vacio">No hay órdenes en este estado.</td></tr>}
          </tbody>
        </table>
        {abierta && <DetalleOrden key={`${abierta.id}-${abierta.estado}`} orden={abierta} actualizar={actualizar} setMensaje={setMensaje} cerrar={() => setAbierta(null)} />}
      </div>
    </div>
  );
}

function DetalleOrden({ orden, actualizar, setMensaje, cerrar }) {
  const [usadas, setUsadas] = useState(Object.fromEntries(orden.componentes.map((c) => [c.id, String(Number(c.cantidad ?? c.cantidad_estandar))])));
  const [real, setReal] = useState(String(Number(orden.cantidad_planeada)));
  const [avisos, setAvisos] = useState([]);
  const [trabajando, setTrabajando] = useState(false);

  async function paso(nombre, datos, ok) {
    setTrabajando(true);
    setMensaje(null);
    try {
      const o = await enviar(`/api/inventario/produccion/${orden.id}/${nombre}/`, datos);
      setAvisos(o.avisos || []);
      actualizar(o);
      setMensaje({ ok });
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setTrabajando(false);
    }
  }

  const desviacion = (c) => {
    const est = Number(c.cantidad_estandar);
    const usa = orden.estado === "PLA" ? Number(usadas[c.id] || 0) : Number(c.cantidad);
    return est ? ((usa - est) / est) * 100 : 0;
  };
  const merma = orden.estado === "PRO" && Number(real) > 0 ? ((Number(orden.cantidad_planeada) - Number(real)) / Number(orden.cantidad_planeada)) * 100 : null;

  return (
    <aside className="tarjeta detalle-orden">
      <div className="barra">
        <h3>{orden.numero} · {orden.producto}</h3>
        <button className="cerrar-detalle" onClick={cerrar} title="Cerrar">✕</button>
      </div>
      <p className="sub">
        {orden.receta ? `Receta: ${orden.receta} · ` : ""}Planeado {num(orden.cantidad_planeada)} {orden.unidad}{Number(orden.costo_estandar) ? ` · costo estándar ${pesos(orden.costo_estandar)}` : ""}
      </p>
      {orden.estado === "PLA" && <p className="ayuda">Ajuste las cantidades que realmente va a usar (rendimientos). Las diferencias de más de {TOLERANCIA} % quedan marcadas.</p>}
      <table className="tabla">
        <thead>
          <tr><th>Componente</th><th className="num">Estándar</th><th className="num">Usado</th><th className="num">Desviación</th></tr>
        </thead>
        <tbody>
          {orden.componentes.map((c) => {
            const d = desviacion(c);
            return (
              <tr key={c.id}>
                <td>{c.producto}</td>
                <td className="num">{num(c.cantidad_estandar)} {c.unidad}</td>
                <td className="num">
                  {orden.estado === "PLA" ? (
                    <input className="cantidad" type="number" min="0" step="any" value={usadas[c.id]} onChange={(e) => setUsadas({ ...usadas, [c.id]: e.target.value })} />
                  ) : `${num(c.cantidad)} ${c.unidad}`}
                </td>
                <td className={`num ${Math.abs(d) > TOLERANCIA ? "error" : ""}`}>{d ? `${d > 0 ? "+" : ""}${num(d)} %` : "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {orden.estado === "PLA" && (
        <div className="acciones">
          <button className="secundario" disabled={trabajando} onClick={() => paso("anular", {}, `Orden ${orden.numero} anulada.`)}>Anular</button>
          <button disabled={trabajando} onClick={() => {
            const ajustes = Object.fromEntries(orden.componentes.filter((c) => Number(usadas[c.id]) !== Number(c.cantidad_estandar)).map((c) => [c.id, usadas[c.id]]));
            paso("iniciar", { ajustes }, "Producción iniciada: los ingredientes pasaron a inventario en proceso.");
          }}>Iniciar producción</button>
        </div>
      )}
      {orden.estado === "PRO" && (
        <div className="terminar">
          <label>Cantidad obtenida ({orden.unidad})
            <input type="number" min="0" step="any" value={real} onChange={(e) => setReal(e.target.value)} />
          </label>
          {merma != null && <p className={merma > TOLERANCIA ? "error" : "sub"}>Merma: {num(merma)} %</p>}
          <button disabled={trabajando || !(Number(real) > 0)} onClick={() => paso("terminar", { cantidad_real: real }, "Producción terminada: el producto entró al inventario.")}>Terminar producción</button>
        </div>
      )}
      {orden.estado === "TER" && (
        <dl className="totales">
          <dt>Obtenido</dt><dd>{num(orden.cantidad_real)} {orden.unidad}</dd>
          <dt>Merma</dt><dd className={Number(orden.merma_pct) > TOLERANCIA ? "error" : ""}>{num(orden.merma_pct)} %</dd>
          <dt>Costo estándar</dt><dd>{pesos(orden.costo_estandar)}</dd>
          <dt>Costo real</dt><dd>{pesos(orden.costo_real)}</dd>
          <dt className="total">Costo por {orden.unidad}</dt><dd className="total">{pesos(orden.costo_unitario)}</dd>
        </dl>
      )}
      {avisos.map((a, i) => <p key={i} className="alerta">{a}</p>)}
      {orden.asiento.length > 0 && (
        <details>
          <summary>Asiento contable</summary>
          <table className="tabla">
            <tbody>
              {orden.asiento.map((a, i) => (
                <tr key={i}><td>{a.cuenta || "Sin cuenta"}<br /><small className="sub">{a.descripcion}</small></td>
                  <td className="num">{Number(a.debito) ? pesos(a.debito) : ""}</td><td className="num">{Number(a.credito) ? pesos(a.credito) : ""}</td></tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </aside>
  );
}

function NuevaOrden({ empresa, setMensaje, alCrear }) {
  const [recetas, setRecetas] = useState(null);
  const [receta, setReceta] = useState("");
  const [cantidad, setCantidad] = useState("");
  const [notas, setNotas] = useState("");

  useEffect(() => {
    api("/api/inventario/recetas/").then(setRecetas).catch((e) => setMensaje({ error: e.message }));
  }, [empresa.id]);

  const producibles = (recetas || []).filter((r) => r.produce);
  const elegida = producibles.find((r) => String(r.id) === receta);

  async function crear(e) {
    e.preventDefault();
    try {
      alCrear(await enviar("/api/inventario/produccion/", { receta, cantidad, notas }));
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }

  if (!recetas) return <p className="vacio">Cargando recetas…</p>;
  return (
    <form className="tarjeta formulario" onSubmit={crear}>
      <h3>Nueva orden de producción</h3>
      <p className="ayuda">La orden se crea igual a la receta estándar. Al iniciarla podrá ajustar las cantidades reales.</p>
      {producibles.length === 0 && <p className="alerta">Ninguna receta se puede producir todavía. Las subrecetas (SUB-…) quedan listas para producir al cargar las recetas en Administración › Cargas masivas › Recetas.</p>}
      <label>Receta
        <select required value={receta} onChange={(e) => setReceta(e.target.value)}>
          <option value="">Elija la receta…</option>
          {producibles.map((r) => <option key={r.id} value={r.id}>{r.codigo} {r.nombre} → {r.produce.nombre}</option>)}
        </select>
      </label>
      {elegida && <p className="sub">Produce <b>{elegida.produce.nombre}</b> ({elegida.produce.clase}){elegida.costo_porcion ? ` · costo por porción ${pesos(elegida.costo_porcion)}` : ""}</p>}
      <label>Cantidad a producir{elegida ? ` (${elegida.produce.unidad})` : ""}
        <input required type="number" min="0" step="any" value={cantidad} onChange={(e) => setCantidad(e.target.value)} />
      </label>
      <label>Notas<input value={notas} onChange={(e) => setNotas(e.target.value)} placeholder="Opcional: turno, responsable…" /></label>
      <button disabled={!receta || !(Number(cantidad) > 0)}>Crear orden</button>
    </form>
  );
}

function useProductos(empresa, setMensaje) {
  const [productos, setProductos] = useState([]);
  useEffect(() => {
    api("/api/inventario/existencias/?todos=1").then(setProductos).catch((e) => setMensaje({ error: e.message }));
  }, [empresa.id]);
  return productos;
}

function Ensamble({ empresa, setMensaje, alCrear }) {
  const productos = useProductos(empresa, setMensaje);
  const [resultado, setResultado] = useState("");
  const [cantidad, setCantidad] = useState("1");
  const [componentes, setComponentes] = useState([{ producto: "", cantidad: "" }]);
  const editar = (i, campo, v) => setComponentes(componentes.map((c, j) => (j === i ? { ...c, [campo]: v } : c)));
  const costo = useMemo(() => componentes.reduce((s, c) => {
    const p = productos.find((x) => String(x.id) === c.producto);
    return s + (p ? Number(p.costo_promedio) * Number(c.cantidad || 0) : 0);
  }, 0), [componentes, productos]);

  async function crear(e) {
    e.preventDefault();
    try {
      alCrear(await enviar("/api/inventario/ensamble/", { producto: resultado, cantidad, componentes: componentes.filter((c) => c.producto && c.cantidad) }));
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }

  const opcion = (p) => <option key={p.id} value={p.id}>{p.codigo} {p.nombre} · {num(p.existencia)} {p.unidad}</option>;
  return (
    <form className="tarjeta formulario" onSubmit={crear}>
      <h3>Ensamble</h3>
      <p className="ayuda">Arma un producto terminado, una subreceta o una mercancía para la venta con otros que ya están en inventario
        (ej. combo, kit, salsa base). Los componentes salen al costo promedio y el resultado entra con ese costo.</p>
      <label>Producto que se arma
        <select required value={resultado} onChange={(e) => setResultado(e.target.value)}>
          <option value="">Elija…</option>
          {["PT", "PP", "RV"].map((cl) => {
            const grupo = productos.filter((p) => p.clase_codigo === cl);
            return grupo.length > 0 && <optgroup key={cl} label={{ PT: "Producto terminado", PP: "Subrecetas (en proceso)", RV: "Mercancía para la venta" }[cl]}>{grupo.map(opcion)}</optgroup>;
          })}
        </select>
      </label>
      <label>Cantidad<input required type="number" min="0" step="any" value={cantidad} onChange={(e) => setCantidad(e.target.value)} /></label>
      <h4>Componentes por unidad</h4>
      {componentes.map((c, i) => (
        <div key={i} className="fila">
          <select value={c.producto} onChange={(e) => editar(i, "producto", e.target.value)}>
            <option value="">Componente…</option>
            {productos.filter((p) => String(p.id) !== resultado).map(opcion)}
          </select>
          <input className="cantidad" type="number" min="0" step="any" placeholder="Cantidad" value={c.cantidad} onChange={(e) => editar(i, "cantidad", e.target.value)} />
          {componentes.length > 1 && <button type="button" className="quitar" onClick={() => setComponentes(componentes.filter((_, j) => j !== i))}>×</button>}
        </div>
      ))}
      <button type="button" className="secundario" onClick={() => setComponentes([...componentes, { producto: "", cantidad: "" }])}>+ Componente</button>
      <p className="sub">Costo estimado por unidad: <b>{pesos(costo)}</b> · total {pesos(costo * Number(cantidad || 0))}</p>
      <button disabled={!resultado || !componentes.some((c) => c.producto && Number(c.cantidad) > 0)}>Ensamblar</button>
    </form>
  );
}

/** Carga de saldos iniciales desde el informe de World Office: vista previa y confirmación. */
function SaldosWO({ setMensaje, listo }) {
  const [archivo, setArchivo] = useState(null);
  const [vista, setVista] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  async function enviar(registrar) {
    setOcupado(true);
    try {
      const fd = new FormData();
      fd.append("archivo", archivo);
      if (registrar) fd.append("registrar", "1");
      const r = await api("/api/inventario/importar-saldos-wo/", { method: "POST", body: fd });
      setVista(r);
      if (registrar && r.registrados) listo(`Saldos iniciales cargados: ${r.registrados} productos por ${pesos(r.valor_total)}.`);
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setOcupado(false);
    }
  }
  return (
    <details className="tarjeta saldos-wo">
      <summary>Cargar saldos iniciales desde World Office</summary>
      <p className="ayuda">En World Office: Inventarios → «Saldo de productos y valoración de inventarios» a la fecha de corte, exportado a Excel.
        Cada producto entra al kárdex con su cantidad y costo; los que no existen se crean en el catálogo con su grupo.</p>
      <input type="file" accept=".xlsx" onChange={(e) => (setArchivo(e.target.files[0]), setVista(null))} />
      <button disabled={!archivo || ocupado} onClick={() => enviar(false)}>Vista previa</button>
      {vista && (
        <div className="vista-wo">
          <p><b>{vista.empresa}</b> · {vista.fecha} · {vista.filas} productos ({vista.productos_reconocidos} ya en el catálogo, {vista.productos_nuevos.length} nuevos)</p>
          <p>Valor total: <b>{pesos(vista.valor_total)}</b> · {Object.entries(vista.por_clase).map(([k, v]) => `${k}: ${pesos(v)}`).join(" · ")}</p>
          {vista.errores.map((x, i) => <p key={i} className="error">{x}</p>)}
          {vista.omitidos.length > 0 && <details><summary>{vista.omitidos.length} omitidos</summary><ul>{vista.omitidos.map((x, i) => <li key={i}>{x}</li>)}</ul></details>}
          {vista.registrados > 0 ? <p className="aviso-ok">Registrados {vista.registrados} productos en el kárdex.</p> : vista.errores.length === 0 && (
            <button disabled={ocupado} onClick={() => confirm("¿Cargar estos saldos al kárdex? Solo se hace una vez por empresa.") && enviar(true)}>
              {ocupado ? "Cargando…" : "Cargar saldos"}</button>
          )}
        </div>
      )}
    </details>
  );
}

function Existencias({ empresa, setMensaje, listo }) {
  const [filas, setFilas] = useState(null);
  const [clase, setClase] = useState("");
  const [buscar, setBuscar] = useState("");
  useEffect(() => {
    api("/api/inventario/existencias/").then(setFilas).catch(() => setFilas([]));
  }, []);
  if (!filas) return <p className="vacio">Cargando…</p>;
  const clases = [...new Set(filas.map((f) => f.clase))];
  const visibles = filas.filter((f) => (!clase || f.clase === clase) && (!buscar || `${f.codigo} ${f.nombre}`.toLowerCase().includes(buscar.toLowerCase())));
  const total = visibles.reduce((s, f) => s + Number(f.valor), 0);
  return (
    <div className="existencias">
      {["Administrador", "Contador"].includes(empresa.rol) && <SaldosWO setMensaje={setMensaje} listo={listo} />}
      <div className="fila">
        <input value={buscar} onChange={(e) => setBuscar(e.target.value)} placeholder="Buscar producto o código" />
        <select value={clase} onChange={(e) => setClase(e.target.value)}>
          <option value="">Todas las clases</option>
          {clases.map((c) => <option key={c}>{c}</option>)}
        </select>
        <span className="sub">Valor del inventario: <b>{pesos(total)}</b></span>
      </div>
      <table className="tabla">
        <thead><tr><th>Código</th><th>Producto</th><th>Clase</th><th className="num">Existencia</th><th className="num">Costo promedio</th><th className="num">Valor</th></tr></thead>
        <tbody>
          {visibles.map((f) => (
            <tr key={f.id} className={f.negativa ? "sin-cuenta" : ""}>
              <td>{f.codigo}</td><td>{f.nombre}{f.negativa && <small className="error"> · existencia negativa</small>}</td><td>{f.clase}</td>
              <td className="num">{num(f.existencia)} {f.unidad}</td><td className="num">{pesos(f.costo_promedio)}</td><td className="num">{pesos(f.valor)}</td>
            </tr>
          ))}
          {visibles.length === 0 && <tr><td colSpan="6" className="vacio">Sin movimientos de inventario todavía.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
