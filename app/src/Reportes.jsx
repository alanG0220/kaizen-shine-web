import { useState } from "react";
import { api, descargar } from "./api";
import { fechaLocal } from "./fechas";
import "./estilos/reportes.css";

const pesos = (v) => (v == null || v === "" ? "" : Number(v).toLocaleString("es-CO", { maximumFractionDigits: 0 }));
const numero = (v) => (v == null || v === "" ? "" : Number(v).toLocaleString("es-CO", { maximumFractionDigits: 2 }));
const fecha = (v) => (v ? new Date(`${v}T00:00:00`).toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }) : "");
const TITULOS = {
  nit: "NIT / documento", cliente: "Cliente", producto: "Producto", vendedor: "Vendedor", forma_pago: "Forma de pago",
  documentos: "Documentos", cantidad: "Cantidad", base: "Venta sin impuestos", impuestos: "Impuestos", total: "Total",
  participacion: "% part.", precio_promedio: "Precio promedio", fecha: "Fecha", fuente: "Origen", documento: "Documento",
};
const DINERO = ["base", "impuestos", "total", "precio_promedio"];
const celda = (c, v) => (DINERO.includes(c) ? pesos(v) : c === "cantidad" ? numero(v) : c === "participacion" ? (v == null ? "" : `${numero(v)} %`)
  : c === "fecha" ? fecha(v) : v);

/**
 * Catálogo de reportes por categoría (como el menú de reportes de SIIGO). Los de ventas se consultan aquí mismo;
 * los demás llevan a la pantalla donde ya existen. Solo se listan los de los módulos que la empresa tiene.
 */
const CATEGORIAS = [
  { id: "ventas", titulo: "Ventas", reportes: [
    { id: "rv:cliente", nombre: "Ventas por cliente", detalle: "Documentos, venta sin impuestos, impuestos y participación de cada cliente" },
    { id: "rv:producto", nombre: "Ventas por producto", detalle: "Cantidades, precio promedio y venta de cada producto o plato" },
    { id: "rv:vendedor", nombre: "Ventas por vendedor", detalle: "Lo vendido por cada mesero, cajero o usuario que facturó" },
    { id: "rv:cliente_producto", nombre: "Ventas por cliente y producto", detalle: "Qué compra cada cliente" },
    { id: "rv:vendedor_producto", nombre: "Ventas por vendedor y producto", detalle: "Qué vende cada vendedor" },
    { id: "rv:vendedor_cliente", nombre: "Ventas por vendedor y cliente", detalle: "A quién le vende cada vendedor" },
    { id: "rv:mes_cliente", nombre: "Comparativo mensual por cliente", detalle: "Un mes por columna, para ver quién sube y quién baja" },
    { id: "rv:mes_producto", nombre: "Comparativo mensual por producto", detalle: "Un mes por columna por producto" },
    { id: "rv:mes_vendedor", nombre: "Comparativo mensual por vendedor", detalle: "Un mes por columna por vendedor" },
    { id: "rv:documentos", nombre: "Listado de facturas y ventas", detalle: "Cada factura electrónica y venta del POS con sus totales" },
    { id: "rv:forma_pago", nombre: "Ventas por forma de pago", detalle: "Efectivo, tarjeta, pago en línea, contado y crédito" },
    { id: "rv:contable", nombre: "Ingresos por tercero (contabilidad)", detalle: "Desde los libros, mes a mes; sirve aunque se facture en SIIGO o World Office" },
    { id: "costos-restaurante", nombre: "Restaurante: food cost, ingeniería de menú y ventas por hora", detalle: "Informes de gestión del restaurante",
      ir: ["produccion", "informes"] },
    { id: "auditoria-caja", nombre: "Auditoría de caja", detalle: "Cierres de turno, faltantes y sobrantes", ir: ["auditoria-caja"] },
    { id: "ventas-pos", nombre: "Ventas importadas de otros POS", detalle: "Informe de SIIGO POS y otros sistemas, por día", ir: ["contabilidad", "ventas-pos"] },
  ] },
  { id: "terceros", titulo: "Clientes y proveedores", reportes: [
    { id: "cxc", nombre: "Cartera por cliente", detalle: "Saldos y vencimientos de clientes", ir: ["contabilidad", "cxc"] },
    { id: "cxp", nombre: "Cuentas por pagar a proveedores", detalle: "Saldos y vencimientos de proveedores", ir: ["contabilidad", "cxp"] },
    { id: "certificados", nombre: "Certificados de retención", detalle: "Retención en la fuente, IVA e ICA por tercero", ir: ["contabilidad", "certificados"] },
  ] },
  { id: "productos", titulo: "Productos e inventario", reportes: [
    { id: "existencias", nombre: "Existencias y kárdex", detalle: "Saldo y costo promedio de cada producto", ir: ["produccion", "existencias"] },
    { id: "toma", nombre: "Toma física y clasificación ABC", detalle: "Conteos, diferencias y ajustes", ir: ["produccion", "toma"] },
    { id: "recetas", nombre: "Recetas y costos", detalle: "Costo de cada receta a precio de hoy", ir: ["produccion", "recetas"] },
  ] },
  { id: "nomina", titulo: "Nómina", reportes: [
    { id: "nomina-periodos", nombre: "Nómina por periodo, desprendibles y archivo de pago", detalle: "Impresión de la nómina y envío de desprendibles",
      ir: ["nomina", "periodos"] },
    { id: "prestaciones", nombre: "Prestaciones sociales y vacaciones", detalle: "Prima, cesantías, intereses y libro de vacaciones", ir: ["nomina", "prestaciones"] },
    { id: "contratos", nombre: "Contratos y liquidaciones", detalle: "Vencimientos de contratos y liquidación final", ir: ["nomina", "contratos"] },
  ] },
  { id: "contables", titulo: "Contables", reportes: [
    { id: "balance", nombre: "Balance de prueba", detalle: "Por nivel, rango de cuentas y terceros", ir: ["contabilidad", "balance"] },
    { id: "auxiliar", nombre: "Auxiliar por cuenta y tercero", detalle: "Movimientos con saldo", ir: ["contabilidad", "auxiliar"] },
    { id: "estados", nombre: "Estados financieros", detalle: "Situación financiera y resultados comparativos", ir: ["contabilidad", "estados"] },
    { id: "libros", nombre: "Libros oficiales", detalle: "Diario y mayor y balances", ir: ["contabilidad", "libros"] },
    { id: "gerencial", nombre: "Informe gerencial", detalle: "Comparativo mes a mes, indicadores e inventario en Excel", ir: ["contabilidad", "gerencial"] },
    { id: "comprobantes", nombre: "Consulta de comprobantes", detalle: "Todos los comprobantes por tipo y fecha", ir: ["contabilidad", "libro"] },
  ] },
  { id: "tributarios", titulo: "Tributarios", reportes: [
    { id: "impuestos", nombre: "Liquidación de impuestos", detalle: "IVA, retenciones, ICA, SIMPLE e impoconsumo", ir: ["contabilidad", "impuestos"] },
    { id: "exogena", nombre: "Información exógena", detalle: "Formatos de medios magnéticos", ir: ["contabilidad", "exogena"] },
  ] },
];

