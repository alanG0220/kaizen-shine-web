import { useEffect, useState } from "react";
import { api, descargar, descargarPost } from "./api";
import { LiquidacionImpuestos } from "./Impuestos";
import Exogena from "./Exogena";
import "./estilos/contabilidad.css";
import { fechaLocal } from "./fechas";
import { NuevoSoporte } from "./FacturacionElectronica";

const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
const fecha = (v) => (v ? new Date(`${v}T00:00:00`).toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }) : "");
const hoyISO = () => fechaLocal();
const inicioAnio = () => `${new Date().getFullYear()}-01-01`;
const inicioMes = () => hoyISO().slice(0, 8) + "01";
const MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
const json = (ruta, metodo, datos) => api(ruta, { method: metodo, body: JSON.stringify(datos) });

/** Menú de Contabilidad por grupos: cada botón abre sus opciones (así el menú no crece con cada módulo). */
const GRUPOS_CONTABLES = [
  { id: "comprobantes", titulo: "Comprobantes", detalle: "Registrar y consultar",
    opciones: [["accesos", "Crear"], ["libro", "Consultar comprobantes"], ["nuevo", "Registro"]] },
  { id: "tesoreria", titulo: "Cartera y bancos", detalle: "Cobros, pagos y conciliación",
    opciones: [["cxc", "Cartera"], ["cxp", "Proveedores"], ["pagos", "Pagos programados"], ["recaudos", "Tarjetas y plataformas"],
      ["conciliacion", "Conciliación bancaria"]] },
  { id: "informes", titulo: "Informes", detalle: "Balance, auxiliares y estados",
    opciones: [["balance", "Balance de prueba"], ["auxiliar", "Auxiliar"], ["estados", "Estados financieros"], ["libros", "Libros"],
      ["gerencial", "Informe gerencial"]] },
  { id: "tributario", titulo: "Tributario", detalle: "Impuestos, certificados y exógena",
    opciones: [["impuestos", "Liquidación de impuestos"], ["certificados", "Certificados de retención"], ["exogena", "Exógena"]] },
  { id: "configuracion", titulo: "Configuración", detalle: "Importar, plan de cuentas y cierre",
    opciones: [["saldos", "Saldos iniciales y arranque"], ["ventas-pos", "Importación de ingresos"], ["plan", "Plan de cuentas"], ["activos", "Activos fijos"],
      ["cierre", "Cierre de meses"]] },
];

/** Libro contable de la empresa: comprobantes, balance de prueba, auxiliares, cierre de meses. Los saldos iniciales y la migración están en Administración › Cargas masivas. */
export default function Contabilidad({ empresa, inicial }) {
  const [r, setR] = useState(null);
  const [vista, setVista] = useState(inicial || "accesos");
  const [borrador, setBorrador] = useState(null); // recibo o egreso armado desde cartera o proveedores
  const [mensaje, setMensaje] = useState(null);
  const [recarga, setRecarga] = useState(0);
  useEffect(() => { api("/api/contabilidad/").then(setR).catch((e) => setMensaje({ error: e.message })); }, [recarga]);
  if (!r) return <p className="vacio">{mensaje?.error || "Cargando la contabilidad…"}</p>;
  const recargar = () => setRecarga((n) => n + 1);
  const grupos = GRUPOS_CONTABLES.map((g) => ({ ...g, opciones: g.opciones.filter(([id]) => id !== "cierre" || r.puede_aprobar) }));
  const grupo = grupos.find((g) => g.opciones.some(([id]) => id === vista)) || grupos[0];

  return (
    <section className="contabilidad">
      {!r.lleva_contabilidad && (
        <p className="alerta">Esta empresa exporta a {empresa.programa_contable === "WO" ? "World Office" : "SIIGO Nube"}: los módulos no registran
          aquí automáticamente. Para llevar la contabilidad en Kaizen, cambie su programa contable a «Kaizen» en Empresas y usuarios.</p>
      )}
      {r.pendientes.length > 0 && (
        <div className="pendientes">
          <b>{r.pendientes.length} documentos pendientes de contabilizar.</b>
          <ul>{r.pendientes.slice(0, 5).map((p) => <li key={p.id}>{p.descripcion}: {p.error}</li>)}</ul>
          <button className="secundario" onClick={() => api("/api/contabilidad/pendientes/reintentar/", { method: "POST" })
            .then((x) => (setMensaje({ ok: `Se contabilizaron ${x.contabilizados}; quedan ${x.pendientes}.` }), recargar()))
            .catch((e) => setMensaje({ error: e.message }))}>Reintentar</button>
        </div>
      )}
      <nav className="grupos-contables">
        {grupos.map((g) => (
          <button key={g.id} className={grupo.id === g.id ? "grupo activo" : "grupo"}
            onClick={() => (setVista(g.opciones[0][0]), setMensaje(null), setBorrador(null))}>
            <b>{g.titulo}</b><small>{g.detalle}</small>
          </button>
        ))}
      </nav>
      <div className="vistas">
        {grupo.opciones.map(([id, n]) => <button key={id} className={vista === id ? "activa" : ""} onClick={() => (setVista(id), setMensaje(null), setBorrador(null))}>{n}</button>)}
      </div>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}
      {vista === "accesos" && <AccesosComprobantes crear={(clase) => (setBorrador({ k: Math.random(), clase }), setVista("nuevo"), setMensaje(null))}
        ir={(v) => (setVista(v), setMensaje(null))} />}
      {vista === "libro" && <Libro resumen={r} setMensaje={setMensaje} />}
      {vista === "nuevo" && <Nuevo key={borrador?.k || "vacio"} inicial={borrador} setMensaje={setMensaje}
        alGuardar={() => (setVista("libro"), setBorrador(null), recargar())} />}
      {vista === "balance" && <Balance setMensaje={setMensaje} irAuxiliar={(c) => (setVista("auxiliar"), setAux(c))} />}
      {vista === "auxiliar" && <Auxiliar setMensaje={setMensaje} />}
      {(vista === "cxc" || vista === "cxp") && <Cartera key={vista} tipo={vista.toUpperCase()} setMensaje={setMensaje}
        armar={(b) => (setBorrador(b), setVista("nuevo"), setMensaje(null))} irFormatos={() => setVista("formatos-banco")} />}
      {vista === "formatos-banco" && <FormatosBanco puede={r.puede_aprobar} setMensaje={setMensaje} volver={() => setVista("pagos")} />}
      {vista === "pagos" && <PagosProgramados puede={r.puede_aprobar} setMensaje={setMensaje}
        armar={(b) => (setBorrador(b), setVista("nuevo"), setMensaje(null))} irFormatos={() => setVista("formatos-banco")} />}
      {vista === "recaudos" && <Recaudos puede={r.puede_aprobar} setMensaje={setMensaje} />}
      {vista === "impuestos" && <LiquidacionImpuestos setMensaje={setMensaje} />}
      {vista === "exogena" && <Exogena puede={r.puede_aprobar} setMensaje={setMensaje} />}
      {vista === "certificados" && <Certificados setMensaje={setMensaje} />}
      {vista === "conciliacion" && <Conciliacion puede={r.puede_aprobar} setMensaje={setMensaje} />}
      {vista === "ventas-pos" && <VentasOtrosPOS puede={r.puede_aprobar} setMensaje={setMensaje} />}
      {vista === "estados" && <EstadosFinancieros setMensaje={setMensaje} />}
      {vista === "libros" && <Libros setMensaje={setMensaje} />}
      {vista === "gerencial" && <InformeGerencial setMensaje={setMensaje} />}
      {vista === "activos" && <ActivosFijos puede={r.puede_aprobar} setMensaje={setMensaje} />}
      {vista === "saldos" && <SaldosIniciales setMensaje={setMensaje} recargar={recargar} />}
      {vista === "plan" && <PlanCuentas puede={r.puede_aprobar} setMensaje={setMensaje} />}
      {vista === "cierre" && <Cierre resumen={r} setMensaje={setMensaje} recargar={recargar} />}
    </section>
  );
}

let auxInicial = "";
const setAux = (c) => { auxInicial = c; };

