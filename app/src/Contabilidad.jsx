import { useEffect, useState } from "react";
import { api } from "./api";
import "./estilos/contabilidad.css";

const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
const fecha = (v) => (v ? new Date(`${v}T00:00:00`).toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }) : "");
const hoyISO = () => new Date().toISOString().slice(0, 10);
const inicioAnio = () => `${new Date().getFullYear()}-01-01`;
const inicioMes = () => hoyISO().slice(0, 8) + "01";
const MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
const json = (ruta, metodo, datos) => api(ruta, { method: metodo, body: JSON.stringify(datos) });

/** Libro contable de la empresa: comprobantes, balance de prueba, auxiliares, cierre de meses y arranque. */
export default function Contabilidad({ empresa }) {
  const [r, setR] = useState(null);
  const [vista, setVista] = useState("libro");
  const [mensaje, setMensaje] = useState(null);
  const [recarga, setRecarga] = useState(0);
  useEffect(() => { api("/api/contabilidad/").then(setR).catch((e) => setMensaje({ error: e.message })); }, [recarga]);
  if (!r) return <p className="vacio">{mensaje?.error || "Cargando la contabilidad…"}</p>;
  const recargar = () => setRecarga((n) => n + 1);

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
      <div className="vistas">
        {[["libro", "Comprobantes"], ["nuevo", "+ Comprobante"], ["balance", "Balance de prueba"], ["auxiliar", "Auxiliar"],
          ["cxc", "Cartera"], ["cxp", "Proveedores"], ["plan", "Plan de cuentas"],
          ...(r.puede_aprobar ? [["cierre", "Cierre de meses"], ["arranque", "Arranque"]] : [])]
          .map(([id, n]) => <button key={id} className={vista === id ? "activa" : ""} onClick={() => (setVista(id), setMensaje(null))}>{n}</button>)}
      </div>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}
      {vista === "libro" && <Libro resumen={r} setMensaje={setMensaje} />}
      {vista === "nuevo" && <Nuevo setMensaje={setMensaje} alGuardar={() => (setVista("libro"), recargar())} />}
      {vista === "balance" && <Balance setMensaje={setMensaje} irAuxiliar={(c) => (setVista("auxiliar"), setAux(c))} />}
      {vista === "auxiliar" && <Auxiliar setMensaje={setMensaje} />}
      {(vista === "cxc" || vista === "cxp") && <Cartera key={vista} tipo={vista.toUpperCase()} setMensaje={setMensaje} />}
      {vista === "plan" && <PlanCuentas puede={r.puede_aprobar} setMensaje={setMensaje} />}
      {vista === "cierre" && <Cierre resumen={r} setMensaje={setMensaje} recargar={recargar} />}
      {vista === "arranque" && <Arranque resumen={r} setMensaje={setMensaje} recargar={recargar} />}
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
              <tr key={i}><td>{m.cuenta}</td><td>{m.tercero}</td><td>{m.centro_costo}</td><td>{m.descripcion}{m.documento && <small className="sub"> · Doc. {m.documento}</small>}</td>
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