const CLAVE_FAVORITOS = "kaizen.reportes.favoritos";
function leerFavoritos() {
  try { return JSON.parse(localStorage.getItem(CLAVE_FAVORITOS) || "[]"); } catch { return []; }
}

export default function Reportes({ pestanas, ir }) {
  const [abierta, setAbierta] = useState("ventas");
  const [reporte, setReporte] = useState(null);
  const [buscar, setBuscar] = useState("");
  const [favoritos, setFavoritos] = useState(leerFavoritos);
  const disponibles = new Set(pestanas.map((p) => p.id));
  const visible = (r) => !r.ir || disponibles.has(r.ir[0]);
  const coincide = (r) => !buscar || `${r.nombre} ${r.detalle}`.toLowerCase().includes(buscar.toLowerCase());
  const todos = CATEGORIAS.flatMap((c) => c.reportes);
  const categorias = [
    { id: "favoritos", titulo: "Favoritos", reportes: favoritos.map((id) => todos.find((r) => r.id === id)).filter(Boolean) },
    ...CATEGORIAS,
  ].map((c) => ({ ...c, reportes: c.reportes.filter((r) => visible(r) && coincide(r)) }))
    .filter((c) => c.reportes.length || (c.id === "favoritos" && !buscar));

  function marcar(id) {
    const nuevos = favoritos.includes(id) ? favoritos.filter((x) => x !== id) : [...favoritos, id];
    setFavoritos(nuevos);
    try { localStorage.setItem(CLAVE_FAVORITOS, JSON.stringify(nuevos)); } catch { /* sin almacenamiento */ }
  }

  function abrir(c, r) {
    const clave = `${c.id}:${r.id}`;
    if (r.ir) ir(r.ir[0], r.ir[1]);
    else setReporte(reporte === clave ? null : clave);
  }

  return (
    <section className="reportes">
      <div className="cabeza-reportes">
        <h2>Reportes</h2>
        <input className="buscar-reporte" placeholder="Buscar por: cliente, producto, cartera, nómina…" value={buscar}
          onChange={(e) => setBuscar(e.target.value)} />
      </div>
      {categorias.map((c) => {
        const abierto = buscar ? true : abierta === c.id;
        return (
          <div key={c.id} className={`categoria-reporte${abierto ? " abierta" : ""}`}>
            <button className="titulo-categoria" onClick={() => setAbierta(abierto && !buscar ? null : c.id)}>
              <span className="flecha">{abierto ? "⌄" : "›"}</span>{c.titulo}
            </button>
            {abierto && (
              <ul className="lista-reportes">
                {c.id === "favoritos" && !c.reportes.length && <li className="vacio">Marque con ☆ los reportes que más usa y quedan aquí.</li>}
                {c.reportes.map((r) => (
                  <li key={r.id}>
                    <div className={`item-reporte${reporte === `${c.id}:${r.id}` ? " activo" : ""}`}>
                      <button className="estrella" title={favoritos.includes(r.id) ? "Quitar de favoritos" : "Agregar a favoritos"}
                        onClick={() => marcar(r.id)}>{favoritos.includes(r.id) ? "★" : "☆"}</button>
                      <button className="nombre-reporte" onClick={() => abrir(c, r)}>
                        <b>{r.nombre}</b><small>{r.detalle}</small>
                      </button>
                      {r.ir && <span className="ir" title="Abre en su módulo">↗</span>}
                    </div>
                    {reporte === `${c.id}:${r.id}` && <ReporteVentas id={r.id.slice(3)} />}
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </section>
  );
}

function ReporteVentas({ id }) {
  const hoy = fechaLocal();
  const [f, setF] = useState({ desde: id.startsWith("mes_") || id === "contable" ? `${hoy.slice(0, 4)}-01-01` : `${hoy.slice(0, 8)}01`, hasta: hoy });
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const consulta = () => new URLSearchParams({ reporte: id, ...f }).toString();

  async function consultar(e) {
    e?.preventDefault();
    setError("");
    setOcupado(true);
    try { setDatos(await api(`/api/contabilidad/reportes-ventas/?${consulta()}`)); } catch (err) { setError(err.message); } finally { setOcupado(false); }
  }
  async function excel() {
    setError("");
    try { await descargar(`/api/contabilidad/reportes-ventas/?${consulta()}&formato=xlsx`, `${id}-${f.desde}-${f.hasta}.xlsx`); }
    catch (err) { setError(err.message); }
  }

  return (
    <div className="cuerpo-reporte">
      <form className="filtros-reporte" onSubmit={consultar}>
        <label>Desde<input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} required /></label>
        <label>Hasta<input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} required /></label>
        <button disabled={ocupado}>{ocupado ? "Consultando…" : "Consultar"}</button>
        <button type="button" className="secundario" onClick={excel}>Exportar a Excel</button>
      </form>
      {error && <p className="error">{error}</p>}
      {datos?.avisos?.map((a) => <p key={a} className="alerta">{a}</p>)}
      {datos && <TablaReporte datos={datos} />}
    </div>
  );
}

function TablaReporte({ datos }) {
  const cols = datos.columnas;
  const mensual = datos.tipo === "mensual";
  const t = datos.totales || {};
  if (!datos.filas.length) return <p className="vacio">Sin ventas en el rango.</p>;
  return (
    <div className="tabla-reporte">
      <table>
        <thead>
          <tr>
            {cols.map((c) => <th key={c}>{TITULOS[c]}</th>)}
            {mensual && datos.meses.map((m) => <th key={m}>{m}</th>)}
            {mensual && <th>Total</th>}
          </tr>
        </thead>
        <tbody>
          {datos.filas.map((fila, i) => (
            <tr key={i}>
              {cols.map((c) => <td key={c} className={DINERO.includes(c) || ["cantidad", "participacion", "documentos"].includes(c) ? "num" : ""}>
                {celda(c, fila[c])}</td>)}
              {mensual && fila.meses.map((v, j) => <td key={j} className="num">{pesos(v)}</td>)}
              {mensual && <td className="num"><b>{pesos(fila.total)}</b></td>}
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            {cols.map((c, i) => <td key={c} className="num">{i === 0 ? "Total" : c in t ? pesos(t[c]) : ""}</td>)}
            {mensual && t.meses.map((v, j) => <td key={j} className="num">{pesos(v)}</td>)}
            {mensual && <td className="num">{pesos(t.total)}</td>}
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