function Libro({ resumen, setMensaje }) {
  const [f, setF] = useState({ desde: inicioMes(), hasta: hoyISO(), clase: "", q: "" });
  const [lista, setLista] = useState(null);
  const [abierto, setAbierto] = useState(null);
  const buscar = () => api(`/api/contabilidad/comprobantes/?${new URLSearchParams(f)}`).then(setLista).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { buscar(); }, []);
  return (
    <div className="tarjeta">
      <form className="filtros" onSubmit={(e) => (e.preventDefault(), buscar())}>
        <input className="cuenta-rango" inputMode="numeric" placeholder="Cuenta desde" title="Cuenta desde (ej. 1)" value={f.cuenta_desde}
          onChange={(e) => setF({ ...f, cuenta_desde: e.target.value.replace(/\D/g, "") })} />
        <input className="cuenta-rango" inputMode="numeric" placeholder="Cuenta hasta" title="Cuenta hasta (ej. 96)" value={f.cuenta_hasta}
          onChange={(e) => setF({ ...f, cuenta_hasta: e.target.value.replace(/\D/g, "") })} />
        <input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} />
        <input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} />
        <select value={f.clase} onChange={(e) => setF({ ...f, clase: e.target.value })}>
          <option value="">Todos</option>{resumen.clases.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}
        </select>
        <input placeholder="Buscar descripción" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
        <button>Buscar</button>
      </form>
      {!lista ? <p className="sub">Cargando…</p> : lista.length === 0 ? <p className="sub">No hay comprobantes en esas fechas.</p> : (
        <table className="tabla-contable">
          <thead><tr><th>Fecha</th><th>Comprobante</th><th>Descripción</th><th className="num">Valor</th><th /></tr></thead>
          <tbody>
            {lista.map((c) => (
              <tr key={c.id} className={c.estado === "ANU" ? "anulado" : ""} onClick={() => setAbierto(c.id)}>
                <td>{fecha(c.fecha)}</td><td>{c.clase}-{c.numero}</td><td>{c.descripcion}</td><td className="num">{pesos(c.total)}</td>
                <td>{c.estado === "ANU" && <span className="sello">Anulado</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {abierto && <Detalle id={abierto} puedeAnular={resumen.puede_aprobar} cerrar={() => setAbierto(null)}
        alAnular={() => (setAbierto(null), buscar(), setMensaje({ ok: "Comprobante anulado con su reverso." }))} setMensaje={setMensaje} />}
    </div>
  );
}

function Detalle({ id, puedeAnular, cerrar, alAnular, setMensaje }) {
  const [c, setC] = useState(null);
  const [motivo, setMotivo] = useState("");
  useEffect(() => { api(`/api/contabilidad/comprobantes/${id}/`).then(setC).catch((e) => setMensaje({ error: e.message })); }, [id]);
  if (!c) return null;
  const anular = (e) => {
    e.preventDefault();
    json(`/api/contabilidad/comprobantes/${id}/anular/`, "POST", { motivo }).then(alAnular).catch((x) => setMensaje({ error: x.message }));
  };
  return (
    <div className="modal" onClick={cerrar}>
      <div className="tarjeta detalle-comprobante" onClick={(e) => e.stopPropagation()}>
        <div className="barra">
          <div><h3>{c.clase_nombre} {c.clase}-{c.numero}</h3><span className="sub">{fecha(c.fecha)} · {c.descripcion} · por {c.creado_por}</span></div>
          <div className="acciones"><button className="secundario" onClick={() => window.print()}>Imprimir</button><button className="secundario" onClick={cerrar}>Cerrar</button></div>
        </div>
        {c.estado === "ANU" && <p className="alerta">Anulado: {c.motivo_anulacion}{c.anulado_por ? ` (reverso ${c.anulado_por.texto})` : ""}</p>}
        {c.anula && <p className="sub">Reverso de {c.anula.texto}.</p>}
        <table className="tabla-contable">
          <thead><tr><th>Cuenta</th><th>Tercero</th><th>C. costo</th><th>Detalle</th><th className="num">Débito</th><th className="num">Crédito</th></tr></thead>
          <tbody>
            {c.movimientos.map((m, i) => (
              <tr key={i}><td>{m.cuenta}</td><td>{m.tercero}</td><td>{m.centro_costo}</td><td>{m.descripcion}{m.documento && !(m.descripcion || "").includes(m.documento) && <small className="sub"> · Doc. {m.documento}</small>}</td>
                <td className="num">{Number(m.debito) ? pesos(m.debito) : ""}</td><td className="num">{Number(m.credito) ? pesos(m.credito) : ""}</td></tr>
            ))}
          </tbody>
          <tfoot><tr><td colSpan={4}>Sumas iguales</td><td className="num">{pesos(c.debitos)}</td><td className="num">{pesos(c.creditos)}</td></tr></tfoot>
        </table>
        {puedeAnular && c.estado === "CON" && c.clase !== "ANU" && (
          <form className="anular" onSubmit={anular}>
            <input required value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Motivo de la anulación" maxLength={300} />
            <button className="peligro">Anular con reverso</button>
          </form>
        )}
      </div>
    </div>
  );
}

function BuscaCuenta({ valor, alElegir, soloMovimiento = true }) {
  const [q, setQ] = useState(valor?.texto || "");
  const [ops, setOps] = useState([]);
  const buscar = (t) => {
    setQ(t);
    if (t.length < 1) return setOps([]);
    api(`/api/contabilidad/cuentas/?q=${encodeURIComponent(t)}${soloMovimiento ? "&movimiento=1" : ""}`).then((r) => setOps(r.cuentas.slice(0, 12))).catch(() => {});
  };
  return (
    <div className="busca">
      <input value={q} onChange={(e) => buscar(e.target.value)} placeholder="Código o nombre" />
      {ops.length > 0 && (
        <ul>{ops.map((c) => <li key={c.id} onMouseDown={() => (alElegir({ id: c.id, texto: `${c.codigo} ${c.nombre}`, codigo: c.codigo }), setQ(`${c.codigo} ${c.nombre}`), setOps([]))}>
          <b>{c.codigo}</b> {c.nombre}</li>)}</ul>
      )}
    </div>
  );
}

function BuscaTercero({ valor, alElegir }) {
  const [q, setQ] = useState(valor ? `${valor.nit} ${valor.nombre}` : "");
  const [ops, setOps] = useState([]);
  const buscar = (t) => {
    setQ(t);
    if (t.length < 2) return setOps([]);
    api(`/api/contabilidad/terceros/?q=${encodeURIComponent(t)}`).then(setOps).catch(() => {});
  };
  return (
    <div className="busca">
      <input value={q} onChange={(e) => (buscar(e.target.value), e.target.value === "" && alElegir(null))} placeholder="NIT o nombre" />
      {ops.length > 0 && <ul>{ops.map((t) => <li key={t.id} onMouseDown={() => (alElegir(t), setQ(`${t.nit} ${t.nombre}`), setOps([]))}><b>{t.nit}</b> {t.nombre}</li>)}</ul>}
    </div>
  );
}

const CLASES_A_MANO = [["MAN", "Comprobante contable"], ["RC", "Recibo de caja"], ["CE", "Comprobante de egreso"],
  ["FCO", "Factura de compra"], ["DS", "Documento soporte (no obligado a facturar)"]];
const AYUDA_CLASE = {
  RC: "Entra dinero: débito a caja o bancos (11) y crédito a la cuenta del cliente con su documento cruce.",
  CE: "Sale dinero: débito a la cuenta del proveedor con su documento cruce y crédito a caja o bancos (11).",
};

// Cuentas de cartera (como contabilidad/servicios.CUENTAS_CARTERA): llevan documento cruce con el estado de cuenta.
const CARTERA = { CXC: ["1305", "1310", "1325", "1330", "1380"], CXP: ["2205", "2210", "2335", "2380"] };
const tipoCartera = (codigo) => Object.keys(CARTERA).find((t) => CARTERA[t].some((p) => String(codigo || "").startsWith(p))) || null;
// Lado que aumenta el saldo según la naturaleza (CXC débito, CXP crédito); el cruce va al lado contrario.
const LADO = { CXC: { nuevo: "debito", cruce: "credito" }, CXP: { nuevo: "credito", cruce: "debito" } };

function CruceCartera({ linea, fecha, alElegir, alCerrar }) {
  const tipo = tipoCartera(linea.cuenta?.codigo);
  const [modo, setModo] = useState("cruzar");
  const [docs, setDocs] = useState(null);
  const [nuevo, setNuevo] = useState({ documento: linea.documento || "", vence: linea.vence || "" });
  const [q, setQ] = useState("");
  useEffect(() => {
    api(`/api/contabilidad/saldos-cruce/?${new URLSearchParams({ cuenta: linea.cuenta.id, tercero: linea.tercero.id, corte: fecha })}`)
      .then((r) => (setDocs(r.documentos), r.documentos.length === 0 && setModo("nuevo"))).catch(() => setDocs([]));
  }, []);
  const visibles = (docs || []).filter((d) => d.documento.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="modal" onMouseDown={(e) => e.target === e.currentTarget && alCerrar()}>
      <div className="tarjeta cruce-cartera">
        <h3>{tipo === "CXC" ? "Estado de cuenta del cliente" : "Estado de cuenta del proveedor"}</h3>
        <p><b>{linea.tercero.nombre}</b> · {linea.cuenta.texto}</p>
        <div className="opciones-cruce">
          <label><input type="radio" checked={modo === "cruzar"} onChange={() => setModo("cruzar")} /> Cruzar con saldo existente</label>
          <label><input type="radio" checked={modo === "nuevo"} onChange={() => setModo("nuevo")} /> Crear documento nuevo</label>
        </div>
        {modo === "cruzar" ? (
          docs === null ? <p className="vacio">Cargando…</p> : docs.length === 0 ? <p className="vacio">Este tercero no tiene saldos abiertos en esta cuenta.</p> : (
            <>
              <input placeholder="Buscar documento" value={q} onChange={(e) => setQ(e.target.value)} />
              <table className="tabla">
                <thead><tr><th>Documento</th><th>Vence</th><th className="num">Saldo</th></tr></thead>
                <tbody>{visibles.map((d) => (
                  <tr key={d.documento} className="clicable" onClick={() => alElegir({ documento: d.documento, vence: d.vence || "",
                    lado: LADO[tipo].cruce, valor: Number(d.saldo) })}>
                    <td>{d.documento}</td><td>{d.vence}</td><td className="num">{pesos(d.saldo)}</td></tr>))}</tbody>
              </table>
              <p className="ayuda">Al elegirlo se pone el saldo en {LADO[tipo].cruce === "debito" ? "débito" : "crédito"}; puede bajarlo para un abono parcial.</p>
            </>)
        ) : (
          <div className="campos-cruce">
            <label>Documento<input autoFocus maxLength={40} placeholder="FE-123" value={nuevo.documento}
              onChange={(e) => setNuevo({ ...nuevo, documento: e.target.value })} /></label>
            <label>Vence<input type="date" value={nuevo.vence} onChange={(e) => setNuevo({ ...nuevo, vence: e.target.value })} /></label>
          </div>
        )}
        <div className="acciones">
          <button type="button" className="secundario" onClick={alCerrar}>Cancelar</button>
          {modo === "nuevo" && <button type="button" disabled={!nuevo.documento.trim()}
            onClick={() => alElegir({ ...nuevo, documento: nuevo.documento.trim(), lado: LADO[tipo].nuevo })}>Aceptar</button>}
        </div>
      </div>
    </div>
  );
}

// ============================================================================ archivos planos de pago a bancos
/** Ventana para generar el archivo del banco. pagos: [{tercero: {id, nit, nombre}, valor, referencia}] */
function ArchivoBanco({ pagos, setMensaje, alCerrar, irFormatos }) {
  const [meta, setMeta] = useState(null);
  const [cuentas, setCuentas] = useState({});
  const [formato, setFormato] = useState("");
  const [fechaPago, setFechaPago] = useState(hoyISO());
  const [nueva, setNueva] = useState(null);  // {tercero, banco, codigo_banco, tipo, numero, correo}
  const grupos = Object.values(pagos.reduce((g, p) => {
    const k = p.tercero?.id ?? 0;
    g[k] = g[k] || { tercero: p.tercero, valor: 0, refs: [] };
    g[k].valor += Number(p.valor);
    if (p.referencia) g[k].refs.push(p.referencia);
    return g;
  }, {}));
  const cargarCuentas = () => api(`/api/contabilidad/cuentas-terceros/?terceros=${grupos.map((g) => g.tercero?.id).filter(Boolean).join(",")}`)
    .then((l) => setCuentas(Object.fromEntries(l.filter((c) => c.principal).map((c) => [c.tercero, c])))).catch(() => {});
  useEffect(() => {
    api("/api/contabilidad/formatos-pago/").then((m) => (setMeta(m), setFormato(m.formatos.find((f) => f.activo)?.id || ""))).catch((e) => setMensaje({ error: e.message }));
    cargarCuentas();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const total = grupos.reduce((s, g) => s + g.valor, 0);
  const faltan = grupos.filter((g) => !g.tercero || !cuentas[g.tercero.id]);
  async function guardarCuenta(e) {
    e.preventDefault();
    try {
      await json("/api/contabilidad/cuentas-terceros/", "POST", { ...nueva, tercero: nueva.tercero.id, principal: true });
      setNueva(null);
      cargarCuentas();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  const generar = () => descargarPost("/api/contabilidad/archivo-pago/", { formato, fecha_pago: fechaPago,
    pagos: pagos.map((p) => ({ tercero: p.tercero?.id, valor: p.valor, referencia: p.referencia })) })
    .then(() => setMensaje({ ok: "Archivo generado. Súbalo en el portal del banco y, cuando quede aplicado, registre el egreso." }))
    .catch((e) => setMensaje({ error: e.message }));
  return (
    <div className="modal" onMouseDown={(e) => e.target === e.currentTarget && alCerrar()}>
      <div className="tarjeta archivo-banco">
        <h3>Archivo de pagos para el banco</h3>
        {!meta ? <p className="vacio">Cargando…</p> : meta.formatos.length === 0 ? (
          <p>No hay formatos de banco configurados. <button className="enlace" onClick={irFormatos}>Configurar formatos de bancos</button></p>
        ) : (
          <>
            <div className="campos-cruce">
              <label>Formato del banco<select value={formato} onChange={(e) => setFormato(e.target.value)}>
                {meta.formatos.filter((f) => f.activo).map((f) => <option key={f.id} value={f.id}>{f.nombre}</option>)}</select></label>
              <label>Fecha de pago<input type="date" value={fechaPago} onChange={(e) => setFechaPago(e.target.value)} /></label>
            </div>
            <table className="tabla">
              <thead><tr><th>Beneficiario</th><th>Cuenta</th><th className="num">Valor</th></tr></thead>
              <tbody>{grupos.map((g) => (
                <tr key={g.tercero?.id ?? 0}>
                  <td>{g.tercero ? `${g.tercero.nit} ${g.tercero.nombre}` : "Sin tercero"}</td>
                  <td>{g.tercero && cuentas[g.tercero.id] ? `${cuentas[g.tercero.id].banco} ${cuentas[g.tercero.id].tipo_nombre} ${cuentas[g.tercero.id].numero}`
                    : g.tercero ? <button className="enlace" onClick={() => setNueva({ tercero: g.tercero, banco: "", codigo_banco: "", tipo: "AHO", numero: "", correo: "" })}>+ Registrar cuenta</button>
                    : <span className="error">Sin tercero</span>}</td>
                  <td className="num">{pesos(g.valor)}</td>
                </tr>))}</tbody>
              <tfoot><tr><td colSpan={2}>{grupos.length} pagos</td><td className="num">{pesos(total)}</td></tr></tfoot>
            </table>
            {nueva && (
              <form className="campos-cruce cuenta-nueva" onSubmit={guardarCuenta}>
                <b className="ancho">{nueva.tercero.nombre}</b>
                <label>Banco<input list="lista-bancos" required value={nueva.banco} onChange={(e) => {
                  const b = meta.bancos.find((x) => x.nombre === e.target.value);
                  setNueva({ ...nueva, banco: e.target.value, codigo_banco: b ? b.codigo : nueva.codigo_banco });
                }} /></label>
                <datalist id="lista-bancos">{meta.bancos.map((b) => <option key={b.codigo} value={b.nombre} />)}</datalist>
                <label>Código ACH<input value={nueva.codigo_banco} onChange={(e) => setNueva({ ...nueva, codigo_banco: e.target.value })} /></label>
                <label>Tipo<select value={nueva.tipo} onChange={(e) => setNueva({ ...nueva, tipo: e.target.value })}>
                  {meta.tipos_cuenta.map((t) => <option key={t.id} value={t.id}>{t.nombre}</option>)}</select></label>
                <label>Número<input required value={nueva.numero} onChange={(e) => setNueva({ ...nueva, numero: e.target.value })} /></label>
                <label>Correo (aviso)<input type="email" value={nueva.correo} onChange={(e) => setNueva({ ...nueva, correo: e.target.value })} /></label>
                <p className="ayuda ancho">Verifique la cuenta con la certificación bancaria del proveedor: un número equivocado envía el dinero a otra persona.</p>
                <div className="acciones ancho"><button type="button" className="secundario" onClick={() => setNueva(null)}>Cancelar</button><button>Guardar cuenta</button></div>
              </form>
            )}
            <div className="acciones">
              <button type="button" className="enlace" onClick={irFormatos}>Formatos de bancos</button>
              <button type="button" className="secundario" onClick={alCerrar}>Cerrar</button>
              <button type="button" disabled={!formato || faltan.length > 0} title={faltan.length ? "Registre las cuentas que faltan" : ""} onClick={generar}>Generar archivo</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

const VACIO_CAMPO = { campo: "fijo", valor: "", largo: "", alinear: "izq", relleno: " ", formato: "" };

/** Configuración de los formatos de archivo plano de cada banco (según el instructivo oficial del banco). */
function FormatosBanco({ puede, setMensaje, volver }) {
  const [meta, setMeta] = useState(null);
  const [ed, setEd] = useState(null);
  const cargar = () => api("/api/contabilidad/formatos-pago/").then(setMeta).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!meta) return <p className="vacio">Cargando…</p>;
  const crear = (plantilla) => json("/api/contabilidad/formatos-pago/", "POST", { plantilla })
    .then((f) => (setEd(f), cargar())).catch((e) => setMensaje({ error: e.message }));
  async function guardar() {
    const limpiar = (l) => l.map((c) => Object.fromEntries(Object.entries({ ...c, largo: c.largo ? Number(c.largo) : undefined })
      .filter(([, v]) => v !== "" && v !== undefined)));
    try {
      await json(`/api/contabilidad/formatos-pago/${ed.id}/`, "PATCH", { ...ed, cuenta_contable: ed.cuenta_contable?.id ?? null,
        encabezado: limpiar(ed.encabezado), detalle: limpiar(ed.detalle), pie: limpiar(ed.pie) });
      setMensaje({ ok: `Formato «${ed.nombre}» guardado.` });
      setEd(null);
      cargar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  const fijo = ed?.tipo === "FIJ";
  const Registro = ({ parte, titulo }) => {
    const lista = ed[parte];
    const poner = (i, k, v) => setEd({ ...ed, [parte]: lista.map((c, j) => (j === i ? { ...c, [k]: v } : c)) });
    const mover = (i, d) => { const n = [...lista]; [n[i], n[i + d]] = [n[i + d], n[i]]; setEd({ ...ed, [parte]: n }); };
    let pos = 1;
    return (
      <fieldset><legend>{titulo}</legend>
        <table className="tabla campos-formato">
          <thead><tr>{fijo && <th>Posición</th>}<th>Dato</th><th>Texto fijo</th>{fijo && <><th>Largo</th><th>Alinear</th><th>Relleno</th></>}<th>Conversión</th><th /></tr></thead>
          <tbody>{lista.map((c, i) => {
            const desde = pos;
            pos += Number(c.largo || 0);
            return (
              <tr key={i}>
                {fijo && <td>{desde}–{pos - 1}</td>}
                <td><select value={c.campo} onChange={(e) => poner(i, "campo", e.target.value)}>
                  {meta.campos.filter((x) => parte === "detalle" || x.nivel === "lote").map((x) => <option key={x.id} value={x.id}>{x.nombre}</option>)}</select></td>
                <td><input value={c.valor || ""} disabled={c.campo !== "fijo"} onChange={(e) => poner(i, "valor", e.target.value)} /></td>
                {fijo && <>
                  <td><input type="number" min="1" className="corto" value={c.largo || ""} onChange={(e) => poner(i, "largo", e.target.value)} /></td>
                  <td><select value={c.alinear || "izq"} onChange={(e) => poner(i, "alinear", e.target.value)}><option value="izq">Izquierda</option><option value="der">Derecha</option></select></td>
                  <td><select value={c.relleno || " "} onChange={(e) => poner(i, "relleno", e.target.value)}><option value=" ">Espacios</option><option value="0">Ceros</option></select></td>
                </>}
                <td><select value={c.formato || ""} onChange={(e) => poner(i, "formato", e.target.value)}>
                  {meta.conversiones.map((x) => <option key={x.id} value={x.id}>{x.nombre}</option>)}</select></td>
                <td className="acciones-fila">
                  {i > 0 && <button type="button" className="enlace" onClick={() => mover(i, -1)}>↑</button>}
                  {i < lista.length - 1 && <button type="button" className="enlace" onClick={() => mover(i, 1)}>↓</button>}
                  <button type="button" className="enlace" onClick={() => setEd({ ...ed, [parte]: lista.filter((_, j) => j !== i) })}>Quitar</button></td>
              </tr>);
          })}</tbody>
        </table>
        <button type="button" className="enlace" onClick={() => setEd({ ...ed, [parte]: [...lista, { ...VACIO_CAMPO }] })}>+ Campo</button>
        {fijo && lista.length > 0 && <small> · largo del registro: {pos - 1}</small>}
      </fieldset>
    );
  };
  return (
    <div className="tarjeta formatos-banco">
      <div className="barra-cartera"><h4>Formatos de archivo de pago por banco</h4>
        <button className="enlace" onClick={volver}>← Pagos programados</button></div>
      <p className="ayuda">Configure cada banco con su instructivo oficial de pagos masivos (posiciones, largos, códigos de tipo de cuenta).
        Las plantillas de Kaizen son una base: antes del primer pago real, pruebe el archivo en el portal del banco.</p>
      {!ed && <>
        <table className="tabla"><thead><tr><th>Formato</th><th>Banco</th><th>Tipo</th><th>Cuenta de la empresa</th><th /></tr></thead>
          <tbody>{meta.formatos.map((f) => (
            <tr key={f.id}><td>{f.nombre}{!f.activo && " (inactivo)"}</td><td>{f.banco}</td><td>{f.tipo === "FIJ" ? "Ancho fijo" : `Delimitado «${f.separador}»`}</td>
              <td>{f.cuenta_origen}</td><td>{puede && <button className="enlace" onClick={() => setEd(f)}>Editar</button>}</td></tr>))}</tbody></table>
        {puede && <div className="acciones">{meta.plantillas.map((p) => <button key={p.id} className="secundario" onClick={() => crear(p.id)}>+ {p.nombre}</button>)}</div>}
      </>}
      {ed && (
        <div className="editor-formato">
          <div className="formulario-pago">
            <label>Nombre<input value={ed.nombre} onChange={(e) => setEd({ ...ed, nombre: e.target.value })} /></label>
            <label>Banco<input list="lista-bancos-f" value={ed.banco} onChange={(e) => setEd({ ...ed, banco: e.target.value })} /></label>
            <datalist id="lista-bancos-f">{meta.bancos.map((b) => <option key={b.codigo} value={b.nombre} />)}</datalist>
            <label>Tipo de archivo<select value={ed.tipo} onChange={(e) => setEd({ ...ed, tipo: e.target.value })}>
              <option value="FIJ">Ancho fijo (posiciones)</option><option value="DEL">Delimitado</option></select></label>
            {!fijo && <label>Separador<input maxLength={3} value={ed.separador} onChange={(e) => setEd({ ...ed, separador: e.target.value })} /></label>}
            <label>Extensión<input maxLength={5} value={ed.extension} onChange={(e) => setEd({ ...ed, extension: e.target.value })} /></label>
            <label>Fin de línea<select value={ed.fin_de_linea} onChange={(e) => setEd({ ...ed, fin_de_linea: e.target.value })}>
              <option value="CRLF">Windows (CRLF)</option><option value="LF">Unix (LF)</option></select></label>
            <label>Cuenta de la empresa<input value={ed.cuenta_origen} onChange={(e) => setEd({ ...ed, cuenta_origen: e.target.value })} /></label>
            <label>Tipo de esa cuenta<select value={ed.tipo_cuenta_origen} onChange={(e) => setEd({ ...ed, tipo_cuenta_origen: e.target.value })}>
              {meta.tipos_cuenta.map((t) => <option key={t.id} value={t.id}>{t.nombre}</option>)}</select></label>
            <label>Cuenta contable del banco<BuscaCuenta valor={ed.cuenta_contable} alElegir={(c) => setEd({ ...ed, cuenta_contable: c })} /></label>
            {meta.tipos_cuenta.map((t) => (
              <label key={t.id}>Código del banco para «{t.nombre}»<input value={ed.codigos_tipo_cuenta?.[t.id] || ""}
                onChange={(e) => setEd({ ...ed, codigos_tipo_cuenta: { ...ed.codigos_tipo_cuenta, [t.id]: e.target.value } })} /></label>))}
            <label className="campo-si"><input type="checkbox" checked={ed.activo} onChange={(e) => setEd({ ...ed, activo: e.target.checked })} /> Activo</label>
          </div>
          {Registro({ parte: "encabezado", titulo: "Registro de encabezado (control del lote)" })}
          {Registro({ parte: "detalle", titulo: "Registro de detalle (un pago por beneficiario)" })}
          {Registro({ parte: "pie", titulo: "Registro de pie (totales)" })}
          <div className="acciones"><button type="button" className="secundario" onClick={() => setEd(null)}>Cancelar</button>
            <button type="button" onClick={guardar}>Guardar formato</button></div>
        </div>
      )}
    </div>
  );
}

// ============================================================================ pagos programados
const VACIO_PAGO = { categoria: "SER", nombre: "", tercero: null, cuenta: null, valor: "", frecuencia: "MEN", proximo: "", referencia: "", activo: true };
const ESTADO_PAGO = { VEN: ["Vencido", "vencido"], HOY: ["Vence hoy", "hoy"], PRO: ["Próximo", "proximo"], OK: ["Al día", "ok"] };

/** Pagos recurrentes (servicios, arriendos, nómina, impuestos…): cuándo vence cada uno y el egreso armado para pagarlo. */
function PagosProgramados({ puede, setMensaje, armar, irFormatos }) {
  const [d, setD] = useState(null);
  const [form, setForm] = useState(null);
  const [cat, setCat] = useState("");
  const [sel, setSel] = useState({});
  const [archivo, setArchivo] = useState(false);
  const cargar = () => api("/api/contabilidad/pagos-programados/").then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <p className="vacio">Cargando…</p>;
  async function guardar(e) {
    e.preventDefault();
    const datos = { ...form, tercero: form.tercero?.id ?? null, cuenta: form.cuenta?.id ?? null, valor: form.valor || "0" };
    try {
      if (form.id) await json(`/api/contabilidad/pagos-programados/${form.id}/`, "PATCH", datos);
      else await json("/api/contabilidad/pagos-programados/", "POST", datos);
      setMensaje({ ok: `Pago «${form.nombre}» guardado.` });
      setForm(null);
      cargar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  const accion = (p, cuerpo, msg) => json(`/api/contabilidad/pagos-programados/${p.id}/`, "PATCH", cuerpo)
    .then(() => (setMensaje({ ok: msg }), cargar())).catch((e) => setMensaje({ error: e.message }));
  const pagar = (p) => {
    if (!p.cuenta) return setMensaje({ error: `Asigne la cuenta contable de «${p.nombre}» antes de pagarlo.` });
    armar({ k: Math.random(), clase: "CE", pago_programado: p.id, descripcion: `Pago ${p.nombre}`,
      lineas: [
        { cuenta: { id: p.cuenta.id, texto: p.cuenta.texto, codigo: p.cuenta.codigo }, tercero: p.tercero, descripcion: `Pago ${p.nombre}`,
          documento: p.referencia, debito: String(p.valor), credito: "" },
        { cuenta: null, tercero: null, descripcion: `Pago ${p.nombre}`, debito: "", credito: String(p.valor) },
      ] });
  };
  const lista = d.pagos.filter((p) => !cat || p.categoria === cat);
  return (
    <div className="tarjeta pagos-programados">
      <div className="barra-cartera">
        <h4>Pagos programados</h4>
        <select value={cat} onChange={(e) => setCat(e.target.value)}>
          <option value="">Todas las categorías</option>{d.categorias.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}</select>
        {puede && <button onClick={() => setForm({ ...VACIO_PAGO, proximo: hoyISO() })}>+ Pago programado</button>}
        {puede && <button className="secundario" onClick={irFormatos}>Formatos de bancos</button>}
      </div>
      <div className="resumen-edades">
        <div className={d.resumen.cantidad_vencidos ? "vencida" : ""}><span>Vencidos ({d.resumen.cantidad_vencidos})</span><b>{pesos(d.resumen.vencidos)}</b></div>
        <div><span>Próximos 30 días</span><b>{pesos(d.resumen.proximos_30)}</b></div>
      </div>
      {form && (
        <form className="formulario-pago" onSubmit={guardar}>
          <label>Categoría<select value={form.categoria} onChange={(e) => setForm({ ...form, categoria: e.target.value })}>
            {d.categorias.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}</select></label>
          <label>Nombre<input required maxLength={120} placeholder="Ej. Energía sede norte" value={form.nombre}
            onChange={(e) => setForm({ ...form, nombre: e.target.value })} /></label>
          <label>Tercero<BuscaTercero valor={form.tercero} alElegir={(t) => setForm({ ...form, tercero: t })} /></label>
          <label>Cuenta a debitar<BuscaCuenta valor={form.cuenta} alElegir={(c) => setForm({ ...form, cuenta: c })} /></label>
          <label>Valor estimado<input type="number" min="0" step="0.01" value={form.valor} onChange={(e) => setForm({ ...form, valor: e.target.value })} /></label>
          <label>Frecuencia<select value={form.frecuencia} onChange={(e) => setForm({ ...form, frecuencia: e.target.value })}>
            {d.frecuencias.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}</select></label>
          <label>Próximo vencimiento<input type="date" required value={form.proximo} onChange={(e) => setForm({ ...form, proximo: e.target.value })} /></label>
          <label>Referencia / contrato<input maxLength={60} value={form.referencia} onChange={(e) => setForm({ ...form, referencia: e.target.value })} /></label>
          <div className="acciones"><button type="button" className="secundario" onClick={() => setForm(null)}>Cancelar</button><button>Guardar</button></div>
        </form>
      )}
      {lista.length === 0 ? <p className="vacio">No hay pagos programados. Agregue servicios, arriendos, nómina, impuestos o créditos.</p> : (
        <table className="tabla">
          <thead><tr><th /><th>Vence</th><th>Estado</th><th>Pago</th><th>Categoría</th><th>Tercero</th><th>Cuenta</th><th>Frecuencia</th>
            <th className="num">Valor</th><th>Último pago</th><th /></tr></thead>
          <tbody>{lista.map((p) => (
            <tr key={p.id}>
              <td><input type="checkbox" disabled={!p.tercero} title={p.tercero ? "Incluir en el archivo del banco" : "Sin tercero"} checked={!!sel[p.id]}
                onChange={() => setSel((s) => { const n = { ...s }; if (n[p.id]) delete n[p.id]; else n[p.id] = p; return n; })} /></td>
              <td>{fecha(p.proximo)}</td>
              <td><span className={`estado-pago ${ESTADO_PAGO[p.estado][1]}`}>{ESTADO_PAGO[p.estado][0]}{p.estado === "VEN" ? ` (${-p.dias} d)` : p.estado === "PRO" ? ` (${p.dias} d)` : ""}</span></td>
              <td>{p.nombre}{p.referencia && <small> · {p.referencia}</small>}</td><td>{p.categoria_nombre}</td>
              <td>{p.tercero?.nombre}</td><td>{p.cuenta?.texto || <span className="error">Sin cuenta</span>}</td><td>{p.frecuencia_nombre}</td>
              <td className="num">{pesos(p.valor)}</td><td>{p.ultimo_pago ? `${fecha(p.ultimo_pago)} ${p.ultimo_comprobante || ""}` : ""}</td>
              <td className="acciones-fila">{puede && <>
                <button onClick={() => pagar(p)}>Pagar</button>
                <button className="enlace" onClick={() => setForm({ ...p, valor: String(p.valor) })}>Editar</button>
                <button className="enlace" title="Ya se pagó por fuera (débito automático, otro medio): pasa al siguiente vencimiento"
                  onClick={() => accion(p, { accion: "omitir" }, `«${p.nombre}» pasa al siguiente vencimiento.`)}>Ya pagado</button>
                <button className="enlace" onClick={() => accion(p, { activo: false }, `«${p.nombre}» desactivado.`)}>Desactivar</button>
              </>}</td>
            </tr>))}</tbody>
        </table>
      )}
      {Object.keys(sel).length > 0 && (
        <div className="barra-seleccion">
          <span>{Object.keys(sel).length} pagos · <b>{pesos(Object.values(sel).reduce((s, p) => s + Number(p.valor), 0))}</b></span>
          <button onClick={() => setArchivo(true)}>Archivo para el banco</button>
          <button className="secundario" onClick={() => setSel({})}>Quitar selección</button>
        </div>
      )}
      {archivo && <ArchivoBanco setMensaje={setMensaje} alCerrar={() => setArchivo(false)} irFormatos={irFormatos}
        pagos={Object.values(sel).map((p) => ({ tercero: p.tercero, valor: p.valor, referencia: p.referencia || p.nombre }))} />}
      <p className="ayuda">«Pagar» abre el comprobante de egreso armado: solo falta la cuenta de caja o bancos y ajustar el valor real.
        Al registrarlo, el pago pasa a su siguiente vencimiento.</p>
    </div>
  );
}

/** Informe gerencial en Excel: comparativo mes a mes, ventas por producto, ventas por mes y año, una cuenta por tercero,
 * indicadores financieros e inventario valorizado. */
function InformeGerencial({ setMensaje }) {
  const [f, setF] = useState({ corte: hoyISO(), meta: "12", cuentas: "" });
  const [ocupado, setOcupado] = useState(false);
  const bajar = (e) => {
    e.preventDefault();
    setOcupado(true);
    descargar(`/api/contabilidad/informe-gerencial/?${new URLSearchParams(f)}`, `informe-gerencial-${f.corte}.xlsx`)
      .catch((x) => setMensaje({ error: x.message })).finally(() => setOcupado(false));
  };
  return (
    <form className="tarjeta" onSubmit={bajar}>
      <h4>Informe gerencial (Excel)</h4>
      <p className="ayuda">Seis hojas desde los libros: estado de resultados comparativo mes a mes con % sobre ingresos; ventas por producto y
        rentabilidad; ventas por mes y por año con meta y cumplimiento; análisis de una cuenta por tercero (personas jurídicas y naturales);
        indicadores financieros contra el cierre del año anterior; e inventario valorizado.</p>
      <div className="filtros">
        <label>Corte<input type="date" value={f.corte} onChange={(e) => setF({ ...f, corte: e.target.value })} /></label>
        <label>Meta de crecimiento (%)<input inputMode="decimal" value={f.meta} onChange={(e) => setF({ ...f, meta: e.target.value })} /></label>
        <label>Cuentas a analizar por tercero<input placeholder="Vacío: transportes y fletes (ej. 61350502)" value={f.cuentas}
          onChange={(e) => setF({ ...f, cuentas: e.target.value })} /></label>
        <button disabled={ocupado}>{ocupado ? "Generando…" : "Descargar informe"}</button>
      </div>
    </form>
  );
}

/** Accesos directos del botón Comprobantes, como en SIIGO: se elige qué crear con una tarjeta. */
const ACCESOS = [
  ["MAN", "📘", "Comprobante contable", "Notas, ajustes y reclasificaciones"],
  ["RC", "🧾", "Recibo de caja", "Cobros a clientes, cruzados con su cartera"],
  ["CE", "💸", "Comprobante de egreso", "Pagos a proveedores y gastos"],
  ["FCO", "🛒", "Factura de compra o gasto", "Por inventario, activo fijo o cuenta contable"],
  ["DS", "📄", "Documento soporte", "Compras a no obligados a facturar (DIAN)"],
];

function AccesosComprobantes({ crear, ir }) {
  return (
    <div className="tarjeta accesos-comprobantes">
      <h4>¿Qué desea registrar?</h4>
      <div className="rejilla-accesos">
        {ACCESOS.map(([clase, icono, titulo, detalle]) => (
          <button key={clase} type="button" className="acceso" onClick={() => crear(clase)}>
            <span className="icono" aria-hidden="true">{icono}</span><b>{titulo}</b><small>{detalle}</small>
          </button>
        ))}
        <button type="button" className="acceso" onClick={() => ir("libro")}>
          <span className="icono" aria-hidden="true">🔎</span><b>Consultar comprobantes</b><small>Buscar, imprimir y anular</small></button>
        <button type="button" className="acceso" onClick={() => ir("ventas-pos")}>
          <span className="icono" aria-hidden="true">⬆️</span><b>Importar ingresos</b><small>Reportes de ventas de otros POS</small></button>
      </div>
    </div>
  );
}

/** Factura de compra manual: líneas por producto (entra al inventario) o por gasto/cuenta; IVA, retenciones y por pagar. */
function FacturaCompra({ selector, setMensaje, alGuardar }) {
  const linea = (tipo = "producto") => ({ k: Math.random(), tipo, producto: null, cuenta: null, descripcion: "", cantidad: "1", valor: "",
    descuento: "", iva: "0" });
  const [f, setF] = useState({ tercero: null, prefijo: "", consecutivo: "", fecha: hoyISO(), vence: "", forma: "credito", cuenta_pago: null,
    iva_incluido: false, concepto: "COMPRAS_GENERALES", retenciones: true });
  const [lineas, setLineas] = useState([linea()]);
  const [meta, setMeta] = useState({ productos: [], conceptos: [] });
  const [vista, setVista] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  useEffect(() => { api("/api/contabilidad/compras/").then(setMeta).catch(() => {}); }, []);
  const buscarProductos = (q) => api(`/api/contabilidad/compras/?q=${encodeURIComponent(q)}`).then((m) => setMeta((x) => ({ ...x, productos: m.productos })));
  const cambia = (i, cambios) => (setLineas(lineas.map((l, j) => (j === i ? { ...l, ...cambios } : l))), setVista(null));
  const cuerpo = (registrar) => ({
    tercero: f.tercero?.id, numero: `${f.prefijo}${f.prefijo && f.consecutivo ? "-" : ""}${f.consecutivo}`, fecha: f.fecha, vence: f.vence || null,
    forma: f.forma, cuenta_pago: f.cuenta_pago?.id, iva_incluido: f.iva_incluido, concepto: f.concepto, retenciones: f.retenciones, registrar,
    lineas: lineas.filter((l) => l.producto || l.cuenta).map((l) => (l.tipo === "producto"
      ? { producto: l.producto.id, cantidad: l.cantidad, costo: l.valor, descuento: l.descuento, iva: l.iva }
      : { cuenta: l.cuenta.id, descripcion: l.descripcion, cantidad: l.cantidad, valor: l.valor, descuento: l.descuento, iva: l.iva })),
  });
  const enviar = (registrar) => {
    setOcupado(true);
    json("/api/contabilidad/compras/", "POST", cuerpo(registrar))
      .then((r) => (registrar ? (setMensaje({ ok: `Se registró la factura de compra ${r.numero}.` }), alGuardar()) : setVista(r)))
      .catch((e) => setMensaje({ error: e.message })).finally(() => setOcupado(false));
  };
  const c = (k) => (e) => (setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }), setVista(null));
  return (
    <div className="tarjeta nuevo-comprobante factura-compra">
      <div className="cabecera">
        {selector}
        <label>Fecha<input type="date" value={f.fecha} onChange={c("fecha")} /></label>
        <label>Proveedor<BuscaTercero valor={f.tercero} alElegir={(x) => (setF({ ...f, tercero: x }), setVista(null))} /></label>
        <label>Factura del proveedor<span className="fila"><input placeholder="Prefijo" value={f.prefijo} onChange={c("prefijo")} style={{ width: "6rem" }} />
          <input placeholder="Consecutivo" value={f.consecutivo} onChange={c("consecutivo")} /></span></label>
        <label>Forma de pago<select value={f.forma} onChange={c("forma")}><option value="credito">Crédito</option><option value="contado">Contado</option></select></label>
        {f.forma === "credito"
          ? <label>Vence<input type="date" value={f.vence} onChange={c("vence")} /></label>
          : <label>Pagado desde (caja o banco)<BuscaCuenta valor={f.cuenta_pago} alElegir={(x) => (setF({ ...f, cuenta_pago: x }), setVista(null))} /></label>}
        <label>Concepto de retención<select value={f.concepto} onChange={c("concepto")}>
          {(meta.conceptos.length ? meta.conceptos : [{ codigo: "COMPRAS_GENERALES", nombre: "Compras generales" }])
            .map((x) => <option key={x.codigo} value={x.codigo}>{x.nombre}</option>)}</select></label>
        <label className="campo-si"><input type="checkbox" checked={f.retenciones} onChange={c("retenciones")} />Calcular retenciones</label>
        <label className="campo-si"><input type="checkbox" checked={f.iva_incluido} onChange={c("iva_incluido")} />IVA incluido en el valor</label>
      </div>
      <datalist id="productos-compra">{meta.productos.map((p) => <option key={p.id} value={p.nombre} />)}</datalist>
      <table className="tabla-contable editable">
        <thead><tr><th>Tipo</th><th>Producto o cuenta</th><th>Descripción</th><th className="num">Cant.</th><th className="num">Valor unitario</th>
          <th className="num">Descuento</th><th className="num">IVA %</th><th className="num">Total</th><th /></tr></thead>
        <tbody>{lineas.map((l, i) => (
          <tr key={l.k}>
            <td><select value={l.tipo} onChange={(e) => cambia(i, { tipo: e.target.value, producto: null, cuenta: null })}>
              <option value="producto">Producto (inventario)</option><option value="activo">Activo fijo</option><option value="cuenta">Gasto / cuenta contable</option></select></td>
            <td>{l.tipo === "producto" ? (
              <input list="productos-compra" placeholder="Buscar producto" defaultValue={l.producto?.nombre || ""} onChange={(e) => {
                const p = meta.productos.find((x) => x.nombre === e.target.value);
                if (p) cambia(i, { producto: p, valor: l.valor || String(Math.round(Number(p.costo || 0))) });
                else if (e.target.value.length >= 2) buscarProductos(e.target.value);
              }} />
            ) : <BuscaCuenta valor={l.cuenta} alElegir={(x) => cambia(i, { cuenta: x })} />}</td>
            <td><input value={l.descripcion} onChange={(e) => cambia(i, { descripcion: e.target.value })} placeholder={l.producto?.unidad || ""} /></td>
            <td><input className="num" inputMode="decimal" value={l.cantidad} onChange={(e) => cambia(i, { cantidad: e.target.value })} /></td>
            <td><input className="num" inputMode="decimal" value={l.valor} onChange={(e) => cambia(i, { valor: e.target.value })} /></td>
            <td><input className="num" inputMode="decimal" value={l.descuento} onChange={(e) => cambia(i, { descuento: e.target.value })} /></td>
            <td><select value={l.iva} onChange={(e) => cambia(i, { iva: e.target.value })}><option value="0">0</option><option value="5">5</option><option value="19">19</option></select></td>
            <td className="num">{pesos(Number(l.cantidad || 0) * Number(l.valor || 0) - Number(l.descuento || 0))}</td>
            <td><button type="button" className="enlace" onClick={() => (setLineas(lineas.filter((_, j) => j !== i)), setVista(null))}>✕</button></td>
          </tr>))}
          <tr><td colSpan={9}><button type="button" className="enlace" onClick={() => setLineas([...lineas, linea()])}>+ Línea</button></td></tr>
        </tbody>
      </table>
      <p className="ayuda">El activo fijo se causa a su cuenta 15; regístrelo además en Activos fijos para depreciarlo.</p>
      {vista && (
        <div className="vista-compra">
          <h4>Asiento que se registrará</h4>
          <table className="tabla-contable"><thead><tr><th>Cuenta</th><th>Detalle</th><th className="num">Débito</th><th className="num">Crédito</th></tr></thead>
            <tbody>{vista.lineas.map((x, i) => <tr key={i}><td>{x.cuenta}</td><td>{x.descripcion}</td>
              <td className="num">{Number(x.debito) ? pesos(x.debito) : ""}</td><td className="num">{Number(x.credito) ? pesos(x.credito) : ""}</td></tr>)}</tbody></table>
          <p>Base {pesos(vista.base)} · IVA {pesos(vista.iva)} · Retenciones {pesos(vista.retenciones)} · <b>Por pagar {pesos(vista.por_pagar)}</b>
            {vista.inventario ? ` · ${vista.inventario} producto(s) entran al inventario` : ""}</p>
          {vista.avisos.map((a) => <p key={a} className="ayuda">⚠ {a}</p>)}
        </div>
      )}
      <div className="acciones">
        <button type="button" className="secundario" disabled={ocupado} onClick={() => enviar(false)}>Ver asiento</button>
        <button type="button" disabled={ocupado || !vista} onClick={() => enviar(true)} title={vista ? "" : "Primero revise el asiento"}>Registrar factura de compra</button>
      </div>
    </div>
  );
}

function Nuevo({ inicial, setMensaje, alGuardar }) {
  const vacia = () => ({ k: Math.random(), cuenta: null, tercero: null, descripcion: "", debito: "", credito: "", documento: "", vence: "" });
  const [cab, setCab] = useState({ clase: inicial?.clase || "MAN", fecha: hoyISO(), descripcion: inicial?.descripcion || "" });
  const [lineas, setLineas] = useState(inicial?.lineas?.map((l) => ({ ...vacia(), ...l })) || [vacia(), vacia()]);
  const d = lineas.reduce((s, l) => s + Number(l.debito || 0), 0), c = lineas.reduce((s, l) => s + Number(l.credito || 0), 0);
  const cambia = (i, k, v) => setLineas(lineas.map((l, j) => (j === i ? { ...l, [k]: v, ...(k === "cuenta" || k === "tercero" ? { lado: null } : {}) } : l)));
  const [cruce, setCruce] = useState(null);  // índice de la línea con el estado de cuenta abierto
  const abrirCruce = (i) => {
    const l = lineas[i];
    if (!tipoCartera(l.cuenta?.codigo)) return;
    if (!l.tercero) return setMensaje({ error: "Elija primero el tercero para ver su estado de cuenta." });
    setCruce(i);
  };
  const elegirCruce = (x) => {
    setLineas(lineas.map((l, j) => (j !== cruce ? l : { ...l, documento: x.documento, vence: x.vence, lado: x.lado,
      debito: x.lado === "debito" ? String(x.valor ?? l.debito ?? "") : "", credito: x.lado === "credito" ? String(x.valor ?? l.credito ?? "") : "" })));
    setCruce(null);
  };
  async function guardar(e) {
    e.preventDefault();
    try {
      const r = await json("/api/contabilidad/comprobantes/", "POST", {
        ...cab, lineas: lineas.filter((l) => l.cuenta && (Number(l.debito) || Number(l.credito))).map((l) => ({
          cuenta: l.cuenta.id, tercero: l.tercero?.id ?? null, descripcion: l.descripcion || cab.descripcion,
          debito: l.debito || "0", credito: l.credito || "0", documento: l.documento, vence: l.vence || null })),
        pago_programado: inicial?.pago_programado ?? null });
      setMensaje({ ok: `Se registró el comprobante ${r.clase}-${r.numero}.` });
      alGuardar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  const selector = (
    <label>Comprobante<select value={cab.clase} onChange={(e) => setCab({ ...cab, clase: e.target.value })}>
      {CLASES_A_MANO.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></label>
  );
  if (cab.clase === "FCO") return <FacturaCompra selector={selector} setMensaje={setMensaje} alGuardar={alGuardar} />;
  if (cab.clase === "DS") {
    return (
      <div className="tarjeta nuevo-comprobante">
        <div className="cabecera">{selector}</div>
        <p className="ayuda">Compra a quien no está obligado a facturar: la empresa emite el documento soporte electrónico ante la DIAN y,
          si lleva la contabilidad en Kaizen, queda causado.</p>
        <NuevoSoporte ocupado={false} cerrar={() => setCab({ ...cab, clase: "MAN" })}
          emitir={(cuerpo) => api("/api/fe/documentos-soporte/", { method: "POST", body: JSON.stringify(cuerpo) })
            .then((x) => (setMensaje({ ok: `Documento soporte ${x.numero}: ${x.estado_nombre.toLowerCase()}.` }), alGuardar()))
            .catch((e) => setMensaje({ error: e.message }))} />
      </div>
    );
  }
  return (
    <form className="tarjeta nuevo-comprobante" onSubmit={guardar}>
      <div className="cabecera">
        <label>Comprobante<select value={cab.clase} onChange={(e) => setCab({ ...cab, clase: e.target.value })}>
          {CLASES_A_MANO.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></label>
        <label>Fecha<input type="date" required value={cab.fecha} onChange={(e) => setCab({ ...cab, fecha: e.target.value })} /></label>
        <label>Descripción<input required value={cab.descripcion} onChange={(e) => setCab({ ...cab, descripcion: e.target.value })} maxLength={300} /></label>
      </div>
      {AYUDA_CLASE[cab.clase] && <p className="ayuda">{AYUDA_CLASE[cab.clase]}{inicial?.lineas ? " Puede cambiar los valores para abonos parciales." : ""}</p>}
      <table className="tabla-contable editable">
        <thead><tr><th>Cuenta</th><th>Tercero</th><th>Detalle</th><th>Documento cruce</th><th>Vence</th><th className="num">Débito</th><th className="num">Crédito</th><th /></tr></thead>
        <tbody>
          {lineas.map((l, i) => (
            <tr key={l.k}>
              <td><BuscaCuenta valor={l.cuenta} alElegir={(x) => cambia(i, "cuenta", x)} /></td>
              <td><BuscaTercero valor={l.tercero} alElegir={(x) => cambia(i, "tercero", x)} /></td>
              <td><input value={l.descripcion} onChange={(e) => cambia(i, "descripcion", e.target.value)} /></td>
              <td>{tipoCartera(l.cuenta?.codigo) ? (
                <button type="button" className="campo-cruce" onClick={() => abrirCruce(i)} title="Ver estado de cuenta">
                  {l.documento || "Elegir documento…"}</button>
              ) : <input value={l.documento} maxLength={40} placeholder="FE-123" onChange={(e) => cambia(i, "documento", e.target.value)} />}</td>
              <td><input type="date" value={l.vence} onChange={(e) => cambia(i, "vence", e.target.value)} /></td>
              <td><input className="num" type="number" min="0" step="0.01" value={l.debito} onChange={(e) => (cambia(i, "debito", e.target.value))} disabled={l.lado === "credito" || !!Number(l.credito)} /></td>
              <td><input className="num" type="number" min="0" step="0.01" value={l.credito} onChange={(e) => cambia(i, "credito", e.target.value)} disabled={l.lado === "debito" || !!Number(l.debito)} /></td>
              <td>{lineas.length > 2 && <button type="button" className="enlace" onClick={() => setLineas(lineas.filter((_, j) => j !== i))}>Quitar</button>}</td>
            </tr>
          ))}
        </tbody>
        <tfoot><tr><td colSpan={5}><button type="button" className="enlace" onClick={() => setLineas([...lineas, vacia()])}>+ Línea</button></td>
          <td className="num">{pesos(d)}</td><td className="num">{pesos(c)}</td><td /></tr></tfoot>
      </table>
      {cruce !== null && <CruceCartera linea={lineas[cruce]} fecha={cab.fecha} alElegir={elegirCruce} alCerrar={() => setCruce(null)} />}
      <div className="pie">
        <span className={d === c && d > 0 ? "cuadra" : "descuadra"}>{d === c && d > 0 ? "Cuadra" : `Diferencia ${pesos(d - c)}`}</span>
        <button disabled={d !== c || d === 0}>Registrar {CLASES_A_MANO.find(([v]) => v === cab.clase)[1].toLowerCase()}</button>
      </div>
    </form>
  );
}

function Balance({ setMensaje, irAuxiliar }) {
  const [f, setF] = useState({ desde: inicioAnio(), hasta: hoyISO(), nivel: "4", por_tercero: "", cuenta_desde: "", cuenta_hasta: "" });
  const [b, setB] = useState(null);
  const cargar = () => api(`/api/contabilidad/balance/?${new URLSearchParams(f)}`).then(setB).catch((e) => setMensaje({ error: e.message }));
  const excel = () => descargar(`/api/contabilidad/balance/?${new URLSearchParams({ ...f, formato: "xlsx" })}`, `balance-prueba-${f.hasta}.xlsx`)
    .catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []);
  return (
    <div className="tarjeta">
      <form className="filtros" onSubmit={(e) => (e.preventDefault(), cargar())}>
        <input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} />
        <input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} />
        <select value={f.nivel} onChange={(e) => setF({ ...f, nivel: e.target.value })}>
          <option value="1">Clase</option><option value="2">Grupo</option><option value="4">Cuenta</option><option value="6">Subcuenta</option><option value="0">Auxiliar</option>
        </select>
        <label className="campo-si"><input type="checkbox" checked={!!f.por_tercero} onChange={(e) => setF({ ...f, por_tercero: e.target.checked ? "1" : "" })} />Con terceros</label>
        <button>Consultar</button>
        <button type="button" className="secundario" onClick={excel}>Excel</button>
      </form>
      {b && (
        <>
          {!b.cuadra && <p className="error">Las sumas no son iguales: revise los comprobantes.</p>}
          <table className="tabla-contable">
            <thead><tr><th>Código</th><th>Cuenta</th><th className="num">Saldo anterior</th><th className="num">Débitos</th><th className="num">Créditos</th><th className="num">Saldo final</th></tr></thead>
            <tbody>
              {b.filas.map((x) => (
                [<tr key={x.codigo} className={`nivel-${x.codigo.length}`} onClick={() => irAuxiliar(x.codigo)} title="Ver el auxiliar">
                  <td>{x.codigo}</td><td>{x.nombre}</td><td className="num">{pesos(x.saldo_anterior)}</td>
                  <td className="num">{pesos(x.debitos)}</td><td className="num">{pesos(x.creditos)}</td><td className="num"><b>{pesos(x.saldo_final)}</b></td>
                </tr>,
                ...(x.terceros || []).map((t) => (
                  <tr key={`${x.codigo}-${t.tercero_id}`} className="fila-tercero-balance">
                    <td /><td><small>{t.nit} · {t.nombre}</small></td><td className="num">{pesos(t.saldo_anterior)}</td>
                    <td className="num">{pesos(t.debitos)}</td><td className="num">{pesos(t.creditos)}</td><td className="num">{pesos(t.saldo_final)}</td>
                  </tr>
                ))]
              ))}
            </tbody>
            <tfoot><tr><td colSpan={3}>Sumas</td><td className="num">{pesos(b.totales.debitos)}</td><td className="num">{pesos(b.totales.creditos)}</td><td /></tr></tfoot>
          </table>
          {b.filas.length === 0 && <p className="sub">Sin movimientos en esas fechas.</p>}
        </>
      )}
    </div>
  );
}

const AGRUPAR = [["normal", "Normal"], ["tercero", "Agrupado por tercero"], ["mes", "Agrupado por mes"],
  ["mes_tercero", "Agrupado por mes y tercero"], ["centro", "Por centro de costo"], ["retenciones", "Retenciones y bases"]];

function Auxiliar({ setMensaje }) {
  const [f, setF] = useState({ cuenta_desde: auxInicial, cuenta_hasta: auxInicial, desde: inicioAnio(), hasta: hoyISO(),
    agrupar: "normal", tercero: "", centro: "" });
  const [a, setA] = useState(null);
  const [centros, setCentros] = useState([]);
  const params = (extra = {}) => new URLSearchParams(Object.fromEntries(Object.entries({ ...f, ...extra }).filter(([, v]) => v !== "")));
  const cargar = (filtros = f) => (filtros.cuenta_desde || filtros.cuenta_hasta || filtros.agrupar === "retenciones")
    && api(`/api/contabilidad/libro-auxiliar/?${params()}`).then(setA).catch((e) => setMensaje({ error: e.message }));
  const excel = () => descargar(`/api/contabilidad/libro-auxiliar/?${params({ formato: "xlsx" })}`, `libro-auxiliar-${f.hasta}.xlsx`)
    .catch((e) => setMensaje({ error: e.message }));
  useEffect(() => {
    api("/api/contabilidad/cuentas/?q=__ninguna__").then((r) => setCentros(r.centros)).catch(() => {});
    if (auxInicial) cargar();
    auxInicial = "";
  }, []);
  const solo = (v) => v.replace(/\D/g, "");
  const detalle = a && (a.agrupar === "normal" || a.agrupar === "retenciones");
  const ret = a?.agrupar === "retenciones";
  const columnas = detalle ? (ret ? 10 : 8) : 7;
  return (
    <div className="tarjeta libro-auxiliar">
      <form className="filtros" onSubmit={(e) => (e.preventDefault(), setA(null), cargar())}>
        <label>Cuenta desde<input placeholder="1" value={f.cuenta_desde} onChange={(e) => setF({ ...f, cuenta_desde: solo(e.target.value) })} /></label>
        <label>Cuenta hasta<input placeholder="96" value={f.cuenta_hasta} onChange={(e) => setF({ ...f, cuenta_hasta: solo(e.target.value) })} /></label>
        <label>Desde<input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} /></label>
        <label>Hasta<input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} /></label>
        <label>Tipo de informe<select value={f.agrupar} onChange={(e) => setF({ ...f, agrupar: e.target.value })}>
          {AGRUPAR.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></label>
        <label>Tercero<BuscaTercero alElegir={(t) => setF({ ...f, tercero: t?.id ?? "" })} /></label>
        {centros.length > 0 && <label>Centro de costo<select value={f.centro} onChange={(e) => setF({ ...f, centro: e.target.value })}>
          <option value="">Todos</option>{centros.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}</select></label>}
        <button>Consultar</button>
        {a && <button type="button" className="secundario" onClick={excel}>Exportar a Excel</button>}
      </form>
      {a && (a.cuentas.length === 0 ? <p className="vacio">No hay movimientos con esos filtros.</p> : (
        <div className="desplazable">
          <table className="tabla-contable">
            <thead>{detalle ? (
              <tr><th>Fecha</th><th>Comprobante</th><th>Tercero</th><th>Detalle</th><th>Documento</th>
                {ret && <><th className="num">Base</th><th className="num">Tarifa</th></>}
                <th className="num">Débito</th><th className="num">Crédito</th><th className="num">Saldo</th></tr>
            ) : (
              <tr>{a.agrupar.startsWith("mes") && <th>Mes</th>}{a.agrupar.includes("tercero") && <th>Tercero</th>}
                {a.agrupar === "centro" && <th>Centro de costo</th>}<th className="num">Movimientos</th>
                <th className="num">Débito</th><th className="num">Crédito</th><th className="num">Neto</th></tr>
            )}</thead>
            {a.cuentas.map((b) => (
              <tbody key={b.cuenta}>
                <tr className="encabezado-cuenta"><td colSpan={columnas - 1}><b>{b.cuenta} {b.nombre}</b> · saldo inicial</td>
                  <td className="num">{pesos(b.saldo_inicial)}</td></tr>
                {b.filas.map((m, i) => detalle ? (
                  <tr key={i} className={m.anulado ? "anulado" : ""}>
                    <td>{fecha(m.fecha)}</td><td>{m.comprobante}</td><td>{m.nit} {m.tercero}</td><td>{m.descripcion}</td><td>{m.documento}</td>
                    {ret && <><td className="num" title={m.base_estimada ? "Base tomada del comprobante" : ""}>{pesos(m.base)}{m.base_estimada ? "*" : ""}</td>
                      <td className="num">{m.tarifa != null ? `${Number(m.tarifa)} %` : ""}</td></>}
                    <td className="num">{Number(m.debito) ? pesos(m.debito) : ""}</td><td className="num">{Number(m.credito) ? pesos(m.credito) : ""}</td>
                    <td className="num">{pesos(m.saldo)}</td>
                  </tr>
                ) : (
                  <tr key={i}>{a.agrupar.startsWith("mes") && <td>{m.mes}</td>}{a.agrupar.includes("tercero") && <td>{m.nit} {m.tercero}</td>}
                    {a.agrupar === "centro" && <td>{m.centro_costo}</td>}<td className="num">{m.movimientos}</td>
                    <td className="num">{pesos(m.debito)}</td><td className="num">{pesos(m.credito)}</td><td className="num">{pesos(m.neto)}</td></tr>
                ))}
                <tr className="total-cuenta"><td colSpan={columnas - 3}>Total {b.cuenta}</td><td className="num">{pesos(b.debitos)}</td>
                  <td className="num">{pesos(b.creditos)}</td><td className="num">{pesos(b.saldo_final)}</td></tr>
              </tbody>
            ))}
            <tfoot><tr><td colSpan={columnas - 3}>Totales</td><td className="num">{pesos(a.debitos)}</td><td className="num">{pesos(a.creditos)}</td><td /></tr></tfoot>
          </table>
          {ret && <p className="ayuda">* Base tomada del comprobante (compras y gastos, o ingresos para 1355), porque la cuenta no tiene una sola tarifa configurada.</p>}
        </div>
      ))}
    </div>
  );
}

function Cierre({ resumen, setMensaje, recargar }) {
  const [anio, setAnio] = useState(new Date().getFullYear());
  const [auditoria, setAuditoria] = useState(null);
  const [justificacion, setJustificacion] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const estado = (m) => resumen.meses.find((x) => x.anio === anio && x.mes === m)?.cerrado;
  const auditar = (mes) => {
    setOcupado(true);
    setJustificacion("");
    return api(`/api/contabilidad/auditoria/?anio=${anio}&mes=${mes}`)
      .then((a) => (setAuditoria(a), a))
      .catch((e) => setMensaje({ error: e.message }))
      .finally(() => setOcupado(false));
  };
  const cambiar = async (mes, cerrar, conJustificacion = "") => {
    if (cerrar && !conJustificacion) {
      const a = await auditar(mes);
      if (!a) return;
      if (a.criticos) {
        setMensaje({ error: `${MESES[mes - 1]} ${anio} tiene ${a.criticos} hallazgo(s) crítico(s): corríjalos antes de cerrar.` });
        return;
      }
      if (!confirm(`¿Cerrar ${MESES[mes - 1]} ${anio}? Ya no se podrán registrar movimientos en ese mes.`)) return;
    }
    json("/api/contabilidad/periodos/", "POST", { anio, mes, cerrar, justificacion: conJustificacion })
      .then(() => (setMensaje({ ok: `${MESES[mes - 1]} ${anio} ${cerrar ? "cerrado" : "reabierto"}.` }), setAuditoria(null), recargar()))
      .catch((e) => setMensaje({ error: e.message }));
  };
  return (
    <div className="tarjeta cierre">
      <div className="barra"><h4>Meses de {anio}</h4>
        <div><button className="secundario" onClick={() => setAnio(anio - 1)}>‹</button> <button className="secundario" onClick={() => setAnio(anio + 1)}>›</button></div></div>
      <p className="ayuda">Antes de cerrar, Kaizen audita el mes. Con hallazgos <b>críticos</b> el mes no se cierra: se corrigen, o el administrador
        cierra dejando una justificación que queda en la bitácora. Un mes cerrado no admite movimientos; solo el administrador reabre.</p>
      <div className="meses">
        {MESES.map((n, i) => (
          <div key={n} className={estado(i + 1) ? "mes cerrado" : "mes"}>
            <b>{n}</b><span>{estado(i + 1) ? "Cerrado" : "Abierto"}</span>
            <button className="enlace" disabled={ocupado} onClick={() => auditar(i + 1)}>Auditar</button>
            <button className="enlace" disabled={ocupado} onClick={() => cambiar(i + 1, !estado(i + 1))}>{estado(i + 1) ? "Reabrir" : "Cerrar"}</button>
          </div>
        ))}
      </div>
      {auditoria && <ResultadoAuditoria a={auditoria} justificacion={justificacion} setJustificacion={setJustificacion}
        cerrar={() => cambiar(auditoria.mes, true, justificacion)} cerrado={estado(auditoria.mes)} />}
    </div>
  );
}

const MIN_JUSTIFICACION = 20;

function ResultadoAuditoria({ a, justificacion, setJustificacion, cerrar, cerrado }) {
  const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
  return (
    <div className="auditoria">
      <div className="barra">
        <h4>Auditoría de {MESES[a.mes - 1]} {a.anio}</h4>
        <span><b className={a.criticos ? "malo" : "bueno"}>{a.criticos} crítico(s)</b> · {a.advertencias} advertencia(s) · {a.reglas} reglas revisadas</span>
      </div>
      {!a.hallazgos.length && <p className="bueno">Sin hallazgos: el mes cumple todas las reglas.</p>}
      {a.hallazgos.map((h, i) => (
        <details key={i} className={`hallazgo ${h.gravedad === "CRITICO" ? "critico" : "advertencia"}`} open={h.gravedad === "CRITICO"}>
          <summary><b>{h.gravedad === "CRITICO" ? "Crítico" : "Advertencia"}</b> · {h.titulo}{Number(h.valor) ? ` · ${pesos(h.valor)}` : ""}</summary>
          <p>{h.detalle}</p>
          {h.norma && <p className="ayuda">Norma: {h.norma}</p>}
          {!!h.evidencia.length && <ul>{h.evidencia.slice(0, 20).map((ev, j) => <li key={j}>{ev.texto}</li>)}
            {h.evidencia.length > 20 && <li>… y {h.evidencia.length - 20} más</li>}</ul>}
        </details>
      ))}
      {!!a.errores?.length && <p className="ayuda">Reglas que no se pudieron revisar: {a.errores.join("; ")}</p>}
      {a.criticos > 0 && !cerrado && (
        <div className="justificar">
          <label>Cierre con hallazgos (solo administrador). Justificación, mínimo {MIN_JUSTIFICACION} caracteres:
            <textarea rows={3} value={justificacion} onChange={(e) => setJustificacion(e.target.value)} /></label>
          <button disabled={justificacion.trim().length < MIN_JUSTIFICACION} onClick={cerrar}>Cerrar con justificación</button>
        </div>
      )}
    </div>
  );
}

const pesosWO = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });

/** Migración desde World Office: listado de terceros (Excel) + balance de prueba por tercero (PDF). */
function MigrarWO({ setMensaje, recargar }) {
  const [terceros, setTerceros] = useState(null);
  const [balance, setBalance] = useState(null);
  const [corte, setCorte] = useState("");
  const [resultados, setResultados] = useState(true);
  const [vista, setVista] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  const enviar = async (registrar) => {
    setOcupado(true);
    try {
      const fd = new FormData();
      fd.append("balance", balance);
      if (terceros) fd.append("terceros", terceros);
      fd.append("fecha", corte);
      fd.append("incluir_resultados", resultados ? "1" : "0");
      if (registrar) fd.append("registrar", "1");
      const r = await api("/api/contabilidad/migrar-wo/", { method: "POST", body: fd });
      setVista(r);
      if (r.registrado) {
        setMensaje({ ok: `Migración registrada: comprobante INI-${r.registrado.numero} con ${r.lineas_saldo} saldos.` });
        recargar();
      }
    } catch (x) {
      setMensaje({ error: x.message });
    } finally {
      setOcupado(false);
    }
  };
  return (
    <form className="tarjeta migrar-wo" onSubmit={(e) => (e.preventDefault(), enviar(false))}>
      <h4>Migrar desde World Office</h4>
      <p className="ayuda">En World Office exporte el <b>listado de terceros con direcciones</b> (Excel) e imprima a PDF el <b>balance de prueba por tercero</b>
        hasta la fecha de corte. Kaizen crea los terceros (catálogo común a todos los clientes), el plan de cuentas y los saldos iniciales.
        Primero se revisa la vista previa; nada se registra hasta confirmar.</p>
      <div className="campos-wo">
        <label>Terceros (Excel) <input type="file" accept=".xlsx" onChange={(e) => (setTerceros(e.target.files[0]), setVista(null))} /></label>
        <label>Balance por tercero (PDF) <input type="file" accept=".pdf" onChange={(e) => (setBalance(e.target.files[0]), setVista(null))} /></label>
        <label>Fecha de corte <input type="date" required value={corte} onChange={(e) => (setCorte(e.target.value), setVista(null))} /></label>
        <label className="campo-si"><input type="checkbox" checked={resultados} onChange={(e) => (setResultados(e.target.checked), setVista(null))} />
          Incluir ingresos, gastos y costos del año (desmarque si el corte es después del cierre)</label>
      </div>
      <button disabled={!balance || !corte || ocupado}>{ocupado && !vista ? "Leyendo…" : "Vista previa"}</button>
      {vista && (
        <div className="vista-wo">
          <p><b>{vista.empresa}</b> · NIT {vista.nit} · {vista.periodo}</p>
          <ul>
            <li>{vista.cuentas} cuentas ({vista.cuentas_movimiento} de movimiento)</li>
            <li>{vista.terceros_listado} terceros en el listado, {vista.terceros_nuevos} nuevos en el catálogo</li>
            <li>{vista.lineas_saldo} saldos · débitos {pesosWO(vista.total_debitos)} · créditos {pesosWO(vista.total_creditos)}</li>
          </ul>
          {vista.errores.map((x, i) => <p key={i} className="error">{x}</p>)}
          {vista.avisos.map((x, i) => <p key={i} className="sub">{x}</p>)}
          {!vista.registrado && vista.errores.length === 0 && (
            <button type="button" disabled={ocupado} onClick={() => confirm(`¿Registrar la migración al ${corte}? Crea terceros, plan de cuentas y el comprobante de saldos iniciales.`) && enviar(true)}>
              {ocupado ? "Registrando…" : "Registrar migración"}</button>
          )}
        </div>
      )}
    </form>
  );
}

/** Migración con el libro auxiliar de WO: saldo inicial al día anterior y cada comprobante original. */
function MigrarWOAuxiliar({ setMensaje, recargar }) {
  const [auxiliar, setAuxiliar] = useState(null);
  const [terceros, setTerceros] = useState(null);
  const [balance, setBalance] = useState(null);
  const [vista, setVista] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  const cambiar = (fn) => (e) => (fn(e.target.files[0]), setVista(null));
  const enviar = async (registrar) => {
    setOcupado(true);
    try {
      const fd = new FormData();
      fd.append("auxiliar", auxiliar);
      if (terceros) fd.append("terceros", terceros);
      if (balance) fd.append("balance", balance);
      if (registrar) fd.append("registrar", "1");
      const r = await api("/api/contabilidad/migrar-wo-auxiliar/", { method: "POST", body: fd });
      setVista(r);
      if (r.registrado) {
        setMensaje({ ok: `Migración registrada: ${r.registrado.comprobantes} comprobantes (saldo inicial y documentos de World Office).` });
        recargar();
      }
    } catch (x) {
      setMensaje({ error: x.message });
    } finally {
      setOcupado(false);
    }
  };
  return (
    <form className="tarjeta migrar-wo" onSubmit={(e) => (e.preventDefault(), enviar(false))}>
      <h4>Migrar desde World Office con el libro auxiliar</h4>
      <p className="ayuda">En World Office imprima a PDF el <b>libro auxiliar</b> de todas las cuentas desde el 1 de enero (por ejemplo, del
        01/01/2026 al corte). Kaizen registra el saldo inicial al 31 de diciembre anterior —la columna del año anterior en los estados
        financieros— y cada comprobante con su documento original de WO (FV, RC, CE, NC…). Opcionales: el <b>listado de terceros</b> (Excel),
        para identificar a los terceros, y el <b>balance de prueba por tercero al 31 de diciembre anterior</b> (PDF), para que el saldo
        inicial de cartera y proveedores quede por tercero.</p>
      <div className="campos-wo">
        <label>Libro auxiliar (PDF) <input type="file" accept=".pdf" onChange={cambiar(setAuxiliar)} /></label>
        <label>Terceros (Excel, opcional) <input type="file" accept=".xlsx" onChange={cambiar(setTerceros)} /></label>
        <label>Balance por tercero al 31/12 anterior (PDF, opcional) <input type="file" accept=".pdf" onChange={cambiar(setBalance)} /></label>
      </div>
      <button disabled={!auxiliar || ocupado}>{ocupado && !vista ? "Leyendo…" : "Vista previa"}</button>
      {vista && (
        <div className="vista-wo">
          <p><b>{vista.empresa}</b> · NIT {vista.nit} · {vista.periodo}</p>
          <ul>
            <li>{vista.cuentas} cuentas · {vista.movimientos} movimientos · {vista.comprobantes} comprobantes</li>
            <li>Saldo inicial al {fecha(vista.saldo_inicial_al)}: {vista.lineas_saldo_inicial} saldos</li>
            <li>Por tipo: {Object.entries(vista.por_tipo).map(([t, n]) => `${t} ${n}`).join(" · ")}</li>
            {vista.terceros_sin_identificar > 0 && <li>{vista.terceros_sin_identificar} terceros sin identificar</li>}
          </ul>
          <table className="tabla compacta">
            <thead><tr><th>Mes</th><th className="num">Comprobantes</th><th className="num">Débitos</th></tr></thead>
            <tbody>{vista.por_mes.map((m) => (
              <tr key={m.mes}><td>{m.mes}</td><td className="num">{m.comprobantes}</td><td className="num">{pesosWO(m.debitos)}</td></tr>))}</tbody>
          </table>
          {vista.errores.map((x, i) => <p key={i} className="error">{x}</p>)}
          {vista.avisos.map((x, i) => <p key={i} className="sub">{x}</p>)}
          {!vista.registrado && vista.errores.length === 0 && (
            <button type="button" disabled={ocupado} onClick={() => confirm(`¿Registrar ${vista.comprobantes} comprobantes de World Office y el saldo inicial?`) && enviar(true)}>
              {ocupado ? "Registrando…" : "Registrar migración"}</button>
          )}
        </div>
      )}
    </form>
  );
}

/** Cartera (lo que deben los clientes) o proveedores (lo que se les debe), por tercero y edad de vencimiento. */
function Cartera({ tipo, setMensaje, armar, irFormatos }) {
  const [corte, setCorte] = useState(hoyISO());
  const [d, setD] = useState(null);
  const [abierto, setAbierto] = useState(null);
  const [sel, setSel] = useState({}); // "tercero|documento" → { t, x }
  const clave = (t, x) => `${t.tercero_id}|${x.documento}`;
  const marcar = (t, x) => setSel((s) => { const n = { ...s }; const k = clave(t, x); if (n[k]) delete n[k]; else n[k] = { t, x }; return n; });
  const elegidos = Object.values(sel);
  const totalSel = elegidos.reduce((s, { x }) => s + Number(x.saldo), 0);
  const esCobro = tipo === "CXC";
  const [archivo, setArchivo] = useState(false);
  function armarComprobante() {
    const lineas = elegidos.map(({ t, x }) => ({
      cuenta: x.cuenta && { id: x.cuenta.id, texto: `${x.cuenta.codigo} ${x.cuenta.nombre}` },
      tercero: t.tercero_id ? { id: t.tercero_id, nit: t.nit, nombre: t.nombre } : null,
      documento: x.documento === "Sin documento" ? "" : x.documento,
      descripcion: `${esCobro ? "Abono" : "Pago"} ${x.documento}`,
      debito: esCobro ? "" : String(x.saldo), credito: esCobro ? String(x.saldo) : "",
    }));
    lineas.push({ cuenta: null, tercero: null, descripcion: esCobro ? "Recaudo" : "Pago",
      debito: esCobro ? String(totalSel.toFixed(2)) : "", credito: esCobro ? "" : String(totalSel.toFixed(2)) });
    const nombres = [...new Set(elegidos.map(({ t }) => t.nombre))];
    armar({ k: Math.random(), clase: esCobro ? "RC" : "CE", lineas,
      descripcion: `${esCobro ? "Recaudo de" : "Pago a"} ${nombres.slice(0, 2).join(", ")}${nombres.length > 2 ? ` y ${nombres.length - 2} más` : ""}` });
  }
  useEffect(() => {
    api(`/api/contabilidad/cartera/?tipo=${tipo}&corte=${corte}`).then(setD).catch((e) => setMensaje({ error: e.message }));
  }, [tipo, corte]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <p className="vacio">Cargando…</p>;
  const vencida = d.edades.filter((x) => x !== "Por vencer" && x !== "A favor").reduce((t, x) => t + Number(d.totales[x]), 0);
  return (
    <div className="tarjeta cartera">
      <div className="barra-cartera">
        <h4>{tipo === "CXC" ? "Cartera de clientes" : "Cuentas por pagar a proveedores"}</h4>
        <label>Corte <input type="date" value={corte} onChange={(e) => setCorte(e.target.value)} /></label>
      </div>
      <div className="resumen-edades">
        <div><span>Total</span><b>{pesos(d.total)}</b></div>
        <div className={vencida > 0 ? "vencida" : ""}><span>Vencida</span><b>{pesos(vencida)}</b></div>
        {d.edades.filter((x) => Number(d.totales[x]) !== 0).map((x) => <div key={x}><span>{x}</span><b>{pesos(d.totales[x])}</b></div>)}
      </div>
      {elegidos.length > 0 && (
        <div className="barra-seleccion">
          <span>{elegidos.length} {elegidos.length === 1 ? "documento" : "documentos"} · <b>{pesos(totalSel)}</b></span>
          <button onClick={armarComprobante}>{esCobro ? "Cobrar en recibo de caja" : "Pagar en comprobante de egreso"}</button>
          {!esCobro && <button className="secundario" onClick={() => setArchivo(true)}>Archivo para el banco</button>}
          <button className="secundario" onClick={() => setSel({})}>Quitar selección</button>
        </div>
      )}
      {d.terceros.length === 0 ? <p className="sub">No hay saldos a esta fecha.</p> : (
        <table className="tabla">
          <thead><tr><th>Tercero</th>{d.edades.map((x) => <th key={x} className="num">{x}</th>)}<th className="num">Total</th></tr></thead>
          <tbody>
            {d.terceros.map((t) => [
              <tr key={t.tercero_id ?? "sin"} className="fila-tercero" onClick={() => setAbierto(abierto === t.tercero_id ? null : t.tercero_id)}>
                <td><b>{t.nombre}</b><br /><small className="sub">{t.nit}</small></td>
                {d.edades.map((x) => <td key={x} className="num">{Number(t.edades[x]) ? pesos(t.edades[x]) : ""}</td>)}
                <td className="num"><b>{pesos(t.total)}</b></td>
              </tr>,
              abierto === t.tercero_id && (
                <tr key={`${t.tercero_id}-d`} className="detalle-docs"><td colSpan={d.edades.length + 2}>
                  <table><thead><tr><th /><th>Documento</th><th>Fecha</th><th>Vence</th><th className="num">Días vencido</th><th className="num">Saldo</th><th>Comprobantes</th></tr></thead>
                    <tbody>{t.documentos.map((x) => (
                      <tr key={x.documento}>
                        <td>{Number(x.saldo) > 0 && x.cuenta && <input type="checkbox" checked={!!sel[clave(t, x)]} onChange={() => marcar(t, x)}
                          title={esCobro ? "Cobrar en un recibo de caja" : "Pagar en un comprobante de egreso"} />}</td>
                        <td>{x.documento}</td><td>{fecha(x.fecha)}</td><td>{fecha(x.vence)}</td>
                        <td className="num">{x.dias_vencido || ""}</td><td className="num">{pesos(x.saldo)}</td><td><small>{x.comprobantes.join(", ")}</small></td></tr>
                    ))}</tbody></table>
                </td></tr>
              ),
            ])}
          </tbody>
        </table>
      )}
      {archivo && <ArchivoBanco setMensaje={setMensaje} alCerrar={() => setArchivo(false)} irFormatos={() => (setArchivo(false), irFormatos?.())}
        pagos={elegidos.map(({ t, x }) => ({ tercero: t.tercero_id ? { id: t.tercero_id, nit: t.nit, nombre: t.nombre } : null,
          valor: x.saldo, referencia: x.documento === "Sin documento" ? "" : x.documento }))} />}
      <p className="ayuda">Abra un tercero, marque los documentos y pulse «{esCobro ? "Cobrar en recibo de caja" : "Pagar en comprobante de egreso"}»:
        el comprobante sale armado con el documento cruce; solo falta elegir la cuenta de caja o bancos.</p>
    </div>
  );
}

const CLASES_PUC = [["", "Todas las clases"], ["1", "1 Activo"], ["2", "2 Pasivo"], ["3", "3 Patrimonio"], ["4", "4 Ingresos"],
  ["5", "5 Gastos"], ["6", "6 Costos de ventas"], ["7", "7 Costos de producción"], ["8", "8 Orden deudoras"], ["9", "9 Orden acreedoras"]];

/** PUC comercial común (hasta subcuenta) + auxiliares de la empresa; activar o desactivar cuentas. */
function PlanCuentas({ puede, setMensaje }) {
  const [f, setF] = useState({ q: "", clase: "1", estado: "" });
  const [d, setD] = useState(null);
  const [nueva, setNueva] = useState(null); // {padre, nombre, sufijo}
  const [ocupado, setOcupado] = useState(false);
  const cargar = () => api(`/api/contabilidad/plan/?${new URLSearchParams(f)}`).then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, [f.clase, f.estado]); // eslint-disable-line react-hooks/exhaustive-deps
  const accion = async (fn, ok) => {
    setOcupado(true);
    try {
      const r = await fn();
      setMensaje({ ok: typeof ok === "function" ? ok(r) : ok });
      await cargar();
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setOcupado(false);
    }
  };
  if (!d) return <p className="vacio">Cargando el plan de cuentas…</p>;
  const puedeAuxiliar = (c) => c.activa && !c.hijas && (c.codigo.length === 6 || c.codigo.length === 4);
  return (
    <div className="tarjeta plan-cuentas">
      {!d.tiene_puc && (
        <div className="alerta">
          <p>Esta empresa no tiene completo el <b>PUC comercial</b> (Decreto 2650 de 1993). Al aplicarlo se crean las cuentas que faltan hasta subcuenta y
            los niveles 1 a 6 quedan con el nombre común a todas las empresas. Las auxiliares propias se conservan.</p>
          {puede && <button disabled={ocupado} onClick={() => accion(() => json("/api/contabilidad/plan/aplicar/", "POST", {}),
            (r) => `PUC aplicado: ${r.creadas} cuentas nuevas, ${r.renombradas} nombres unificados.${r.no_estandar.length ? ` Cuentas propias fuera del decreto: ${r.no_estandar.join(", ")}.` : ""}`)}>
            Aplicar PUC comercial</button>}
        </div>
      )}
      <form className="filtros" onSubmit={(e) => (e.preventDefault(), cargar())}>
        <input placeholder="Código o nombre" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
        <select value={f.clase} onChange={(e) => setF({ ...f, clase: e.target.value })}>{CLASES_PUC.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select>
        <select value={f.estado} onChange={(e) => setF({ ...f, estado: e.target.value })}>
          <option value="">Activas e inactivas</option><option value="activas">Solo activas</option><option value="inactivas">Solo inactivas</option></select>
        <button>Buscar</button>
        <span className="sub">{d.total} cuentas en la empresa</span>
      </form>
      <p className="ayuda">Clases, grupos, cuentas y subcuentas (hasta 6 dígitos) son el PUC común: no se renombran. Cada empresa activa lo que usa y crea
        sus <b>auxiliares de 8 dígitos</b> debajo de una subcuenta; desde ese momento el movimiento va en las auxiliares.</p>
      <table className="tabla-contable plan">
        <thead><tr><th>Código</th><th>Nombre</th><th>Nivel</th><th>Movimiento</th>{puede && <th>Activa</th>}{puede && <th />}</tr></thead>
        <tbody>
          {d.cuentas.map((c) => [
            <tr key={c.id} className={`nivel-${c.codigo.length} ${c.activa ? "" : "inactiva"}`}>
              <td className="codigo">{c.codigo}</td>
              <td style={{ paddingLeft: `${Math.min(c.codigo.length, 8) * 6}px` }}>{c.nombre}
                {!c.estandar && c.codigo.length <= 6 && <small className="sub"> · fuera del PUC</small>}</td>
              <td>{c.nivel}</td>
              <td>{c.movimiento ? "Sí" : ""}</td>
              {puede && <td><input type="checkbox" checked={c.activa} disabled={ocupado}
                onChange={(e) => accion(() => json("/api/contabilidad/plan/activar/", "POST", { codigo: c.codigo, activa: e.target.checked }),
                  (r) => `${e.target.checked ? "Activadas" : "Desactivadas"} ${r.cambiadas} cuentas.`)} /></td>}
              {puede && <td>{puedeAuxiliar(c) && <button className="enlace" onClick={() => setNueva({ padre: c.codigo, nombre: "", sufijo: "" })}>+ Auxiliar</button>}</td>}
            </tr>,
            nueva?.padre === c.codigo && (
              <tr key={`${c.id}-n`} className="nueva-auxiliar"><td colSpan={puede ? 6 : 4}>
                <form onSubmit={(e) => (e.preventDefault(), accion(() => json("/api/contabilidad/plan/auxiliar/", "POST", nueva),
                  (r) => (setNueva(null), `Auxiliar ${r.codigo} ${r.nombre} creada.`)))}>
                  <span>{c.codigo}</span>
                  <input className="sufijo" maxLength={2} placeholder="01" value={nueva.sufijo} onChange={(e) => setNueva({ ...nueva, sufijo: e.target.value.replace(/\D/g, "") })} />
                  <input required autoFocus placeholder="Nombre de la auxiliar (ej. Bancolombia ahorros 123)" value={nueva.nombre} onChange={(e) => setNueva({ ...nueva, nombre: e.target.value })} />
                  <button disabled={ocupado}>Crear</button> <button type="button" className="secundario" onClick={() => setNueva(null)}>Cancelar</button>
                  <small className="sub">Deje el código vacío para tomar el siguiente libre.</small>
                </form>
              </td></tr>
            ),
          ])}
        </tbody>
      </table>
      {d.truncado && <p className="sub">Se muestran las primeras 3.000 cuentas: filtre por clase o busque por código.</p>}
    </div>
  );
}

/** Saldos iniciales (antes «Arranque»): migración completa desde World Office o balance por tercero a la fecha de corte.
 * Se muestra en Administración › Cargas masivas, junto con las demás cargas. */
/** Arranque de la contabilidad en un solo lugar: migración desde World Office, plan de cuentas y saldos iniciales. */
export function SaldosIniciales({ setMensaje, recargar = () => {} }) {
  const [saldos, setSaldos] = useState(null);
  const [modoWO, setModoWO] = useState("auxiliar");
  const [plan, setPlan] = useState(null);
  const [corte, setCorte] = useState(`${new Date().getFullYear() - 1}-12-31`);
  const subir = async (ruta, archivo, extra = {}) => {
    const fd = new FormData();
    fd.append("archivo", archivo);
    Object.entries(extra).forEach(([k, v]) => fd.append(k, v));
    return api(ruta, { method: "POST", body: fd });
  };
  return (
    <div className="arranque">
      <p className="ayuda">Arranque de la contabilidad: migre desde World Office (terceros, plan y saldos en un paso) o, si viene de otro
        programa, importe primero el plan de cuentas y luego los saldos iniciales.</p>
      <div className="tarjeta opciones-wo">
        <h4>¿Cómo migrar desde World Office?</h4>
        <label className="campo-si"><input type="radio" name="modo-wo" checked={modoWO === "auxiliar"} onChange={() => setModoWO("auxiliar")} />
          <span><b>Con el libro auxiliar (recomendado):</b> trae cada comprobante original de WO con su fecha, así se ve mes a mes.</span></label>
        <label className="campo-si"><input type="radio" name="modo-wo" checked={modoWO === "saldos"} onChange={() => setModoWO("saldos")} />
          <span><b>Con el balance de prueba:</b> solo los saldos a la fecha de corte.</span></label>
      </div>
      {modoWO === "auxiliar" ? <MigrarWOAuxiliar setMensaje={setMensaje} recargar={recargar} /> : <MigrarWO setMensaje={setMensaje} recargar={recargar} />}
      <form className="tarjeta" onSubmit={(e) => (e.preventDefault(), subir("/api/contabilidad/importar/plan/", plan)
        .then((r) => (setMensaje({ ok: `Plan de cuentas: ${r.creadas} cuentas nuevas y ${r.actualizadas} actualizadas.` }), recargar()))
        .catch((x) => setMensaje({ error: x.message })))}>
        <h4>Plan de cuentas desde Excel</h4>
        <p className="ayuda">Excel con las columnas <b>código</b> y <b>nombre</b> (y opcional «acepta movimiento» sí/no), exportado de SIIGO o
          World Office. Se puede volver a importar: actualiza sin duplicar.</p>
        <input type="file" accept=".xlsx" onChange={(e) => setPlan(e.target.files[0])} /> <button disabled={!plan}>Importar plan</button>
      </form>
      <form className="tarjeta" onSubmit={(e) => (e.preventDefault(), subir("/api/contabilidad/importar/saldos/", saldos, { fecha: corte })
        .then((r) => (setMensaje({ ok: `Saldos iniciales registrados en el comprobante ${r.clase}-${r.numero}.` }), recargar()))
        .catch((x) => setMensaje({ error: x.message })))}>
        <h4>Saldos iniciales desde Excel</h4>
        <p className="ayuda">Excel con <b>cuenta</b>, <b>NIT del tercero</b> (si la cuenta lo maneja), <b>débito</b> y <b>crédito</b>: el balance de prueba por tercero
          a la fecha de corte. Debe cuadrar; si algo falla no se registra nada. Suba uno de los dos: la migración de World Office o este Excel.</p>
        <label>Fecha de corte <input type="date" value={corte} onChange={(e) => setCorte(e.target.value)} /></label>
        <input type="file" accept=".xlsx" onChange={(e) => setSaldos(e.target.files[0])} /> <button disabled={!saldos}>Registrar saldos</button>
      </form>
    </div>
  );
}

// ============================================================================ activos fijos
const VACIO_ACTIVO = { codigo: "", nombre: "", grupo: "RES", area: "ADM", fecha_compra: hoyISO(), costo: "", valor_residual: "0",
  vida_util_meses: "", ubicacion: "", serie: "", factura: "", depreciacion_inicial: "0", meses_depreciados_inicial: "0" };

/** Registro de activos fijos, depreciación del mes, venta o retiro, carga desde Excel y cuadre con la contabilidad. */
function ActivosFijos({ puede, setMensaje }) {
  const [d, setD] = useState(null);
  const [panel, setPanel] = useState(null); // "nuevo" | "depreciar" | "cargar" | "cuadre" | {id}
  const [recarga, setRecarga] = useState(0);
  const [filtro, setFiltro] = useState("ACT");
  useEffect(() => {
    api(`/api/contabilidad/activos/${filtro ? `?estado=${filtro}` : ""}`).then(setD).catch((e) => setMensaje({ error: e.message }));
  }, [recarga, filtro]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <p className="vacio">Cargando…</p>;
  const listo = (msg) => (setMensaje({ ok: msg }), setPanel(null), setRecarga((n) => n + 1));
  const total = (k) => d.activos.reduce((t, a) => t + Number(a[k]), 0);
  return (
    <div className="tarjeta activos">
      <div className="barra-cartera">
        <h4>Activos fijos · {d.resumen.en_uso} en uso</h4>
        <select value={filtro} onChange={(e) => setFiltro(e.target.value)}>
          <option value="ACT">En uso</option><option value="VEN">Vendidos</option><option value="RET">Dados de baja</option><option value="">Todos</option>
        </select>
        <div className="acciones-activos">
          {puede && <button onClick={() => setPanel("nuevo")}>+ Activo</button>}
          {puede && <button className="secundario" onClick={() => setPanel("depreciar")}>Depreciar mes</button>}
          {puede && <button className="secundario" onClick={() => setPanel("cargar")}>Cargar desde Excel</button>}
          <button className="secundario" onClick={() => setPanel("cuadre")}>Cuadre con contabilidad</button>
        </div>
      </div>
      {panel === "nuevo" && <FormActivo grupos={d.grupos} areas={d.areas} cerrar={() => setPanel(null)} listo={listo} setMensaje={setMensaje} />}
      {panel === "depreciar" && <Depreciar cerrar={() => setPanel(null)} listo={listo} setMensaje={setMensaje} />}
      {panel === "cargar" && <CargarActivos cerrar={() => setPanel(null)} listo={listo} setMensaje={setMensaje} />}
      {panel === "cuadre" && <CuadreActivos cerrar={() => setPanel(null)} setMensaje={setMensaje} />}
      {panel?.id && <DetalleActivo id={panel.id} puede={puede} grupos={d.grupos} areas={d.areas} cerrar={() => setPanel(null)} listo={listo} setMensaje={setMensaje} />}
      {d.activos.length === 0 ? <p className="sub">No hay activos {filtro === "ACT" ? "en uso" : "con ese estado"}. Créelos uno a uno o cárguelos desde Excel.</p> : (
        <table className="tabla">
          <thead><tr><th>Código</th><th>Activo</th><th>Grupo</th><th>Compra</th><th className="num">Costo</th><th className="num">Depreciado</th>
            <th className="num">En libros</th><th className="num">Cuota mes</th><th className="num">Meses rest.</th></tr></thead>
          <tbody>{d.activos.map((a) => (
            <tr key={a.id} className="fila-tercero" onClick={() => setPanel({ id: a.id })}>
              <td>{a.codigo}</td><td><b>{a.nombre}</b>{a.ubicacion && <><br /><small className="sub">{a.ubicacion}</small></>}</td>
              <td><small>{a.grupo_nombre}</small></td><td>{fecha(a.fecha_compra)}</td>
              <td className="num">{pesos(a.costo)}</td><td className="num">{pesos(a.depreciado)}</td><td className="num">{pesos(a.valor_en_libros)}</td>
              <td className="num">{Number(a.cuota) ? pesos(a.cuota) : ""}</td><td className="num">{a.vida_util_meses ? a.meses_restantes : "—"}</td>
            </tr>))}
          </tbody>
          <tfoot><tr><td colSpan={4}><b>Total</b></td><td className="num"><b>{pesos(total("costo"))}</b></td><td className="num"><b>{pesos(total("depreciado"))}</b></td>
            <td className="num"><b>{pesos(total("valor_en_libros"))}</b></td><td className="num"><b>{pesos(total("cuota"))}</b></td><td /></tr></tfoot>
        </table>
      )}
      <p className="ayuda">La compra del activo se registra por causación o con un comprobante (débito a la cuenta 15); aquí se lleva su hoja de vida,
        la depreciación mensual en línea recta y la venta o el retiro. La vida útil sugerida sale de las tasas máximas del art. 137 del E.T.: ajústela si su política contable dice otra cosa.</p>
    </div>
  );
}

function FormActivo({ grupos, areas, inicial, cerrar, listo, setMensaje, soloDescriptivo }) {
  const [f, setF] = useState(inicial || VACIO_ACTIVO);
  const [sug, setSug] = useState(null);
  const [errores, setErrores] = useState({});
  const [cuentas, setCuentas] = useState({});
  useEffect(() => {
    if (soloDescriptivo) return;
    api(`/api/contabilidad/activos/sugerencia/?grupo=${f.grupo}&area=${f.area}`).then(setSug).catch(() => setSug(null));
  }, [f.grupo, f.area, soloDescriptivo]);
  const c = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const guardar = (e) => {
    e.preventDefault();
    const datos = { ...f, ...Object.fromEntries(Object.entries(cuentas).map(([k, v]) => [k, v?.id ?? null])) };
    for (const k of ["vida_util_meses", "inicio_depreciacion"]) if (datos[k] === "") delete datos[k];
    const ruta = inicial ? `/api/contabilidad/activos/${inicial.id}/` : "/api/contabilidad/activos/";
    json(ruta, inicial ? "PATCH" : "POST", datos)
      .then((a) => listo(`${inicial ? "Actualizado" : "Creado"} ${a.codigo} ${a.nombre}.`))
      .catch((x) => { setErrores(x.campos || {}); setMensaje({ error: x.message }); });
  };
  const err = (k) => errores[k] && <small className="error">{[].concat(errores[k]).join(" ")}</small>;
  return (
    <form className="panel-activo" onSubmit={guardar}>
      <h5>{inicial ? `Editar ${inicial.codigo}` : "Nuevo activo"}</h5>
      <div className="rejilla">
        <label>Código o placa <input value={f.codigo} onChange={c("codigo")} required />{err("codigo")}</label>
        <label className="ancho">Nombre <input value={f.nombre} onChange={c("nombre")} required /></label>
        {!soloDescriptivo && <label>Grupo <select value={f.grupo} onChange={c("grupo")}>{grupos.map((g) => <option key={g.id} value={g.id}>{g.nombre}</option>)}</select></label>}
        <label>Gasto de <select value={f.area} onChange={c("area")}>{areas.map((g) => <option key={g.id} value={g.id}>{g.nombre}</option>)}</select></label>
        {!soloDescriptivo && <>
          <label>Fecha de compra <input type="date" value={f.fecha_compra} onChange={c("fecha_compra")} required /></label>
          <label>Costo <input type="number" min="0" step="0.01" value={f.costo} onChange={c("costo")} required />{err("costo")}</label>
          <label>Valor residual <input type="number" min="0" step="0.01" value={f.valor_residual} onChange={c("valor_residual")} />{err("valor_residual")}</label>
          <label>Vida útil (meses) <input type="number" min="0" value={f.vida_util_meses} onChange={c("vida_util_meses")}
            placeholder={sug ? String(sug.vida_util_meses) : ""} />{err("vida_util_meses")}</label>
        </>}
        <label>Ubicación o responsable <input value={f.ubicacion} onChange={c("ubicacion")} /></label>
        <label>Serie / marca / modelo <input value={f.serie} onChange={c("serie")} /></label>
        <label>Factura de compra <input value={f.factura} onChange={c("factura")} /></label>
      </div>
      {!soloDescriptivo && <>
        <div className="rejilla">
          {[["cuenta_activo", "Cuenta del activo (15)"], ["cuenta_depreciacion", "Depreciación acumulada (1592)"], ["cuenta_gasto", "Gasto de depreciación"]].map(([k, n]) => (
            <label key={k}>{n}<BuscaCuenta valor={cuentas[k]} alElegir={(v) => setCuentas({ ...cuentas, [k]: v })} />
              <small className="sub">{cuentas[k] ? "" : sug?.nombres?.[k] ? `Sugerida: ${sug.nombres[k]}` : "Sin sugerencia: elíjala"}</small>{err(k)}</label>
          ))}
        </div>
        <details><summary>Viene depreciado de otro programa</summary>
          <div className="rejilla">
            <label>Depreciación acumulada al cargarlo <input type="number" min="0" step="0.01" value={f.depreciacion_inicial} onChange={c("depreciacion_inicial")} />{err("depreciacion_inicial")}</label>
            <label>Meses ya depreciados <input type="number" min="0" value={f.meses_depreciados_inicial} onChange={c("meses_depreciados_inicial")} />{err("meses_depreciados_inicial")}</label>
          </div>
        </details>
      </>}
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button><button>Guardar</button></div>
    </form>
  );
}

function Depreciar({ cerrar, listo, setMensaje }) {
  const hoy = new Date();
  const [anio, setAnio] = useState(hoy.getFullYear());
  const [mes, setMes] = useState(hoy.getMonth() + 1);
  const [prev, setPrev] = useState(null);
  const correr = (registrar) => json("/api/contabilidad/activos/depreciar/", "POST", { anio, mes, registrar })
    .then((r) => (registrar ? listo(`Depreciación de ${MESES[mes - 1]} ${anio} contabilizada en ${r.comprobante?.numero ?? "—"} por $${pesos(r.total)}.`) : setPrev(r)))
    .catch((e) => setMensaje({ error: e.message }));
  return (
    <div className="panel-activo">
      <h5>Depreciación del mes</h5>
      <div className="rejilla">
        <label>Año <input type="number" value={anio} onChange={(e) => (setAnio(Number(e.target.value)), setPrev(null))} /></label>
        <label>Mes <select value={mes} onChange={(e) => (setMes(Number(e.target.value)), setPrev(null))}>{MESES.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}</select></label>
      </div>
      {prev && (prev.activos.length === 0 ? <p className="sub">No hay nada por depreciar en ese mes.</p> : (
        <table className="tabla"><thead><tr><th>Activo</th><th>Gasto</th><th>Depreciación</th><th className="num">Valor</th></tr></thead>
          <tbody>{prev.activos.map((a) => <tr key={a.id}><td>{a.codigo} {a.nombre}</td><td>{a.cuenta_gasto}</td><td>{a.cuenta_depreciacion}</td><td className="num">{pesos(a.valor)}</td></tr>)}</tbody>
          <tfoot><tr><td colSpan={3}><b>Total</b></td><td className="num"><b>{pesos(prev.total)}</b></td></tr></tfoot></table>
      ))}
      <div className="acciones">
        <button type="button" className="secundario" onClick={cerrar}>Cerrar</button>
        <button type="button" className="secundario" onClick={() => correr(false)}>Ver cálculo</button>
        <button type="button" disabled={!prev || prev.activos.length === 0} onClick={() => correr(true)}>Contabilizar</button>
      </div>
      <p className="ayuda">Se corre mes a mes y en orden. Para corregir un mes, anule su comprobante en «Comprobantes» y vuelva a correrlo.</p>
    </div>
  );
}

function DetalleActivo({ id, puede, grupos, areas, cerrar, listo, setMensaje }) {
  const [a, setA] = useState(null);
  const [modo, setModo] = useState(null); // "editar" | "baja"
  useEffect(() => { api(`/api/contabilidad/activos/${id}/`).then(setA).catch((e) => setMensaje({ error: e.message })); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!a) return null;
  if (modo === "editar") return <FormActivo grupos={grupos} areas={areas} inicial={a} soloDescriptivo={!a.editable_todo} cerrar={() => setModo(null)} listo={listo} setMensaje={setMensaje} />;
  if (modo === "baja") return <BajaActivo activo={a} cerrar={() => setModo(null)} listo={listo} setMensaje={setMensaje} />;
  return (
    <div className="panel-activo">
      <h5>{a.codigo} · {a.nombre} <small className="sub">{a.estado_nombre}</small></h5>
      <div className="resumen-edades">
        <div><span>Costo</span><b>{pesos(a.costo)}</b></div><div><span>Depreciado</span><b>{pesos(a.depreciado)}</b></div>
        <div><span>En libros</span><b>{pesos(a.valor_en_libros)}</b></div><div><span>Vida útil</span><b>{a.vida_util_meses ? `${a.vida_util_meses} meses` : "No se deprecia"}</b></div>
      </div>
      <p className="sub">Activo: {a.cuentas.activo} · Depreciación: {a.cuentas.depreciacion || "—"} · Gasto: {a.cuentas.gasto || "—"}
        {Number(a.depreciacion_inicial) > 0 && ` · Llegó con ${pesos(a.depreciacion_inicial)} depreciados (${a.meses_depreciados_inicial} meses)`}</p>
      {a.depreciaciones.length > 0 && (
        <table className="tabla"><thead><tr><th>Mes</th><th>Comprobante</th><th className="num">Valor</th></tr></thead>
          <tbody>{a.depreciaciones.slice(0, 24).map((x) => <tr key={`${x.anio}-${x.mes}`}><td>{MESES[x.mes - 1]} {x.anio}</td><td>{x.comprobante}</td><td className="num">{pesos(x.valor)}</td></tr>)}</tbody></table>
      )}
      <div className="acciones">
        <button type="button" className="secundario" onClick={cerrar}>Cerrar</button>
        {puede && <button type="button" className="secundario" onClick={() => setModo("editar")}>Editar</button>}
        {puede && a.estado === "ACT" && <button type="button" className="peligro" onClick={() => setModo("baja")}>Vender o dar de baja</button>}
      </div>
    </div>
  );
}

function BajaActivo({ activo, cerrar, listo, setMensaje }) {
  const [f, setF] = useState({ motivo: "VEN", fecha: hoyISO(), precio: "", nota: "" });
  const [cuenta, setCuenta] = useState(null);
  const [tercero, setTercero] = useState(null);
  const enviar = (e) => {
    e.preventDefault();
    json(`/api/contabilidad/activos/${activo.id}/baja/`, "POST", { ...f, contrapartida: cuenta?.id, tercero: tercero?.id })
      .then((r) => listo(`${activo.codigo} ${f.motivo === "VEN" ? "vendido" : "dado de baja"}: comprobante ${r.comprobante}.`))
      .catch((x) => setMensaje({ error: x.message }));
  };
  const libros = Number(activo.valor_en_libros);
  const dif = f.motivo === "VEN" && f.precio !== "" ? Number(f.precio) - libros : null;
  return (
    <form className="panel-activo" onSubmit={enviar}>
      <h5>{activo.codigo} · {activo.nombre}: vender o dar de baja</h5>
      <div className="rejilla">
        <label>Qué pasó <select value={f.motivo} onChange={(e) => setF({ ...f, motivo: e.target.value })}><option value="VEN">Se vendió</option><option value="RET">Se da de baja (daño, pérdida, obsolescencia)</option></select></label>
        <label>Fecha <input type="date" value={f.fecha} onChange={(e) => setF({ ...f, fecha: e.target.value })} required /></label>
        {f.motivo === "VEN" && <>
          <label>Precio de venta <input type="number" min="0" step="0.01" value={f.precio} onChange={(e) => setF({ ...f, precio: e.target.value })} required /></label>
          <label>Dónde entra el dinero o la cuenta por cobrar<BuscaCuenta valor={cuenta} alElegir={setCuenta} /></label>
          <label>Comprador<BuscaTercero alElegir={setTercero} /></label>
        </>}
        <label className="ancho">Nota <input value={f.nota} onChange={(e) => setF({ ...f, nota: e.target.value })} /></label>
      </div>
      <p className="sub">Valor en libros hoy: <b>{pesos(libros)}</b>.
        {dif !== null && (dif >= 0 ? ` Utilidad en venta (4245): ${pesos(dif)}.` : ` Pérdida en venta (531015): ${pesos(-dif)}.`)}
        {f.motivo === "RET" && libros > 0 && ` El valor en libros va a pérdida por retiro (531030).`}
        {" "}Corra antes la depreciación hasta el mes anterior a la baja. El IVA de la venta, si aplica, se factura aparte.</p>
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button><button className="peligro">Registrar</button></div>
    </form>
  );
}

function CargarActivos({ cerrar, listo, setMensaje }) {
  const [archivo, setArchivo] = useState(null);
  const [r, setR] = useState(null);
  const enviar = (registrar) => {
    const fd = new FormData();
    fd.append("archivo", archivo);
    if (registrar) fd.append("registrar", "1");
    api("/api/contabilidad/activos/importar/", { method: "POST", body: fd })
      .then((x) => (registrar && x.creados.length && !x.errores.length ? listo(`Se cargaron ${x.creados.length} activos.`) : setR(x)))
      .catch((e) => setMensaje({ error: e.message }));
  };
  return (
    <div className="panel-activo">
      <h5>Cargar activos desde Excel</h5>
      <p className="ayuda">Para el arranque (por ejemplo, el inventario de activos de World Office). Columnas: Código, Nombre, Grupo o Cuenta, Fecha compra, Costo y, si aplica,
        Valor residual, Vida útil meses, Depreciación acumulada, Meses depreciados, Área, Ubicación y Serie. No contabiliza: los saldos de las cuentas 15 y 1592 ya
        entran con los saldos iniciales; después revise el cuadre.{" "}
        <a href="#" onClick={(e) => (e.preventDefault(), descargar("/api/contabilidad/activos/importar/", "plantilla-activos-kaizen.xlsx").catch((x) => setMensaje({ error: x.message })))}>Descargar plantilla</a></p>
      <input type="file" accept=".xlsx,.xlsm" onChange={(e) => (setArchivo(e.target.files[0]), setR(null))} />
      {r && <div className="resultado-carga">
        <p>{r.creados.length} activos · costo {pesos(r.total_costo)} · depreciación acumulada {pesos(r.total_depreciacion)}</p>
        {r.errores.length > 0 && <ul>{r.errores.map((x, i) => <li key={i} className="error">{x}</li>)}</ul>}
      </div>}
      <div className="acciones">
        <button type="button" className="secundario" onClick={cerrar}>Cerrar</button>
        <button type="button" className="secundario" disabled={!archivo} onClick={() => enviar(false)}>Revisar</button>
        <button type="button" disabled={!r || !r.creados.length || r.errores.length > 0} onClick={() => enviar(true)}>Cargar</button>
      </div>
    </div>
  );
}

function CuadreActivos({ cerrar, setMensaje }) {
  const [corte, setCorte] = useState(hoyISO());
  const [d, setD] = useState(null);
  useEffect(() => { api(`/api/contabilidad/activos/cuadre/?corte=${corte}`).then(setD).catch((e) => setMensaje({ error: e.message })); }, [corte]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="panel-activo">
      <h5>Cuadre del registro de activos con la contabilidad</h5>
      <label>Corte <input type="date" value={corte} onChange={(e) => setCorte(e.target.value)} /></label>
      {d && (d.filas.length === 0 ? <p className="sub">Sin saldos en las cuentas 15.</p> : <>
        <p className={d.cuadra ? "aviso-ok" : "alerta"}>{d.cuadra ? "El registro de activos cuadra con la contabilidad." : "Hay diferencias: revise las cuentas marcadas."}</p>
        <table className="tabla"><thead><tr><th>Cuenta</th><th className="num">Registro de activos</th><th className="num">Contabilidad</th><th className="num">Diferencia</th></tr></thead>
          <tbody>{d.filas.map((f) => <tr key={f.cuenta} className={Number(f.diferencia) ? "descuadra" : ""}><td>{f.cuenta} {f.nombre}</td>
            <td className="num">{pesos(f.registro)}</td><td className="num">{pesos(f.contabilidad)}</td><td className="num">{Number(f.diferencia) ? pesos(f.diferencia) : "✓"}</td></tr>)}</tbody></table>
      </>)}
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cerrar</button></div>
    </div>
  );
}

// ============================================================================ tarjetas y plataformas
/** Ventas con tarjeta, Rappi, DiDi…: por cobrar en auxiliares de la 1305 hasta que consignan; el abono las cruza. */
function Recaudos({ puede, setMensaje }) {
  const [d, setD] = useState(null);
  const [f, setF] = useState(null);
  const [banco, setBanco] = useState(null);
  const cargar = () => api("/api/contabilidad/recaudos/").then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <p className="vacio">Cargando…</p>;
  const n = (v) => Number(v || 0);
  const neto = f ? n(f.bruto) - n(f.comision) - n(f.iva_comision) - n(f.retefuente) - n(f.reteiva) - n(f.reteica) : 0;
  const preparar = () => json("/api/contabilidad/recaudos/preparar/", "POST", {})
    .then((r) => (setD({ ...d, formas: r.formas }), setMensaje(r.errores.length ? { error: r.errores.join(" · ") } : { ok: r.creadas.length ? `Creadas: ${r.creadas.join(", ")}.` : "Ya estaban creadas." })))
    .catch((e) => setMensaje({ error: e.message }));
  const abonar = (e) => {
    e.preventDefault();
    json("/api/contabilidad/recaudos/abono/", "POST", { ...f, banco: banco?.id })
      .then((r) => (setD({ ...d, formas: r.formas }), setF(null), setMensaje({ ok: `Abono registrado en ${r.comprobante}: llegaron $${pesos(r.neto)} al banco.` })))
      .catch((x) => setMensaje({ error: x.message }));
  };
  const c = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="tarjeta">
      <div className="barra-cartera"><h4>Tarjetas y plataformas por cobrar</h4>
        {puede && <button className="secundario" onClick={preparar}>Crear formas estándar (tarjetas, Rappi, DiDi, otras)</button>}</div>
      {d.formas.length === 0 ? <p className="sub">No hay formas de pago con cuenta 1305. Créelas con el botón: cada una queda con su auxiliar (13050501 Ventas con tarjeta, 13050502 Ventas Rappi…).</p> : (
        <table className="tabla"><thead><tr><th>Forma de cobro</th><th>Cuenta</th><th className="num">Por cobrar</th><th /></tr></thead>
          <tbody>{d.formas.map((x) => (
            <tr key={x.id}><td><b>{x.nombre}</b></td><td>{x.cuenta}</td><td className="num"><b>{pesos(x.por_cobrar)}</b></td>
              <td>{puede && Number(x.por_cobrar) > 0 && <button className="enlace" onClick={() => setF({ forma: x.id, nombre: x.nombre, fecha: hoyISO(), bruto: x.por_cobrar, comision: "", iva_comision: "", retefuente: "", reteiva: "", reteica: "", referencia: "" })}>Registrar abono</button>}</td></tr>
          ))}</tbody></table>
      )}
      {f && (
        <form className="panel-activo" onSubmit={abonar}>
          <h5>Abono de {f.nombre}</h5>
          <div className="rejilla">
            <label>Fecha del abono <input type="date" value={f.fecha} onChange={c("fecha")} required /></label>
            <label>Banco donde llegó<BuscaCuenta valor={banco} alElegir={setBanco} /></label>
            <label>Valor liquidado (ventas que paga) <input type="number" min="0" step="0.01" value={f.bruto} onChange={c("bruto")} required /></label>
            <label>Comisión <input type="number" min="0" step="0.01" value={f.comision} onChange={c("comision")} /></label>
            <label>IVA de la comisión <input type="number" min="0" step="0.01" value={f.iva_comision} onChange={c("iva_comision")} /></label>
            <label>Retención en la fuente <input type="number" min="0" step="0.01" value={f.retefuente} onChange={c("retefuente")} /></label>
            <label>ReteIVA <input type="number" min="0" step="0.01" value={f.reteiva} onChange={c("reteiva")} /></label>
            <label>ReteICA <input type="number" min="0" step="0.01" value={f.reteica} onChange={c("reteica")} /></label>
            <label className="ancho">Referencia (liquidación, extracto) <input value={f.referencia} onChange={c("referencia")} /></label>
          </div>
          <p className="sub">Llega al banco: <b>{pesos(neto)}</b>. La comisión va a 530515, su IVA a 240810 y las retenciones a 135515, 135517 y 135518.</p>
          <div className="acciones"><button type="button" className="secundario" onClick={() => setF(null)}>Cancelar</button><button disabled={!banco || neto <= 0}>Registrar</button></div>
        </form>
      )}
      <p className="ayuda">En el POS, cada forma de pago y cada plataforma usa estas cuentas (Configuración POS → formas de pago y plataformas). En la factura electrónica,
        el contado con tarjeta va a «Ventas con tarjeta» si está configurada en Facturación electrónica → Cuentas contables.</p>
    </div>
  );
}

// ============================================================================ certificados de retención
function Certificados({ setMensaje }) {
  const anio = new Date().getFullYear() - 1;
  const [f, setF] = useState({ tipo: "fuente", desde: `${anio}-01-01`, hasta: `${anio}-12-31` });
  const [d, setD] = useState(null);
  const [ver, setVer] = useState(null); // lista de terceros a imprimir
  const consultar = () => api(`/api/contabilidad/certificados/?${new URLSearchParams(f)}`).then((r) => (setD(r), setVer(null)))
    .catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { consultar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const c = (k) => (e) => setF({ ...f, [k]: e.target.value });
  if (ver && d) return (
    <div className="certificados-impresion">
      <div className="acciones no-imprimir"><button className="secundario" onClick={() => setVer(null)}>← Volver</button><button onClick={() => window.print()}>Imprimir o guardar en PDF</button></div>
      {ver.map((t) => <Certificado key={t.tercero_id} d={d} t={t} />)}
    </div>
  );
  return (
    <div className="tarjeta">
      <h4>Certificados de retención para proveedores</h4>
      <div className="rejilla">
        <label>Tipo <select value={f.tipo} onChange={c("tipo")}><option value="fuente">Retención en la fuente</option>
          <option value="iva">Retención de IVA</option><option value="ica">Retención de ICA</option></select></label>
        <label>Desde <input type="date" value={f.desde} onChange={c("desde")} /></label>
        <label>Hasta <input type="date" value={f.hasta} onChange={c("hasta")} /></label>
        <div className="acciones"><button onClick={consultar}>Consultar</button></div>
      </div>
      <p className="ayuda">Salen de la contabilidad: lo acreditado a la 2365 (sin salarios ni autorretenciones), 2367 y 2368 con tercero, y la base que el mismo comprobante llevó al gasto, costo o activo.</p>
      {d && (d.terceros.length === 0 ? <p className="sub">No hay retenciones con tercero en el periodo.</p> : (
        <>
          <div className="acciones"><button className="secundario" onClick={() => setVer(d.terceros)}>Ver todos ({d.terceros.length}) para imprimir</button></div>
          <table className="tabla"><thead><tr><th>NIT</th><th>Tercero</th><th className="num">Base</th><th className="num">Retenido</th><th /></tr></thead>
            <tbody>{d.terceros.map((t) => (
              <tr key={t.tercero_id}><td>{t.nit}{t.dv && `-${t.dv}`}</td><td>{t.nombre}</td><td className="num">{pesos(t.base)}</td><td className="num">{pesos(t.retenido)}</td>
                <td><button className="enlace" onClick={() => setVer([t])}>Certificado</button></td></tr>
            ))}
              <tr><td /><td><b>Total</b></td><td /><td className="num"><b>{pesos(d.total)}</b></td><td /></tr></tbody></table>
        </>
      ))}
    </div>
  );
}

function Certificado({ d, t }) {
  const r = d.retenedor;
  const anio = d.desde.slice(0, 4) === d.hasta.slice(0, 4) && d.desde.endsWith("01-01") && d.hasta.endsWith("12-31");
  return (
    <div className="certificado">
      <h3>CERTIFICADO DE {d.nombre.toUpperCase()}</h3>
      <p>{anio ? `Año gravable ${d.desde.slice(0, 4)}` : `Periodo del ${d.desde} al ${d.hasta}`}</p>
      <p><b>Retenedor:</b> {r.nombre} · NIT {r.nit}{r.dv && `-${r.dv}`}{r.direccion && ` · ${r.direccion}`}{r.ciudad && ` · ${r.ciudad}`}</p>
      <p><b>Retenido:</b> {t.nombre} · {t.nit.length >= 9 ? "NIT" : "C.C."} {t.nit}{t.dv && `-${t.dv}`}</p>
      <table className="tabla"><thead><tr><th>Concepto</th><th className="num">Base</th><th className="num">Tarifa</th><th className="num">Valor retenido</th></tr></thead>
        <tbody>{t.conceptos.map((c) => <tr key={c.concepto}><td>{c.concepto}</td><td className="num">{pesos(c.base)}</td>
          <td className="num">{c.tarifa == null ? "—" : `${c.tarifa} %`}</td><td className="num">{pesos(c.retenido)}</td></tr>)}
          <tr><td><b>Total</b></td><td className="num"><b>{pesos(t.base)}</b></td><td /><td className="num"><b>{pesos(t.retenido)}</b></td></tr></tbody></table>
      <p>Los valores retenidos fueron declarados y consignados oportunamente{r.ciudad && ` en ${r.ciudad}`}.</p>
      <p>Fecha de expedición: {d.expedido}</p>
      <p className="sub">Documento expedido sin firma autógrafa (art. 10 del Decreto 836 de 1991).</p>
    </div>
  );
}

// ============================================================================ conciliación bancaria
function Conciliacion({ puede, setMensaje }) {
  const [d, setD] = useState(null);
  const [abierto, setAbierto] = useState(null);
  const [f, setF] = useState({ cuenta: "", desde: "", hasta: "", saldo_final: "" });
  const [archivo, setArchivo] = useState(null);
  const cargar = () => api("/api/contabilidad/conciliacion/").then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <p className="vacio">Cargando…</p>;
  if (abierto) return <ExtractoDetalle inicial={abierto} puede={puede} setMensaje={setMensaje} cerrar={() => (setAbierto(null), cargar())} />;
  const subir = (e) => {
    e.preventDefault();
    const fd = new FormData();
    Object.entries(f).forEach(([k, v]) => fd.append(k, v));
    fd.append("archivo", archivo);
    api("/api/contabilidad/conciliacion/", { method: "POST", body: fd })
      .then((x) => (setMensaje({ ok: `Extracto cargado: ${x.lineas} movimientos, ${x.cruzadas} cruzados solos${x.fuera_del_periodo ? `, ${x.fuera_del_periodo} fuera del periodo` : ""}.` }), setAbierto(x)))
      .catch((x) => setMensaje({ error: x.message }));
  };
  const c = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="tarjeta">
      <h4>Conciliación bancaria</h4>
      <p className="sub">Suba el extracto del banco en Excel o CSV (Bancolombia, Davivienda, Bogotá, BBVA, Nequi…). Se cruza solo contra la contabilidad;
        lo que el banco cobró o abonó y falta en libros (4x1000, comisiones, intereses, retenciones) se registra con un clic.</p>
      {puede && (d.bancos.length === 0 ? <p className="ayuda">No hay cuentas de bancos (1110/1120) de movimiento. Créelas en Plan de cuentas.</p> : (
        <form className="rejilla" onSubmit={subir}>
          <label>Cuenta de bancos <select value={f.cuenta} onChange={c("cuenta")} required>
            <option value="">Elija…</option>{d.bancos.map((b) => <option key={b.id} value={b.id}>{b.codigo} {b.nombre}</option>)}</select></label>
          <label>Desde <input type="date" value={f.desde} onChange={c("desde")} required /></label>
          <label>Hasta <input type="date" value={f.hasta} onChange={c("hasta")} required /></label>
          <label>Saldo final del extracto (si el archivo no lo trae) <input type="number" step="0.01" value={f.saldo_final} onChange={c("saldo_final")} /></label>
          <label>Extracto <input type="file" accept=".xlsx,.csv,.txt" onChange={(e) => setArchivo(e.target.files[0])} required /></label>
          <div className="acciones"><button>Cargar y conciliar</button></div>
        </form>
      ))}
      {d.extractos.length > 0 && (
        <table className="tabla"><thead><tr><th>Cuenta</th><th>Periodo</th><th className="num">Saldo banco</th><th>Pendientes</th><th>Estado</th><th /></tr></thead>
          <tbody>{d.extractos.map((x) => (
            <tr key={x.id}><td>{x.cuenta}</td><td>{x.desde} a {x.hasta}</td><td className="num">{pesos(x.saldo_banco)}</td>
              <td>{x.pendientes} de {x.lineas}</td><td>{x.estado_nombre}</td>
              <td><button className="enlace" onClick={() => api(`/api/contabilidad/conciliacion/${x.id}/`).then(setAbierto)}>Abrir</button></td></tr>
          ))}</tbody></table>
      )}
    </div>
  );
}

function ExtractoDetalle({ inicial, puede, setMensaje, cerrar }) {
  const [x, setX] = useState(inicial);
  const [cuentas, setCuentas] = useState({});
  const ruta = `/api/contabilidad/conciliacion/${x.id}/`;
  const accion = (a, datos = {}) => json(`${ruta}${a}/`, "POST", datos).then((r) => (setX(r), r)).catch((e) => (setMensaje({ error: e.message }), null));
  const abierto = x.estado === "ABI" && puede;
  const elegida = (p) => cuentas[p.id] || p.cuenta;
  const notas = () => {
    const partidas = x.pendientes_banco.filter((p) => elegida(p)).map((p) => ({ linea: p.id, cuenta: elegida(p).id }));
    accion("notas", { partidas }).then((r) => r && setMensaje({ ok: `Registradas ${partidas.length} notas bancarias en ${r.comprobante}.` }));
  };
  const cuadra = Number(x.diferencia) === 0;
  return (
    <div className="tarjeta">
      <button className="enlace" onClick={cerrar}>← Extractos</button>
      <h4>{x.cuenta} · {x.desde} a {x.hasta} · {x.estado_nombre}</h4>
      <table className="tabla resumen-conciliacion"><tbody>
        <tr><td>Saldo en libros al {x.hasta}</td><td className="num">{pesos(x.saldo_libros)}</td></tr>
        <tr><td>+ Movimientos del banco que faltan en libros</td><td className="num">{pesos(x.suma_pendientes_banco)}</td></tr>
        <tr><td>− Movimientos de libros que el banco aún no registra</td><td className="num">{pesos(x.suma_pendientes_libros)}</td></tr>
        <tr><td><b>= Saldo calculado</b></td><td className="num"><b>{pesos(x.saldo_calculado)}</b></td></tr>
        <tr><td><b>Saldo según el banco</b></td><td className="num"><b>{pesos(x.saldo_banco)}</b></td></tr>
        <tr><td><b>Diferencia sin explicar</b></td><td className={`num ${cuadra ? "" : "error"}`}><b>{pesos(x.diferencia)}</b></td></tr>
      </tbody></table>
      {abierto && <div className="acciones">
        <button className="secundario" onClick={() => accion("automatico")}>Volver a cruzar automático</button>
        <button disabled={!cuadra || x.pendientes_banco.length > 0} title={x.pendientes_banco.length ? "Registre o cruce primero los movimientos del banco" : ""}
          onClick={() => accion("cerrar").then((r) => r && setMensaje({ ok: "Conciliación cerrada." }))}>Cerrar conciliación</button>
      </div>}

      <h5>Del banco, sin registrar en libros ({x.pendientes_banco.length})</h5>
      {x.pendientes_banco.length === 0 ? <p className="sub">Nada pendiente.</p> : (
        <>
          <table className="tabla"><thead><tr><th>Fecha</th><th>Descripción</th><th className="num">Valor</th><th>Qué es</th><th>Contrapartida</th>{abierto && <th>Cruzar con libros</th>}</tr></thead>
            <tbody>{x.pendientes_banco.map((p) => (
              <tr key={p.id}><td>{p.fecha}</td><td>{p.descripcion}{p.referencia && <small> · {p.referencia}</small>}</td><td className="num">{pesos(p.valor)}</td>
                <td>{p.clase || "—"}</td>
                <td>{abierto ? <BuscaCuenta valor={elegida(p) && { texto: `${elegida(p).codigo} ${elegida(p).nombre}` }} alElegir={(c) => setCuentas({ ...cuentas, [p.id]: c })} /> : "—"}</td>
                {abierto && <td><select value="" onChange={(e) => e.target.value && accion("cruzar", { linea: p.id, movimiento: e.target.value })}>
                  <option value="">—</option>
                  {x.pendientes_libros.filter((m) => Number(m.valor) === Number(p.valor)).map((m) => <option key={m.id} value={m.id}>{m.fecha} {m.comprobante} {m.descripcion}</option>)}
                </select></td>}</tr>
            ))}</tbody></table>
          {abierto && <div className="acciones"><button onClick={notas}>Registrar en libros las que tienen contrapartida</button></div>}
          <p className="ayuda">Se registran en un comprobante «NBA» (notas bancarias) contra la cuenta del banco y quedan conciliadas.</p>
        </>
      )}

      <h5>De libros, que el banco aún no registra ({x.pendientes_libros.length})</h5>
      {x.pendientes_libros.length === 0 ? <p className="sub">Nada pendiente.</p> : (
        <table className="tabla"><thead><tr><th>Fecha</th><th>Comprobante</th><th>Descripción</th><th className="num">Valor</th></tr></thead>
          <tbody>{x.pendientes_libros.map((m) => <tr key={m.id}><td>{m.fecha}</td><td>{m.comprobante}</td><td>{m.descripcion}</td><td className="num">{pesos(m.valor)}</td></tr>)}</tbody></table>
      )}
      <p className="ayuda">Cheques girados no cobrados y consignaciones en tránsito: pasan solos al siguiente extracto y se cruzan cuando el banco los registre.</p>

      <details><summary>Conciliados ({x.conciliadas.length})</summary>
        <table className="tabla"><tbody>{x.conciliadas.map((l) => (
          <tr key={l.id}><td>{l.fecha}</td><td>{l.descripcion}</td><td className="num">{pesos(l.valor)}</td><td>{l.comprobante}{l.automatica ? " · automático" : ""}</td>
            <td>{abierto && <button className="enlace" onClick={() => accion("cruzar", { linea: l.id, movimiento: null })}>Deshacer</button>}</td></tr>
        ))}</tbody></table>
      </details>
    </div>
  );
}

// ============================================================================ importación de ingresos
const CAMPOS_VX = [["cuenta_ingresos", "Ingresos (base sin impuesto)"], ["cuenta_impuesto", "Impoconsumo / IVA"],
  ["cuenta_propinas", "Propinas (cuenta 28)"], ["cuenta_domicilios", "Recargo de domicilio (opcional)"],
  ["cuenta_descuentos", "Descuentos (opcional: vacía = ingresos netos)"], ["cuenta_por_identificar", "Total del día si el reporte no trae formas de pago"]];

function VentasOtrosPOS({ puede, setMensaje }) {
  const [archivo, setArchivo] = useState(null);
  const [r, setR] = useState(null);
  const [conf, setConf] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  const subir = async (registrar) => {
    const f = new FormData();
    f.append("archivo", archivo);
    if (registrar) f.append("registrar", "1");
    setOcupado(true);
    try {
      const x = await api("/api/contabilidad/ventas-externas/importar/", { method: "POST", body: f });
      setR(x);
      if (x.sistema) setConf(await api(`/api/contabilidad/ventas-externas/${x.sistema}/`));
      setMensaje(x.errores.length ? { error: x.errores.join(" · ") }
        : registrar ? { ok: `Registrados ${x.registrados} días (comprobantes POS). Ya estaban: ${x.ya_registrados}.` } : null);
    } catch (e) { setMensaje({ error: e.message }); } finally { setOcupado(false); }
  };
  const guardar = (cambio) => json(`/api/contabilidad/ventas-externas/${conf.sistema}/`, "PATCH", cambio)
    .then((c) => (setConf(c), archivo && subir(false))).catch((e) => setMensaje({ error: e.message }));
  const nuevos = r?.dias.filter((d) => d.estado === "nuevo").length || 0;
  return (
    <div className="tarjeta">
      <h4>Importación de ingresos</h4>
      <p className="sub">Suba en Excel el reporte de ventas diarias del mes que exporta el sistema de punto de venta del cliente. El formato se
        reconoce solo; se registra un comprobante POS por día y volver a subirlo no duplica nada.</p>
      <div className="acciones">
        <input type="file" accept=".xlsx,.xls" onChange={(e) => (setArchivo(e.target.files[0]), setR(null))} />
        <button className="secundario" disabled={!archivo || ocupado} onClick={() => subir(false)}>Vista previa</button>
        {puede && <button disabled={!r || ocupado || r.errores.length > 0 || nuevos === 0} onClick={() => subir(true)}>Registrar {nuevos} días</button>}
      </div>
      {r && r.sistema && (
        <>
          <p><b>{r.sistema_nombre}</b> · {r.razon_social} {r.nit && `(NIT ${r.nit})`} · punto <b>{r.punto}</b></p>
          {r.creadas?.length > 0 && <p className="aviso-ok">Creado para este proceso: {r.creadas.join(" · ")}.</p>}
          {r.avisos.map((a, i) => <p key={i} className="ayuda">⚠ {a}</p>)}
          {conf && (
            <details open={r.errores.some((e) => e.includes("Faltan cuentas"))}>
              <summary>Cuentas de {conf.sistema_nombre}</summary>
              <div className="rejilla">
                {CAMPOS_VX.map(([k, n]) => (
                  <label key={k}>{n}
                    {puede ? <BuscaCuenta valor={conf[k] && { texto: `${conf[k].codigo} ${conf[k].nombre}` }} alElegir={(c) => guardar({ [k]: c.id })} />
                      : <span>{conf[k] ? `${conf[k].codigo} ${conf[k].nombre}` : "—"}</span>}
                  </label>
                ))}
                {conf.impuesto_incluido && (
                  <label>Impuesto incluido en el precio (%)
                    {puede ? <input inputMode="decimal" placeholder="Vacío: Kaizen lo deduce (8 en restaurantes)" defaultValue={conf.tarifa_incluida ?? ""}
                      onBlur={(e) => e.target.value !== String(conf.tarifa_incluida ?? "") && guardar({ tarifa_incluida: e.target.value })} />
                      : <span>{conf.tarifa_incluida ?? "Deducido"}</span>}
                  </label>
                )}
              </div>
              {r.formas.length > 0 && (
                <table className="tabla"><thead><tr><th>Forma de pago del reporte</th><th className="num">Total del mes</th><th>Cuenta</th></tr></thead>
                  <tbody>{r.formas.map((f) => (
                    <tr key={f.nombre}><td>{f.nombre}</td><td className="num">{pesos(f.total)}</td>
                      <td>{puede ? <BuscaCuenta valor={f.cuenta && { texto: f.cuenta }} alElegir={(c) => guardar({ formas: { ...conf.formas, [f.nombre]: c.id } })} />
                        : f.cuenta || "—"}</td></tr>
                  ))}</tbody></table>
              )}
              <p className="ayuda">Las cuentas que el proceso necesita se crean solas: tarjetas, Rappi y DiDi en sus auxiliares de la 1305, Nequi y Daviplata
                como auxiliares de bancos, bonos de regalo en la 2805 y los descuentos en 417505. QR y transferencias van al banco donde llega el dinero:
                si la empresa tiene una sola cuenta de bancos se usa esa; si tiene varias, elíjala aquí.</p>
            </details>
          )}
          <table className="tabla">
            <thead><tr><th>Día</th><th className="num">Ingresos</th><th className="num">Impuesto</th><th className="num">%</th><th className="num">Propina</th>
              <th className="num">Total</th><th>Estado</th></tr></thead>
            <tbody>
              {r.dias.map((d) => (
                <tr key={d.fecha} title={d.avisos.join(" · ")}>
                  <td>{d.fecha}{d.avisos.length > 0 && " ⚠"}</td><td className="num">{pesos(d.neta)}</td><td className="num">{pesos(d.impuesto)}</td>
                  <td className="num">{d.tarifa}</td><td className="num">{pesos(d.propina)}</td><td className="num">{pesos(d.facturado)}</td>
                  <td>{d.estado}{d.comprobante && ` · ${d.comprobante}`}</td>
                </tr>
              ))}
              <tr><td><b>Total</b></td><td className="num"><b>{pesos(r.totales.neta)}</b></td><td className="num"><b>{pesos(r.totales.impuesto)}</b></td><td />
                <td className="num"><b>{pesos(r.totales.propina)}</b></td><td className="num"><b>{pesos(r.totales.facturado)}</b></td><td /></tr>
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}

// ============================================================================ estados financieros y libros
const ORDEN_RESULTADOS = [["ingresos_operacionales"], ["costo_ventas", "UTILIDAD BRUTA", "bruta"], ["gastos_administracion"],
  ["gastos_ventas", "UTILIDAD OPERACIONAL", "operacional"], ["ingresos_no_operacionales"], ["gastos_no_operacionales"],
  ["otros_gastos", "UTILIDAD ANTES DE IMPUESTOS", "antes_impuestos"], ["impuesto_renta", "UTILIDAD (PÉRDIDA) NETA", "neta"]];

function SeccionEF({ sec, ant, comparar }) {
  const previo = Object.fromEntries((ant?.lineas || []).flatMap((x) => [[`g${x.codigo}${x.nombre}`, x.valor], ...x.cuentas.map((c) => [c.codigo, c.valor])]));
  return (
    <>
      <tr className="ef-seccion"><td colSpan={comparar ? 4 : 3}>{sec.titulo}</td></tr>
      {sec.lineas.map((x) => [
        <tr key={`g${x.codigo}${x.nombre}`} className="ef-grupo"><td>{x.codigo}</td><td>{x.nombre}{x.calculado && <small className="sub"> (calculado)</small>}</td>
          <td className="num">{pesos(x.valor)}</td>{comparar && <td className="num">{pesos(previo[`g${x.codigo}${x.nombre}`] || 0)}</td>}</tr>,
        ...x.cuentas.map((c) => <tr key={c.codigo} className="ef-cuenta"><td>{c.codigo}</td><td>{c.nombre}</td><td className="num">{pesos(c.valor)}</td>
          {comparar && <td className="num">{pesos(previo[c.codigo] || 0)}</td>}</tr>),
      ])}
      <tr className="ef-total"><td /><td>Total {sec.titulo.toLowerCase()}</td><td className="num">{pesos(sec.total)}</td>{comparar && <td className="num">{pesos(ant?.total || 0)}</td>}</tr>
    </>
  );
}

function SeccionMensual({ sec, n }) {
  const [abiertos, setAbiertos] = useState({});
  return (
    <>
      <tr className="ef-seccion"><td colSpan={n + 2}>{sec.titulo}</td></tr>
      {sec.lineas.map((x) => {
        const k = `${x.codigo}${x.nombre}`;
        return [
          <tr key={`g${k}`} className="ef-grupo" onClick={() => x.cuentas.length && setAbiertos({ ...abiertos, [k]: !abiertos[k] })}
            style={{ cursor: x.cuentas.length ? "pointer" : "default" }}>
            <td>{x.cuentas.length > 0 && (abiertos[k] ? "▾ " : "▸ ")}{x.codigo}</td>
            <td>{x.nombre}{x.calculado && <small className="sub"> (calculado)</small>}</td>
            {x.valores.map((v, i) => <td key={i} className="num">{pesos(v)}</td>)}</tr>,
          ...(abiertos[k] ? x.cuentas.map((c) => (
            <tr key={c.codigo} className="ef-cuenta"><td>{c.codigo}</td><td>{c.nombre}</td>
              {c.valores.map((v, i) => <td key={i} className="num">{pesos(v)}</td>)}</tr>)) : []),
        ];
      })}
      <tr className="ef-total"><td /><td>Total {sec.titulo.toLowerCase()}</td>{sec.totales.map((v, i) => <td key={i} className="num">{pesos(v)}</td>)}</tr>
    </>
  );
}

function EstadosMensuales({ d, hoja }) {
  const meses = d.meses.map((m) => m.etiqueta);
  const fila = (texto, vs) => <tr className="ef-gran-total"><td /><td>{texto}</td>{vs.map((v, i) => <td key={i} className="num">{pesos(v)}</td>)}</tr>;
  if (hoja === "situacion") {
    const s = d.situacion, t = s.totales;
    return (
      <div className="hoja-ef ancha">
        <h3>{d.empresa.razon_social}<br /><small>NIT {d.empresa.nit}</small></h3>
        <h4>Estado de situación financiera mes a mes (al cierre de cada mes)</h4>
        {t.diferencia.some((x) => Number(x)) && <p className="error">Algún mes no cuadra: revise el balance de prueba de ese corte.</p>}
        <div className="desplazable"><table className="tabla-ef">
          <thead><tr><th /><th />{meses.map((m) => <th key={m} className="num">{m}</th>)}</tr></thead>
          <tbody>
            <SeccionMensual sec={s.secciones.activo_corriente} n={meses.length} />
            <SeccionMensual sec={s.secciones.activo_no_corriente} n={meses.length} />
            {fila("TOTAL ACTIVO", t.activo)}
            <SeccionMensual sec={s.secciones.pasivo_corriente} n={meses.length} />
            <SeccionMensual sec={s.secciones.pasivo_no_corriente} n={meses.length} />
            {fila("TOTAL PASIVO", t.pasivo)}
            <SeccionMensual sec={s.secciones.patrimonio} n={meses.length} />
            {fila("TOTAL PASIVO Y PATRIMONIO", t.pasivo_y_patrimonio)}
          </tbody>
        </table></div>
      </div>
    );
  }
  const r = d.resultados, cols = [...meses, "Total"];
  return (
    <div className="hoja-ef ancha">
      <h3>{d.empresa.razon_social}<br /><small>NIT {d.empresa.nit}</small></h3>
      <h4>Estado de resultados mes a mes</h4>
      <div className="desplazable"><table className="tabla-ef">
        <thead><tr><th /><th />{cols.map((m) => <th key={m} className="num">{m}</th>)}</tr></thead>
        <tbody>
          {ORDEN_RESULTADOS.map(([clave, titulo, u]) => [
            r.secciones[clave].lineas.length > 0 && <SeccionMensual key={clave} sec={r.secciones[clave]} n={cols.length} />,
            titulo && <tr key={`u-${u}`} className="ef-gran-total"><td /><td>{titulo}</td>
              {r.utilidades[u].map((v, i) => <td key={i} className="num">{pesos(v)}</td>)}</tr>,
          ])}
        </tbody>
      </table></div>
    </div>
  );
}

function EstadosFinancieros({ setMensaje }) {
  const [f, setF] = useState({ desde: inicioAnio(), corte: hoyISO(), nivel: "4", comparar: "1", vista: "corte" });
  const [d, setD] = useState(null);
  const [hoja, setHoja] = useState("situacion");
  const cargar = () => api(`/api/contabilidad/estados-financieros/?${new URLSearchParams(f)}`).then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const comparar = !!d?.situacion_anterior;
  const mensual = !!d?.mensual;
  const fechaCorta = (v) => fecha(v);
  return (
    <div className="tarjeta estados-financieros">
      <form className="filtros no-imprimir" onSubmit={(e) => (e.preventDefault(), cargar())}>
        <label>Desde <input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} /></label>
        <label>Corte <input type="date" value={f.corte} onChange={(e) => setF({ ...f, corte: e.target.value })} /></label>
        <select value={f.vista} onChange={(e) => setF({ ...f, vista: e.target.value })} title="Cómo comparar">
          <option value="corte">Al corte</option><option value="mensual">Mes a mes</option>
        </select>
        <select value={f.nivel} onChange={(e) => setF({ ...f, nivel: e.target.value })} title="Nivel de detalle">
          <option value="2">Grupo</option><option value="4">Cuenta</option><option value="6">Subcuenta</option><option value="8">Auxiliar</option>
        </select>
        {f.vista === "corte" && <label className="campo-si"><input type="checkbox" checked={f.comparar === "1"} onChange={(e) => setF({ ...f, comparar: e.target.checked ? "1" : "0" })} />Comparar con el año anterior</label>}
        <button>Consultar</button>
        <button type="button" className="secundario" onClick={() => descargar(`/api/contabilidad/estados-financieros/?${new URLSearchParams({ ...f, formato: "xlsx" })}`,
          `estados-financieros${f.vista === "mensual" ? "-mes-a-mes" : ""}-${f.corte}.xlsx`).catch((e) => setMensaje({ error: e.message }))}>Excel</button>
        <button type="button" className="secundario" onClick={() => window.print()}>Imprimir / PDF</button>
      </form>
      <div className="vistas no-imprimir">
        <button className={hoja === "situacion" ? "activa" : ""} onClick={() => setHoja("situacion")}>Situación financiera</button>
        <button className={hoja === "resultados" ? "activa" : ""} onClick={() => setHoja("resultados")}>Resultados</button>
      </div>
      {d && mensual && <EstadosMensuales d={d} hoja={hoja} />}
      {d && !mensual && hoja === "situacion" && (() => {
        const s = d.situacion, a = d.situacion_anterior;
        return (
          <div className="hoja-ef">
            <h3>{d.empresa.razon_social}<br /><small>NIT {d.empresa.nit}</small></h3>
            <h4>Estado de situación financiera al {fechaCorta(s.corte)}</h4>
            {!s.cuadra && <p className="error">No cuadra por {pesos(s.totales.diferencia)}: revise el balance de prueba.</p>}
            <table className="tabla-ef">
              <thead><tr><th /><th /><th className="num">{fechaCorta(s.corte)}</th>{comparar && <th className="num">{fechaCorta(a.corte)}</th>}</tr></thead>
              <tbody>
                <SeccionEF sec={s.secciones.activo_corriente} ant={a?.secciones.activo_corriente} comparar={comparar} />
                <SeccionEF sec={s.secciones.activo_no_corriente} ant={a?.secciones.activo_no_corriente} comparar={comparar} />
                <tr className="ef-gran-total"><td /><td>TOTAL ACTIVO</td><td className="num">{pesos(s.totales.activo)}</td>{comparar && <td className="num">{pesos(a.totales.activo)}</td>}</tr>
                <SeccionEF sec={s.secciones.pasivo_corriente} ant={a?.secciones.pasivo_corriente} comparar={comparar} />
                <SeccionEF sec={s.secciones.pasivo_no_corriente} ant={a?.secciones.pasivo_no_corriente} comparar={comparar} />
                <tr className="ef-gran-total"><td /><td>TOTAL PASIVO</td><td className="num">{pesos(s.totales.pasivo)}</td>{comparar && <td className="num">{pesos(a.totales.pasivo)}</td>}</tr>
                <SeccionEF sec={s.secciones.patrimonio} ant={a?.secciones.patrimonio} comparar={comparar} />
                <tr className="ef-gran-total"><td /><td>TOTAL PASIVO Y PATRIMONIO</td><td className="num">{pesos(s.totales.pasivo_y_patrimonio)}</td>{comparar && <td className="num">{pesos(a.totales.pasivo_y_patrimonio)}</td>}</tr>
              </tbody>
            </table>
            <Firmas />
          </div>
        );
      })()}
      {d && !mensual && hoja === "resultados" && (() => {
        const r = d.resultados, a = d.resultados_anterior;
        return (
          <div className="hoja-ef">
            <h3>{d.empresa.razon_social}<br /><small>NIT {d.empresa.nit}</small></h3>
            <h4>Estado de resultados del {fechaCorta(r.desde)} al {fechaCorta(r.hasta)}</h4>
            <table className="tabla-ef">
              <thead><tr><th /><th /><th className="num">{fechaCorta(r.desde)} – {fechaCorta(r.hasta)}</th>{comparar && <th className="num">{fechaCorta(a.desde)} – {fechaCorta(a.hasta)}</th>}</tr></thead>
              <tbody>
                {ORDEN_RESULTADOS.map(([clave, titulo, u]) => [
                  (r.secciones[clave].lineas.length > 0 || (comparar && a.secciones[clave].lineas.length > 0)) &&
                    <SeccionEF key={clave} sec={r.secciones[clave]} ant={a?.secciones[clave]} comparar={comparar} />,
                  titulo && <tr key={`u-${u}`} className="ef-gran-total"><td /><td>{titulo}</td><td className="num">{pesos(r.utilidades[u])}</td>{comparar && <td className="num">{pesos(a.utilidades[u])}</td>}</tr>,
                ])}
              </tbody>
            </table>
            <Firmas />
          </div>
        );
      })()}
      <p className="ayuda no-imprimir">Si el año no se ha cerrado, el resultado del ejercicio y el de años anteriores sin cierre se calculan dentro del patrimonio para que la
        ecuación cuadre. Corriente y no corriente se clasifican por grupo del PUC; reclasifique lo que su política contable indique.</p>
    </div>
  );
}

function Firmas() {
  return (
    <div className="firmas-ef">
      {["Representante legal", "Contador público · T.P.", "Revisor fiscal · T.P."].map((t) => <div key={t}><span /><small>{t}</small></div>)}
    </div>
  );
}

function Libros({ setMensaje }) {
  const [tipo, setTipo] = useState("auxiliar");
  const [f, setF] = useState({ cuenta: "", cuenta_desde: "", cuenta_hasta: "", desde: inicioAnio(), hasta: hoyISO(), agrupar: "mes_tercero", anio: String(new Date().getFullYear()), nivel: "4" });
  const [d, setD] = useState(null);
  const params = (extra = {}) => new URLSearchParams({ ...f, ...extra });
  const cargar = () => api(`/api/contabilidad/libros/${tipo}/?${params()}`).then(setD).catch((e) => setMensaje({ error: e.message }));
  const excel = () => descargar(`/api/contabilidad/libros/${tipo}/?${params({ formato: "xlsx" })}`, `libro-${tipo}.xlsx`).catch((e) => setMensaje({ error: e.message }));
  const c = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="tarjeta libros">
      <div className="vistas">
        {[["auxiliar", "Auxiliar por mes y tercero"], ["mayor", "Mayor y balances"], ["diario", "Diario"]].map(([id, n]) =>
          <button key={id} className={tipo === id ? "activa" : ""} onClick={() => (setTipo(id), setD(null))}>{n}</button>)}
      </div>
      <form className="filtros" onSubmit={(e) => (e.preventDefault(), cargar())}>
        <input className="cuenta-rango" inputMode="numeric" placeholder="Cuenta desde" title="Cuenta desde (ej. 1)" value={f.cuenta_desde} onChange={c("cuenta_desde")} />
        <input className="cuenta-rango" inputMode="numeric" placeholder="Cuenta hasta" title="Cuenta hasta (ej. 96)" value={f.cuenta_hasta} onChange={c("cuenta_hasta")} />
        {tipo === "auxiliar" && <>
          <input placeholder="Cuenta o grupo (13, 1305, 220505…)" value={f.cuenta} onChange={c("cuenta")} />
          <select value={f.agrupar} onChange={c("agrupar")}>
            <option value="mes_tercero">Por mes y tercero</option><option value="tercero">Por tercero</option><option value="mes">Por mes</option>
          </select>
        </>}
        {tipo === "mayor" ? <>
          <input type="number" min="2000" max="2100" value={f.anio} onChange={c("anio")} />
          <select value={f.nivel} onChange={c("nivel")}><option value="2">Grupo</option><option value="4">Cuenta</option><option value="6">Subcuenta</option></select>
        </> : <>
          <input type="date" value={f.desde} onChange={c("desde")} />
          <input type="date" value={f.hasta} onChange={c("hasta")} />
        </>}
        <button>Consultar</button>
        <button type="button" className="secundario" onClick={excel}>Excel</button>
      </form>
      {d && tipo === "auxiliar" && (d.filas.length === 0 ? <p className="sub">Sin movimientos.</p> : (
        <table className="tabla-contable">
          <thead><tr><th>Cuenta</th>{d.agrupar !== "tercero" && <th>Mes</th>}{d.agrupar !== "mes" && <th>Tercero</th>}
            <th className="num">Saldo inicial</th><th className="num">Débitos</th><th className="num">Créditos</th><th className="num">Saldo final</th></tr></thead>
          <tbody>{d.filas.map((x, i) => (
            <tr key={i}><td>{x.cuenta} <small className="sub">{x.nombre_cuenta}</small></td>{d.agrupar !== "tercero" && <td>{x.mes_nombre}</td>}
              {d.agrupar !== "mes" && <td>{x.nit && <small className="sub">{x.nit} · </small>}{x.tercero}</td>}
              <td className="num">{pesos(x.saldo_inicial)}</td><td className="num">{pesos(x.debitos)}</td><td className="num">{pesos(x.creditos)}</td><td className="num"><b>{pesos(x.saldo_final)}</b></td></tr>
          ))}</tbody>
          <tfoot><tr><td colSpan={d.agrupar === "mes_tercero" ? 4 : 3}>Sumas</td><td className="num">{pesos(d.totales.debitos)}</td><td className="num">{pesos(d.totales.creditos)}</td><td /></tr></tfoot>
        </table>
      ))}
      {d && tipo === "mayor" && (
        <table className="tabla-contable">
          <thead><tr><th>Cuenta</th><th>Mes</th><th className="num">Saldo inicial</th><th className="num">Débitos</th><th className="num">Créditos</th><th className="num">Saldo final</th></tr></thead>
          <tbody>{d.cuentas.map((x) => x.meses.map((m, i) => (
            <tr key={`${x.cuenta}-${m.mes}`} className={i === 0 ? "nivel-2" : ""}><td>{i === 0 ? `${x.cuenta} ${x.nombre}` : ""}</td><td>{m.mes_nombre}</td>
              <td className="num">{pesos(m.saldo_inicial)}</td><td className="num">{pesos(m.debitos)}</td><td className="num">{pesos(m.creditos)}</td><td className="num">{pesos(m.saldo_final)}</td></tr>
          )))}</tbody>
        </table>
      )}
      {d && tipo === "diario" && d.bloques.map((b) => (
        <table key={`${b.mes}-${b.clase}`} className="tabla-contable bloque-diario">
          <thead><tr><th colSpan={4}>{b.mes_nombre} · {b.clase_nombre}</th></tr></thead>
          <tbody>{b.lineas.map((x) => <tr key={x.cuenta}><td>{x.cuenta}</td><td>{x.nombre}</td><td className="num">{pesos(x.debitos)}</td><td className="num">{pesos(x.creditos)}</td></tr>)}</tbody>
          <tfoot><tr><td colSpan={2}>Total</td><td className="num">{pesos(b.debitos)}</td><td className="num">{pesos(b.creditos)}</td></tr></tfoot>
        </table>
      ))}
    </div>
  );
}