function BuscaTercero({ alElegir }) {
  const [q, setQ] = useState("");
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

function Nuevo({ setMensaje, alGuardar }) {
  const vacia = () => ({ k: Math.random(), cuenta: null, tercero: null, descripcion: "", debito: "", credito: "", documento: "", vence: "" });
  const [cab, setCab] = useState({ fecha: hoyISO(), descripcion: "" });
  const [lineas, setLineas] = useState([vacia(), vacia()]);
  const d = lineas.reduce((s, l) => s + Number(l.debito || 0), 0), c = lineas.reduce((s, l) => s + Number(l.credito || 0), 0);
  const cambia = (i, k, v) => setLineas(lineas.map((l, j) => (j === i ? { ...l, [k]: v } : l)));
  async function guardar(e) {
    e.preventDefault();
    try {
      const r = await json("/api/contabilidad/comprobantes/", "POST", {
        ...cab, lineas: lineas.filter((l) => l.cuenta && (Number(l.debito) || Number(l.credito))).map((l) => ({
          cuenta: l.cuenta.id, tercero: l.tercero?.id ?? null, descripcion: l.descripcion || cab.descripcion,
          debito: l.debito || "0", credito: l.credito || "0", documento: l.documento, vence: l.vence || null })) });
      setMensaje({ ok: `Se registró el comprobante ${r.clase}-${r.numero}.` });
      alGuardar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  return (
    <form className="tarjeta nuevo-comprobante" onSubmit={guardar}>
      <div className="cabecera">
        <label>Fecha<input type="date" required value={cab.fecha} onChange={(e) => setCab({ ...cab, fecha: e.target.value })} /></label>
        <label>Descripción<input required value={cab.descripcion} onChange={(e) => setCab({ ...cab, descripcion: e.target.value })} maxLength={300} /></label>
      </div>
      <table className="tabla-contable editable">
        <thead><tr><th>Cuenta</th><th>Tercero</th><th>Detalle</th><th>Documento cruce</th><th>Vence</th><th className="num">Débito</th><th className="num">Crédito</th><th /></tr></thead>
        <tbody>
          {lineas.map((l, i) => (
            <tr key={l.k}>
              <td><BuscaCuenta alElegir={(x) => cambia(i, "cuenta", x)} /></td>
              <td><BuscaTercero alElegir={(x) => cambia(i, "tercero", x)} /></td>
              <td><input value={l.descripcion} onChange={(e) => cambia(i, "descripcion", e.target.value)} /></td>
              <td><input value={l.documento} maxLength={40} placeholder="FE-123" onChange={(e) => cambia(i, "documento", e.target.value)} /></td>
              <td><input type="date" value={l.vence} onChange={(e) => cambia(i, "vence", e.target.value)} /></td>
              <td><input className="num" type="number" min="0" step="0.01" value={l.debito} onChange={(e) => (cambia(i, "debito", e.target.value))} disabled={!!Number(l.credito)} /></td>
              <td><input className="num" type="number" min="0" step="0.01" value={l.credito} onChange={(e) => cambia(i, "credito", e.target.value)} disabled={!!Number(l.debito)} /></td>
              <td>{lineas.length > 2 && <button type="button" className="enlace" onClick={() => setLineas(lineas.filter((_, j) => j !== i))}>Quitar</button>}</td>
            </tr>
          ))}
        </tbody>
        <tfoot><tr><td colSpan={5}><button type="button" className="enlace" onClick={() => setLineas([...lineas, vacia()])}>+ Línea</button></td>
          <td className="num">{pesos(d)}</td><td className="num">{pesos(c)}</td><td /></tr></tfoot>
      </table>
      <div className="pie">
        <span className={d === c && d > 0 ? "cuadra" : "descuadra"}>{d === c && d > 0 ? "Cuadra" : `Diferencia ${pesos(d - c)}`}</span>
        <button disabled={d !== c || d === 0}>Registrar comprobante</button>
      </div>
    </form>
  );
}

function Balance({ setMensaje, irAuxiliar }) {
  const [f, setF] = useState({ desde: inicioAnio(), hasta: hoyISO(), nivel: "4" });
  const [b, setB] = useState(null);
  const cargar = () => api(`/api/contabilidad/balance/?${new URLSearchParams(f)}`).then(setB).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []);
  return (
    <div className="tarjeta">
      <form className="filtros" onSubmit={(e) => (e.preventDefault(), cargar())}>
        <input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} />
        <input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} />
        <select value={f.nivel} onChange={(e) => setF({ ...f, nivel: e.target.value })}>
          <option value="1">Clase</option><option value="2">Grupo</option><option value="4">Cuenta</option><option value="6">Subcuenta</option><option value="0">Auxiliar</option>
        </select>
        <button>Consultar</button>
      </form>
      {b && (
        <>
          {!b.cuadra && <p className="error">Las sumas no son iguales: revise los comprobantes.</p>}
          <table className="tabla-contable">
            <thead><tr><th>Código</th><th>Cuenta</th><th className="num">Saldo anterior</th><th className="num">Débitos</th><th className="num">Créditos</th><th className="num">Saldo final</th></tr></thead>
            <tbody>
              {b.filas.map((x) => (
                <tr key={x.codigo} className={`nivel-${x.codigo.length}`} onClick={() => irAuxiliar(x.codigo)} title="Ver el auxiliar">
                  <td>{x.codigo}</td><td>{x.nombre}</td><td className="num">{pesos(x.saldo_anterior)}</td>
                  <td className="num">{pesos(x.debitos)}</td><td className="num">{pesos(x.creditos)}</td><td className="num"><b>{pesos(x.saldo_final)}</b></td>
                </tr>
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

function Auxiliar({ setMensaje }) {
  const [f, setF] = useState({ cuenta: auxInicial, desde: inicioAnio(), hasta: hoyISO(), tercero: "" });
  const [a, setA] = useState(null);
  const cargar = (filtros = f) => filtros.cuenta && api(`/api/contabilidad/auxiliar/?${new URLSearchParams(filtros)}`).then(setA).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { if (auxInicial) cargar(); auxInicial = ""; }, []);
  return (
    <div className="tarjeta">
      <form className="filtros" onSubmit={(e) => (e.preventDefault(), cargar())}>
        <input required placeholder="Cuenta (1105, 110505…)" value={f.cuenta} onChange={(e) => setF({ ...f, cuenta: e.target.value.replace(/\D/g, "") })} />
        <input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} />
        <input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} />
        <BuscaTercero alElegir={(t) => setF({ ...f, tercero: t?.id ?? "" })} />
        <button>Consultar</button>
      </form>
      {a && (
        <table className="tabla-contable">
          <thead><tr><th>Fecha</th><th>Comprobante</th><th>Cuenta</th><th>Tercero</th><th>Detalle</th><th className="num">Débito</th><th className="num">Crédito</th><th className="num">Saldo</th></tr></thead>
          <tbody>
            <tr className="saldo-inicial"><td colSpan={7}>Saldo inicial</td><td className="num">{pesos(a.saldo_inicial)}</td></tr>
            {a.movimientos.map((m, i) => (
              <tr key={i} className={m.anulado ? "anulado" : ""}>
                <td>{fecha(m.fecha)}</td><td>{m.comprobante}</td><td>{m.cuenta}</td><td>{m.nit} {m.tercero}</td><td>{m.descripcion}</td>
                <td className="num">{Number(m.debito) ? pesos(m.debito) : ""}</td><td className="num">{Number(m.credito) ? pesos(m.credito) : ""}</td><td className="num">{pesos(m.saldo)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot><tr><td colSpan={5}>Totales</td><td className="num">{pesos(a.debitos)}</td><td className="num">{pesos(a.creditos)}</td><td className="num">{pesos(a.saldo_final)}</td></tr></tfoot>
        </table>
      )}
    </div>
  );
}

function Cierre({ resumen, setMensaje, recargar }) {
  const [anio, setAnio] = useState(new Date().getFullYear());
  const estado = (m) => resumen.meses.find((x) => x.anio === anio && x.mes === m)?.cerrado;
  const cambiar = (mes, cerrar) => {
    if (cerrar && !confirm(`¿Cerrar ${MESES[mes - 1]} ${anio}? Ya no se podrán registrar movimientos en ese mes.`)) return;
    json("/api/contabilidad/periodos/", "POST", { anio, mes, cerrar })
      .then(() => (setMensaje({ ok: `${MESES[mes - 1]} ${anio} ${cerrar ? "cerrado" : "reabierto"}.` }), recargar()))
      .catch((e) => setMensaje({ error: e.message }));
  };
  return (
    <div className="tarjeta cierre">
      <div className="barra"><h4>Meses de {anio}</h4>
        <div><button className="secundario" onClick={() => setAnio(anio - 1)}>‹</button> <button className="secundario" onClick={() => setAnio(anio + 1)}>›</button></div></div>
      <p className="ayuda">Un mes cerrado no admite movimientos: las correcciones se hacen con un comprobante en un mes abierto. Solo el administrador reabre.</p>
      <div className="meses">
        {MESES.map((n, i) => (
          <div key={n} className={estado(i + 1) ? "mes cerrado" : "mes"}>
            <b>{n}</b><span>{estado(i + 1) ? "Cerrado" : "Abierto"}</span>
            <button className="enlace" onClick={() => cambiar(i + 1, !estado(i + 1))}>{estado(i + 1) ? "Reabrir" : "Cerrar"}</button>
          </div>
        ))}
      </div>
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

/** Cartera (lo que deben los clientes) o proveedores (lo que se les debe), por tercero y edad de vencimiento. */
function Cartera({ tipo, setMensaje }) {
  const [corte, setCorte] = useState(hoyISO());
  const [d, setD] = useState(null);
  const [abierto, setAbierto] = useState(null);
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
                  <table><thead><tr><th>Documento</th><th>Fecha</th><th>Vence</th><th className="num">Días vencido</th><th className="num">Saldo</th><th>Comprobantes</th></tr></thead>
                    <tbody>{t.documentos.map((x) => (
                      <tr key={x.documento}><td>{x.documento}</td><td>{fecha(x.fecha)}</td><td>{fecha(x.vence)}</td>
                        <td className="num">{x.dias_vencido || ""}</td><td className="num">{pesos(x.saldo)}</td><td><small>{x.comprobantes.join(", ")}</small></td></tr>
                    ))}</tbody></table>
                </td></tr>
              ),
            ])}
          </tbody>
        </table>
      )}
      <p className="ayuda">Para abonar o pagar una factura, registre el recibo o egreso con el mismo <b>documento cruce</b> y el tercero en la línea de la cuenta de {tipo === "CXC" ? "clientes (13)" : "proveedores (22/23)"}.</p>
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

function Arranque({ resumen, setMensaje, recargar }) {
  const [plan, setPlan] = useState(null);
  const [saldos, setSaldos] = useState(null);
  const [corte, setCorte] = useState(`${new Date().getFullYear() - 1}-12-31`);
  const subir = async (ruta, archivo, extra = {}) => {
    const fd = new FormData();
    fd.append("archivo", archivo);
    Object.entries(extra).forEach(([k, v]) => fd.append(k, v));
    return api(ruta, { method: "POST", body: fd });
  };
  return (
    <div className="arranque">
      <MigrarWO setMensaje={setMensaje} recargar={recargar} />
      <form className="tarjeta" onSubmit={(e) => (e.preventDefault(), subir("/api/contabilidad/importar/plan/", plan)
        .then((r) => (setMensaje({ ok: `Plan de cuentas: ${r.creadas} cuentas nuevas y ${r.actualizadas} actualizadas.` }), recargar()))
        .catch((x) => setMensaje({ error: x.message })))}>
        <h4>1. Plan de cuentas</h4>
        <p className="ayuda">Excel con las columnas <b>código</b> y <b>nombre</b> (y opcional «acepta movimiento» sí/no), exportado de SIIGO o World Office.
          Hoy la empresa tiene {resumen.cuentas} cuentas. Se puede volver a importar: actualiza sin duplicar.</p>
        <input type="file" accept=".xlsx" onChange={(e) => setPlan(e.target.files[0])} /> <button disabled={!plan}>Importar plan</button>
      </form>
      <form className="tarjeta" onSubmit={(e) => (e.preventDefault(), subir("/api/contabilidad/importar/saldos/", saldos, { fecha: corte })
        .then((r) => (setMensaje({ ok: `Saldos iniciales registrados en el comprobante ${r.clase}-${r.numero}.` }), recargar()))
        .catch((x) => setMensaje({ error: x.message })))}>
        <h4>2. Saldos iniciales</h4>
        <p className="ayuda">Excel con <b>cuenta</b>, <b>NIT del tercero</b> (si la cuenta lo maneja), <b>débito</b> y <b>crédito</b>: el balance de prueba por tercero
          a la fecha de corte. Debe cuadrar; si algo falla no se registra nada.</p>
        <label>Fecha de corte <input type="date" value={corte} onChange={(e) => setCorte(e.target.value)} /></label>
        <input type="file" accept=".xlsx" onChange={(e) => setSaldos(e.target.files[0])} /> <button disabled={!saldos}>Registrar saldos</button>
      </form>
    </div>
  );
}
