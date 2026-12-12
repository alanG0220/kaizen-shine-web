import { useEffect, useRef, useState } from "react";
import { api, descargar, descargarPost } from "./api";
import "./estilos/nomina.css";

const pesos = (v) => (v == null || v === "" ? "—" : Number(v).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 }));
const fecha = (v) => (v ? new Date(`${v}T00:00:00`).toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }) : "");
const enviarJSON = (ruta, metodo, datos) => api(ruta, { method: metodo, body: datos === undefined ? undefined : JSON.stringify(datos) });
const MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"];

/** Módulo de nómina: periodos con novedades y liquidación, empleados y configuración contable. */
export default function Nomina({ empresa, inicial }) {
  const [resumen, setResumen] = useState(null);
  const [vista, setVista] = useState(inicial || "periodos");
  const [mensaje, setMensaje] = useState(null);
  const [recarga, setRecarga] = useState(0);

  useEffect(() => {
    api("/api/nomina/").then(setResumen).catch((e) => setMensaje({ error: e.message }));
  }, [recarga]);
  if (!resumen) return <p className="vacio">{mensaje?.error || "Cargando la nómina…"}</p>;
  const p = resumen.parametros;
  const recargar = () => setRecarga((n) => n + 1);

  return (
    <section className="nomina">
      <div className="cabeza-nomina">
        <div className="vistas">
          {[["periodos", "Periodos"], ["empleados", "Empleados"], ["prestaciones", "Prestaciones y vacaciones"], ["contratos", "Contratos y liquidaciones"],
            ...(resumen.puede_aprobar ? [["configuracion", "Configuración"]] : [])]
            .map(([id, nombre]) => <button key={id} className={vista === id ? "activa" : ""} onClick={() => (setVista(id), setMensaje(null))}>{nombre}</button>)}
        </div>
        {p ? (
          <div className="parametros" title="Valores legales vigentes">
            <span>Mínimo {pesos(p.salario_minimo)}</span><span>Auxilio {pesos(p.auxilio_transporte)}</span>
            <span>UVT {pesos(p.uvt)}</span><span>Jornada {p.horas_semana} h</span><span>Dominical {Number(p.recargo_dominical)} %</span>
          </div>
        ) : <span className="error">Faltan los parámetros legales del año.</span>}
      </div>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}
      {vista === "periodos" && <Periodos resumen={resumen} recargar={recargar} setMensaje={setMensaje} />}
      {vista === "empleados" && <Empleados resumen={resumen} setMensaje={setMensaje} />}
      {vista === "prestaciones" && <Prestaciones setMensaje={setMensaje} />}
      {vista === "contratos" && <Contratos setMensaje={setMensaje} />}
      {vista === "configuracion" && <Configuracion resumen={resumen} setResumen={setResumen} setMensaje={setMensaje} />}
    </section>
  );
}

// ------------------------------------------------------------------------------------------- periodos
function Periodos({ resumen, recargar, setMensaje }) {
  const hoy = new Date();
  const [elegido, setElegido] = useState(resumen.periodos[0]?.id || null);
  const [nuevo, setNuevo] = useState({ tipo: "MEN", anio: hoy.getFullYear(), mes: hoy.getMonth() + 1, quincena: 1 });

  async function crear(e) {
    e.preventDefault();
    try {
      const p = await enviarJSON("/api/nomina/periodos/", "POST", nuevo);
      setElegido(p.id);
      setMensaje({ ok: `Se creó la ${p.nombre}.` });
      recargar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  return (
    <div className="periodos-nomina">
      <aside>
        <form className="tarjeta nuevo-periodo" onSubmit={crear}>
          <h4>Nuevo periodo</h4>
          <select value={nuevo.tipo} onChange={(e) => setNuevo({ ...nuevo, tipo: e.target.value })}>
            <option value="MEN">Mensual</option><option value="QUI">Quincenal</option>
          </select>
          <div className="fila">
            <select value={nuevo.mes} onChange={(e) => setNuevo({ ...nuevo, mes: Number(e.target.value) })}>
              {MESES.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
            </select>
            <input type="number" min="2024" max="2100" value={nuevo.anio} onChange={(e) => setNuevo({ ...nuevo, anio: Number(e.target.value) })} />
          </div>
          {nuevo.tipo === "QUI" && (
            <select value={nuevo.quincena} onChange={(e) => setNuevo({ ...nuevo, quincena: Number(e.target.value) })}>
              <option value={1}>Primera quincena (1 al 15)</option><option value={2}>Segunda quincena (16 al fin de mes)</option>
            </select>
          )}
          <button>Crear periodo</button>
        </form>
        <div className="lista-periodos">
          {resumen.periodos.map((p) => (
            <button key={p.id} className={elegido === p.id ? "activa" : ""} onClick={() => setElegido(p.id)}>
              <b>{fecha(p.desde)} – {fecha(p.hasta)}</b><span className={`estado-periodo e-${p.estado}`}>{p.estado_nombre}</span>
            </button>
          ))}
          {!resumen.periodos.length && <p className="sub">Aún no hay periodos.</p>}
        </div>
      </aside>
      {elegido ? <Periodo key={elegido} id={elegido} resumen={resumen} recargar={recargar} setMensaje={setMensaje}
        alBorrar={() => (setElegido(null), recargar())} /> : <p className="vacio">Cree el primer periodo de nómina.</p>}
    </div>
  );
}

function Periodo({ id, resumen, recargar, setMensaje, alBorrar }) {
  const [p, setP] = useState(null);
  const [empleados, setEmpleados] = useState([]);
  const [desprendible, setDesprendible] = useState(null);
  const [trabajando, setTrabajando] = useState(false);

  const cargar = () => api(`/api/nomina/periodos/${id}/`).then(setP).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => {
    cargar();
    api("/api/nomina/empleados/?activos=1").then(setEmpleados).catch(() => {});
  }, [id]);
  if (!p) return <p className="vacio">Cargando…</p>;
  const aprobado = p.estado === "APR";

  async function accion(ruta, ok) {
    setTrabajando(true);
    setMensaje(null);
    try {
      setP(await enviarJSON(`/api/nomina/periodos/${id}/${ruta}/`, "POST"));
      setMensaje({ ok });
      recargar();
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setTrabajando(false);
    }
  }
  async function borrar() {
    if (!confirm("¿Borrar este periodo con sus novedades?")) return;
    try {
      await enviarJSON(`/api/nomina/periodos/${id}/`, "DELETE");
      alBorrar();
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }

  return (
    <div className="detalle-periodo">
      <div className="barra">
        <div><h3>{p.nombre}</h3><span className={`estado-periodo e-${p.estado}`}>{p.estado_nombre}</span></div>
        {!aprobado && (
          <div className="acciones">
            <button className="secundario" onClick={borrar}>Borrar</button>
            <button disabled={trabajando} onClick={() => accion("liquidar", "Nómina liquidada.")}>{p.estado === "LIQ" ? "Volver a liquidar" : "Liquidar"}</button>
            {resumen.puede_aprobar && p.estado === "LIQ" && (
              <button disabled={trabajando || p.faltan_cuentas.length > 0} onClick={() => accion("aprobar", "Nómina aprobada y contabilizada.")}
                title={p.faltan_cuentas.length ? "Complete los datos que faltan" : ""}>Aprobar y contabilizar</button>
            )}
          </div>
        )}
      </div>
      {p.avisos.length > 0 && <ul className="avisos-nomina">{p.avisos.map((a, i) => <li key={i}>{a}</li>)}</ul>}
      {p.liquidaciones.length > 0 && <DocumentosNomina p={p} aprobado={aprobado} setMensaje={setMensaje} />}

      {p.liquidaciones.length > 0 && (
        <div className="desliza">
          <table className="tabla-nomina">
            <thead><tr><th>Empleado</th><th>Días</th><th>Devengado</th><th>Deducciones</th><th>Neto a pagar</th><th>Aportes</th><th>Prestaciones</th><th>Costo empresa</th></tr></thead>
            <tbody>
              {p.liquidaciones.map((l) => (
                <tr key={l.id} onClick={() => api(`/api/nomina/liquidaciones/${l.id}/`).then(setDesprendible)} title="Ver desprendible">
                  <td><b>{l.nombre}</b><br /><small className="sub">{l.documento}</small></td><td>{Number(l.dias)}</td>
                  <td>{pesos(l.devengado)}</td><td>{pesos(l.deducido)}</td><td><b>{pesos(l.neto)}</b></td>
                  <td>{pesos(l.aportes)}</td><td>{pesos(l.provisiones)}</td><td>{pesos(l.costo)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot><tr><td>Total</td><td /><td>{pesos(p.totales.devengado)}</td><td>{pesos(p.totales.deducido)}</td><td><b>{pesos(p.totales.neto)}</b></td>
              <td>{pesos(p.totales.aportes)}</td><td>{pesos(p.totales.provisiones)}</td><td>{pesos(p.totales.costo)}</td></tr></tfoot>
          </table>
        </div>
      )}

      <Novedades periodo={p} empleados={empleados} opciones={resumen.opciones} bloqueado={aprobado}
        alCambiar={cargar} setMensaje={setMensaje} />

      {p.asiento.length > 0 && (
        <div className="tarjeta">
          <h4>{aprobado ? "Asiento contable" : "Asiento que se va a contabilizar"}</h4>
          {p.faltan_cuentas.length > 0 && <p className="alerta">Para aprobar falta: {p.faltan_cuentas.join(", ")}. Complete la ficha del empleado o «Configuración».</p>}
          <table className="tabla-nomina asiento-nomina">
            <thead><tr><th>Cuenta</th><th>Descripción</th><th>Débito</th><th>Crédito</th></tr></thead>
            <tbody>
              {p.asiento.map((m, i) => (
                <tr key={i} className={m.cuenta ? "" : "sin-cuenta"}>
                  <td>{m.cuenta || "Sin cuenta"}</td><td>{m.descripcion}</td>
                  <td>{Number(m.debito) ? pesos(m.debito) : ""}</td><td>{Number(m.credito) ? pesos(m.credito) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {desprendible && <Desprendible d={desprendible} cerrar={() => setDesprendible(null)} />}
    </div>
  );
}

function Novedades({ periodo, empleados, opciones, bloqueado, alCambiar, setMensaje }) {
  const vacia = { empleado: "", tipo: "HED", cantidad: "", valor: "", fecha: "", descripcion: "" };
  const [n, setN] = useState(vacia);
  const porHoras = opciones.horas.includes(n.tipo), porDias = opciones.dias.includes(n.tipo);

  async function agregar(e) {
    e.preventDefault();
    const cuerpo = { empleado: Number(n.empleado), tipo: n.tipo, descripcion: n.descripcion };
    if (porHoras || porDias) cuerpo.cantidad = n.cantidad; else cuerpo.valor = n.valor;
    if (n.fecha) cuerpo.fecha = n.fecha;
    try {
      await enviarJSON(`/api/nomina/periodos/${periodo.id}/novedades/`, "POST", cuerpo);
      setN({ ...vacia, empleado: n.empleado, tipo: n.tipo });
      alCambiar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  async function quitar(id) {
    try {
      await enviarJSON(`/api/nomina/novedades/${id}/`, "DELETE");
      alCambiar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  return (
    <div className="tarjeta">
      <h4>Novedades del periodo</h4>
      {!bloqueado && (
        <form className="nueva-novedad" onSubmit={agregar}>
          <select required value={n.empleado} onChange={(e) => setN({ ...n, empleado: e.target.value })}>
            <option value="">Empleado…</option>
            {empleados.map((x) => <option key={x.id} value={x.id}>{x.nombre}</option>)}
          </select>
          <select value={n.tipo} onChange={(e) => setN({ ...n, tipo: e.target.value })}>
            {opciones.novedad.map((o) => <option key={o.id} value={o.id}>{o.nombre}</option>)}
          </select>
          {porHoras || porDias ? (
            <input required type="number" min="0.5" step="0.5" value={n.cantidad} onChange={(e) => setN({ ...n, cantidad: e.target.value })}
              placeholder={porHoras ? "Horas" : "Días"} />
          ) : (
            <input required type="number" min="1" step="1" value={n.valor} onChange={(e) => setN({ ...n, valor: e.target.value })} placeholder="Valor" />
          )}
          {porHoras && <input type="date" min={periodo.desde} max={periodo.hasta} value={n.fecha} onChange={(e) => setN({ ...n, fecha: e.target.value })} title="Fecha de las horas" />}
          <input value={n.descripcion} onChange={(e) => setN({ ...n, descripcion: e.target.value })} placeholder="Detalle (opcional)" maxLength={200} />
          <button>Agregar</button>
        </form>
      )}
      {periodo.novedades.length === 0 ? <p className="sub">Sin novedades: se liquida el salario, el auxilio y las prestaciones.</p> : (
        <table className="tabla-nomina">
          <tbody>
            {periodo.novedades.map((x) => (
              <tr key={x.id}>
                <td>{x.empleado_nombre}</td><td>{x.tipo_nombre}{x.descripcion ? ` · ${x.descripcion}` : ""}</td>
                <td>{Number(x.cantidad) ? `${Number(x.cantidad)} ${opciones.horas.includes(x.tipo) ? "h" : "días"}` : pesos(x.valor)}</td>
                <td>{fecha(x.fecha)}</td>
                <td>{!bloqueado && <button className="enlace" onClick={() => quitar(x.id)}>Quitar</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

/** Impresión de la nómina, desprendibles por correo y archivo plano del banco para pagar los netos. */
function DocumentosNomina({ p, aprobado, setMensaje }) {
  const [formatos, setFormatos] = useState([]);
  const [formato, setFormato] = useState("");
  const [fechaPago, setFechaPago] = useState(p.hasta);
  const [enviando, setEnviando] = useState(false);
  useEffect(() => {
    if (aprobado) api("/api/contabilidad/formatos-pago/").then((m) => {
      const activos = (m.formatos || []).filter((f) => f.activo);
      setFormatos(activos);
      setFormato(activos[0]?.id || "");
    }).catch(() => {});
  }, [aprobado]);
  const fallo = (e) => setMensaje({ error: e.message });
  const enviar = () => {
    if (!confirm("¿Enviar a cada empleado su desprendible en PDF al correo de su ficha?")) return;
    setEnviando(true);
    enviarJSON(`/api/nomina/periodos/${p.id}/enviar-desprendibles/`, "POST")
      .then((r) => setMensaje({ ok: `Desprendibles enviados: ${r.enviados.length}.`
        + (r.sin_correo.length ? ` Sin correo en la ficha: ${r.sin_correo.join(", ")}.` : "")
        + (r.fallidos.length ? ` No se pudieron enviar: ${r.fallidos.join(", ")}.` : "") }))
      .catch(fallo).finally(() => setEnviando(false));
  };
  return (
    <div className="documentos-nomina">
      <button className="secundario" onClick={() => descargar(`/api/nomina/periodos/${p.id}/pdf/`, `nomina-${p.hasta}.pdf`).catch(fallo)}>Imprimir nómina (PDF)</button>
      <button className="secundario" disabled={enviando} onClick={enviar}>{enviando ? "Enviando…" : "Enviar desprendibles por correo"}</button>
      {aprobado && (formatos.length ? (
        <span className="pago-banco">
          <select value={formato} onChange={(e) => setFormato(e.target.value)}>{formatos.map((f) => <option key={f.id} value={f.id}>{f.nombre}</option>)}</select>
          <input type="date" value={fechaPago} onChange={(e) => setFechaPago(e.target.value)} />
          <button className="secundario" onClick={() => descargarPost(`/api/nomina/periodos/${p.id}/archivo-pago/`,
            { formato, fecha_pago: fechaPago }, `pago-nomina-${p.hasta}.txt`).catch(fallo)}>Archivo de pago del banco</button>
        </span>
      ) : <small className="sub">Para el archivo de pago, cree el formato de su banco en Contabilidad › Cartera y bancos › Pagos programados.</small>)}
    </div>
  );
}

function Desprendible({ d, cerrar }) {
  const grupo = (clase, titulo) => {
    const ls = d.lineas.filter((l) => l.clase === clase);
    return ls.length > 0 && (
      <>
        <tr className="grupo"><td colSpan={3}>{titulo}</td></tr>
        {ls.map((l, i) => <tr key={`${clase}${i}`}><td>{l.descripcion}</td><td className="sub">{l.cantidad ? Number(l.cantidad) : ""}</td><td>{pesos(l.valor)}</td></tr>)}
      </>
    );
  };
  return (
    <div className="modal" onClick={cerrar}>
      <div className="tarjeta desprendible" onClick={(e) => e.stopPropagation()}>
        <div className="barra">
          <div><h3>Comprobante de pago</h3><span className="sub">{d.empresa} · NIT {d.nit}</span></div>
          <div className="acciones">
            <button className="secundario" onClick={() => descargar(`/api/nomina/liquidaciones/${d.id}/pdf/`, `desprendible-${d.documento}.pdf`)}>PDF</button>
            <button className="secundario" onClick={() => window.print()}>Imprimir</button><button className="secundario" onClick={cerrar}>Cerrar</button></div>
        </div>
        <p><b>{d.empleado}</b> · {d.documento}{d.cargo ? ` · ${d.cargo}` : ""}<br /><span className="sub">{d.periodo} · Salario {pesos(d.salario)} · {Number(d.dias)} días · IBC {pesos(d.ibc)}</span></p>
        <table className="tabla-nomina">
          <tbody>
            {grupo("DEV", "Devengos")}
            <tr className="total"><td>Total devengado</td><td /><td>{pesos(d.devengado)}</td></tr>
            {grupo("DED", "Deducciones")}
            <tr className="total"><td>Total deducciones</td><td /><td>{pesos(d.deducido)}</td></tr>
            <tr className="neto"><td>Neto a pagar</td><td /><td>{pesos(d.neto)}</td></tr>
          </tbody>
        </table>
        <details>
          <summary>Costo para la empresa: {pesos(d.costo)}</summary>
          <table className="tabla-nomina"><tbody>{grupo("APO", "Aportes del empleador")}{grupo("PRO", "Provisión de prestaciones")}</tbody></table>
        </details>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------- empleados
const CAMPOS_EMPLEADO = [
  ["nombres", "Nombres", "texto", true], ["apellidos", "Apellidos", "texto", true], ["tipo_documento", "Tipo de documento", "tipo_documento"],
  ["documento", "Documento", "texto", true], ["direccion", "Dirección", "texto"], ["ciudad", "Ciudad", "texto"],
  ["telefono", "Teléfono", "texto"], ["correo", "Correo (desprendibles)", "correo"], ["cargo", "Cargo", "texto"],
  ["funciones", "Funciones del cargo (para el contrato)", "texto"],
  ["contrato", "Contrato", "contrato"], ["fecha_ingreso", "Ingreso", "fecha", true],
  ["fecha_fin_contrato", "Fin pactado (término fijo)", "fecha"], ["obra_labor", "Obra o labor (contrato por obra)", "texto"],
  ["fecha_retiro", "Retiro", "fecha"],
  ["salario", "Salario mensual", "dinero", true], ["salario_integral", "Salario integral", "si"], ["clase_riesgo", "Riesgo ARL", "clase_riesgo"],
  ["area", "Área (gasto de administración, ventas o costo)", "area"],
  ["sede", "Centro de costo", "sede"], ["eps", "EPS", "entidad:eps"], ["fondo_pension", "Fondo de pensión", "entidad:pension"],
  ["fondo_cesantias", "Fondo de cesantías", "entidad:cesantias"], ["caja", "Caja (solo si es de otro departamento)", "entidad:caja"], ["pensionado", "Pensionado", "si"],
  ["dependientes", "Tiene dependientes (retención)", "si"], ["medicina_prepagada", "Medicina prepagada mensual", "dinero"],
  ["intereses_vivienda", "Intereses de vivienda mensuales", "dinero"], ["aportes_voluntarios", "Aportes voluntarios / AFC", "dinero"],
  ["auxilio_extralegal", "Auxilio extralegal mensual", "dinero"], ["auxilio_extralegal_concepto", "Concepto del auxilio (alimentación, rodamiento…)", "texto"],
  ["auxilio_extralegal_salarial", "El auxilio es salario (sin marcar: no salarial, art. 128 CST)", "si"],
  ["activo", "Activo", "si"],
];

function Empleados({ resumen, setMensaje }) {
  const [lista, setLista] = useState(null);
  const [editando, setEditando] = useState(null);
  const [cargando, setCargando] = useState(false);
  const cargar = () => api("/api/nomina/empleados/").then(setLista).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []);
  if (!lista) return <p className="vacio">Cargando…</p>;
  const nuevo = { tipo_documento: "13", contrato: "IND", clase_riesgo: "1", area: "ADM", activo: true, salario_integral: false, pensionado: false,
    dependientes: false, medicina_prepagada: 0, intereses_vivienda: 0, aportes_voluntarios: 0, auxilio_extralegal: 0,
    auxilio_extralegal_salarial: false };
  const contrato = (x) => descargar(`/api/nomina/empleados/${x.id}/contrato/`, `contrato-${x.documento}.docx`)
    .then(() => setMensaje({ ok: `Contrato de ${x.nombre} descargado (Word). Revíselo antes de firmar.` }))
    .catch((e) => setMensaje({ error: e.message }));
  return (
    <div className="empleados-nomina">
      <div className="barra"><h3>Empleados ({lista.filter((x) => x.activo).length} activos)</h3>
        <span className="acciones">
          {resumen.puede_aprobar && <button className="secundario" onClick={() => setCargando(!cargando)}>Cargar desde Excel</button>}
          <button onClick={() => setEditando(nuevo)}>+ Empleado</button>
        </span></div>
      {cargando && <CargaEmpleados setMensaje={setMensaje} alTerminar={() => (setCargando(false), cargar())} />}
      {editando && <FichaEmpleado inicial={editando} resumen={resumen} cerrar={() => setEditando(null)}
        alGuardar={(x, nuevo) => (setEditando(null), setMensaje({ ok: `${x.nombre} guardado.` }), cargar(), nuevo && x.contrato !== "APR" && x.contrato !== "APP" && contrato(x))} />}
      <div className="desliza">
        <table className="tabla-nomina">
          <thead><tr><th>Empleado</th><th>Cargo</th><th>Contrato</th><th>Ingreso</th><th>Salario</th><th /></tr></thead>
          <tbody>
            {lista.map((x) => (
              <tr key={x.id} className={x.activo ? "" : "inactivo"}>
                <td><b>{x.nombre}</b><br /><small className="sub">{x.documento}</small></td><td>{x.cargo}</td>
                <td>{resumen.opciones.contrato.find((c) => c.id === x.contrato)?.nombre}</td><td>{fecha(x.fecha_ingreso)}</td>
                <td>{pesos(x.salario)}{x.salario_integral ? " (integral)" : ""}</td>
                <td><button className="secundario" onClick={() => setEditando(x)}>Editar</button>{" "}
                  <button className="secundario" onClick={() => contrato(x)}>Contrato</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!lista.length && <p className="vacio">Aún no hay empleados.</p>}
      </div>
    </div>
  );
}

const ADRES = "https://servicios.adres.gov.co/BDUA/Consulta-Afiliados-BDUA";
const RUAF = "https://ruaf.sispro.gov.co/Filtro.aspx";

/** Consulta en ADRES hecha por la persona (tiene captcha); Kaizen lee el texto pegado y llena la ficha. */
function DesdeAdres({ datos, setDatos }) {
  const [texto, setTexto] = useState("");
  const [r, setR] = useState(null);
  async function leer() {
    try {
      const x = await enviarJSON("/api/nomina/empleados/leer-adres/", "POST", { texto, documento: datos.documento || "" });
      setR(x);
      if (x.documento) {
        setDatos({ ...datos, documento: x.documento, tipo_documento: x.tipo_documento || datos.tipo_documento,
          nombres: x.nombres || datos.nombres, apellidos: x.apellidos || datos.apellidos, eps: x.eps || datos.eps });
      }
    } catch (e) {
      setR({ avisos: [e.message] });
    }
  }
  return (
    <details className="desde-adres" open={!datos.nombres}>
      <summary>Llenar con la consulta de ADRES (nombre y EPS)</summary>
      <p className="ayuda">Consultas oficiales: <a href={ADRES} target="_blank" rel="noreferrer">ADRES (EPS)</a> ·{" "}
        <a href={RUAF} target="_blank" rel="noreferrer">RUAF-SISPRO (pensión y cesantías)</a></p>
      <ol className="ayuda">
        <li>Abra <a href={ADRES} target="_blank" rel="noreferrer">la consulta de afiliados de ADRES</a>, escriba la cédula, pulse Consultar y resuelva el captcha
          (permita las ventanas emergentes).</li>
        <li>En la ventana del resultado: <b>Ctrl + A</b> y <b>Ctrl + C</b>. Péguelo aquí y pulse «Llenar».</li>
      </ol>
      {/* Sin autocompletar: Chrome tomaba el cuadro por un campo de dirección y tapaba el pegado con sus direcciones guardadas */}
      <textarea rows={4} value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Pegue aquí el resultado de ADRES"
        name="resultado-consulta-adres" autoComplete="off" autoCorrect="off" spellCheck={false} data-lpignore="true" data-form-type="other" />
      <div className="fila">
        <button type="button" className="secundario" onClick={() => navigator.clipboard?.readText()
          .then((x) => setTexto(x || ""))
          .catch(() => alert("El navegador no dejó leer el portapapeles: haga clic en el cuadro y pulse Ctrl + V."))}>Pegar</button>
        <button type="button" className="secundario" disabled={!texto.trim()} onClick={leer}>Llenar</button>
      </div>
      {r && (
        <div className="resultado-adres">
          {r.eps && <p>✓ {r.nombres} {r.apellidos} · {r.eps} · {r.estado} · {r.regimen} · {r.tipo_afiliado}</p>}
          {r.avisos?.map((a) => <p key={a} className="error">⚠ {a}</p>)}
          <p className="sub">Pensión y cesantías: <a href={RUAF} target="_blank" rel="noreferrer">consulta del RUAF-SISPRO</a> (la hace el
            trabajador o con él: pide la fecha de expedición de la cédula).</p>
        </div>
      )}
    </details>
  );
}

function CargaEmpleados({ setMensaje, alTerminar }) {
  const campo = useRef(null);
  const [r, setR] = useState(null);
  const [actualizar, setActualizar] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  async function subir(registrar) {
    const archivo = campo.current?.files?.[0];
    if (!archivo) return setMensaje({ error: "Elija el Excel de empleados." });
    const f = new FormData();
    f.append("archivo", archivo);
    if (registrar) f.append("registrar", "1");
    if (actualizar) f.append("actualizar", "1");
    setOcupado(true);
    try {
      const x = await api("/api/nomina/empleados/importar/", { method: "POST", body: f });
      setR({ ...x, registrado: registrar && !x.errores.length });
      if (registrar && !x.errores.length) {
        setMensaje({ ok: `Empleados: ${x.nuevos.length} nuevos, ${x.actualizados.length} actualizados.` });
        alTerminar();
      }
    } catch (e) {
      setMensaje({ error: e.message });
    } finally {
      setOcupado(false);
    }
  }
  return (
    <div className="tarjeta carga-empleados">
      <h4>Cargar empleados desde Excel</h4>
      <p className="ayuda">Use la plantilla (la segunda fila explica cada columna). Se revisa con las mismas reglas de la ficha; si hay errores no se
        registra nada. La EPS, la pensión y las cesantías se pueden completar después con la consulta de ADRES y del RUAF.</p>
      <button type="button" className="enlace" onClick={() => descargar("/api/nomina/empleados/importar/", "plantilla-empleados-kaizen.xlsx")
        .catch((e) => setMensaje({ error: e.message }))}>Descargar plantilla</button>
      <input ref={campo} type="file" accept=".xlsx,.xlsm" onClick={(e) => { e.target.value = ""; }} onChange={() => setR(null)} />
      <label className="campo-si"><input type="checkbox" checked={actualizar} onChange={(e) => setActualizar(e.target.checked)} />
        Actualizar los empleados que ya existen (por documento)</label>
      <div className="acciones">
        <button type="button" className="secundario" disabled={ocupado} onClick={() => subir(false)}>Vista previa</button>
        <button type="button" disabled={ocupado || !r || r.registrado || r.errores.length > 0} onClick={() => subir(true)}>Cargar</button>
      </div>
      {r && (
        <div className="resultado-carga">
          <p>Nuevos: <b>{r.nuevos.length}</b> · Actualizados: <b>{r.actualizados.length}</b> · Sin cambios: <b>{r.sin_cambios}</b> · Errores: <b>{r.errores.length}</b></p>
          {r.errores.map((x) => <p key={x} className="error">{x}</p>)}
          {r.avisos.map((x) => <p key={x} className="ayuda">{x}</p>)}
        </div>
      )}
    </div>
  );
}

const BANCOS_NOMINA = ["BANCOLOMBIA", "BANCO DE BOGOTA", "DAVIVIENDA", "BBVA", "BANCO DE OCCIDENTE", "BANCO POPULAR", "BANCO AV VILLAS",
  "BANCO CAJA SOCIAL", "ITAU", "SCOTIABANK COLPATRIA", "BANCO AGRARIO", "GNB SUDAMERIS", "BANCO FALABELLA", "BANCO PICHINCHA",
  "BANCOOMEVA", "BANCO FINANDINA", "NEQUI", "DAVIPLATA"];

function FichaEmpleado({ inicial, resumen, cerrar, alGuardar }) {
  const [datos, setDatos] = useState(inicial);
  const [cuenta, setCuenta] = useState({ banco: inicial.cuenta_bancaria?.banco || "", tipo_cuenta: inicial.cuenta_bancaria?.tipo || "AHO",
    numero_cuenta: inicial.cuenta_bancaria?.numero || "" });
  const [errores, setErrores] = useState({});
  const listas = { ...resumen.opciones, sede: resumen.sedes.map((s) => ({ id: s.id, nombre: s.nombre })) };

  async function guardar(e) {
    e.preventDefault();
    const cuerpo = Object.fromEntries(CAMPOS_EMPLEADO.map(([k]) => [k, datos[k] === "" || datos[k] === undefined ? null : datos[k]])
      .filter(([k, v]) => v !== null || ["fecha_retiro", "fecha_fin_contrato", "sede"].includes(k)));
    if (cuenta.numero_cuenta) Object.assign(cuerpo, cuenta);
    try {
      const x = await enviarJSON(inicial.id ? `/api/nomina/empleados/${inicial.id}/` : "/api/nomina/empleados/", inicial.id ? "PATCH" : "POST", cuerpo);
      alGuardar(x, !inicial.id);
    } catch (err) {
      setErrores({ ...(err.campos || {}), error: err.message });
    }
  }
  return (
    <form className="tarjeta ficha-empleado" onSubmit={guardar} autoComplete="off">
      <ListasEntidades entidades={resumen.entidades} />
      <h4>{inicial.id ? `Editar ${inicial.nombre}` : "Nuevo empleado"}</h4>
      <DesdeAdres datos={datos} setDatos={setDatos} />
      {(resumen.config.arl || resumen.config.caja)
        ? <p className="sub">ARL de la empresa: <b>{resumen.config.arl || "sin definir"}</b> · Caja: <b>{resumen.config.caja || "sin definir"}</b> (Configuración).</p>
        : <p className="error">Defina la ARL y la caja de compensación de la empresa en Nómina › Configuración.</p>}
      <div className="campos">
        {CAMPOS_EMPLEADO.map(([k, etiqueta, tipo, requerido]) => (
          <label key={k} className={tipo === "si" ? "campo-si" : ""}>
            {tipo !== "si" && etiqueta}
            {tipo === "si" ? (
              <><input type="checkbox" checked={!!datos[k]} onChange={(e) => setDatos({ ...datos, [k]: e.target.checked })} />{etiqueta}</>
            ) : listas[tipo] ? (
              <select value={datos[k] ?? ""} onChange={(e) => setDatos({ ...datos, [k]: e.target.value })}>
                {tipo === "sede" && <option value="">—</option>}
                {listas[tipo].map((o) => <option key={o.id} value={o.id}>{o.nombre}</option>)}
              </select>
            ) : (
              <input required={requerido} list={tipo.startsWith("entidad:") ? `lista-${tipo.slice(8)}` : undefined}
                type={{ fecha: "date", dinero: "number", correo: "email" }[tipo] || "text"} min={tipo === "dinero" ? 0 : undefined}
                value={datos[k] ?? ""} onChange={(e) => setDatos({ ...datos, [k]: e.target.value })} />
            )}
            {errores[k] && <small className="error">{[].concat(errores[k]).join(" ")}</small>}
          </label>
        ))}
      </div>
      <h4>Cuenta para el pago de nómina</h4>
      <div className="campos">
        <label>Banco<select value={cuenta.banco} onChange={(e) => setCuenta({ ...cuenta, banco: e.target.value })}>
          <option value="">—</option>{BANCOS_NOMINA.map((b) => <option key={b} value={b}>{b}</option>)}</select></label>
        <label>Tipo de cuenta<select value={cuenta.tipo_cuenta} onChange={(e) => setCuenta({ ...cuenta, tipo_cuenta: e.target.value })}>
          <option value="AHO">Ahorros</option><option value="CTE">Corriente</option><option value="DEP">Depósito electrónico</option></select></label>
        <label>Número de cuenta<input inputMode="numeric" value={cuenta.numero_cuenta}
          onChange={(e) => setCuenta({ ...cuenta, numero_cuenta: e.target.value.replace(/\D/g, "") })} />
          {errores.numero_cuenta && <small className="error">{[].concat(errores.numero_cuenta).join(" ")}</small>}</label>
      </div>
      {errores.error && <p className="error">{errores.error}</p>}
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button><button>Guardar</button></div>
    </form>
  );
}

// Sugerencias con la lista oficial: la entidad debe coincidir para usar su auxiliar fija del PUC.
function ListasEntidades({ entidades }) {
  return Object.entries(entidades || {}).map(([k, lista]) => (
    <datalist key={k} id={`lista-${k}`}>{lista.map((n) => <option key={n} value={n} />)}</datalist>
  ));
}

// ------------------------------------------------------------------------------------------- configuración
function Configuracion({ resumen, setResumen, setMensaje }) {
  const [exonerada, setExonerada] = useState(resumen.config.exonerada_aportes);
  const [arl, setArl] = useState(resumen.config.arl || "");
  const [caja, setCaja] = useState(resumen.config.caja || "");
  const esquema = resumen.esquema_cuentas;

  async function guardar(e) {
    e.preventDefault();
    try {
      setResumen(await enviarJSON("/api/nomina/configuracion/", "PUT", { exonerada_aportes: exonerada, arl, caja }));
      setMensaje({ ok: "Configuración guardada." });
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  return (
    <form className="tarjeta configuracion-nomina" onSubmit={guardar}>
      <label className="campo-si">
        <input type="checkbox" checked={exonerada} onChange={(e) => setExonerada(e.target.checked)} />
        Exonerada de salud del empleador, SENA e ICBF (art. 114-1 E.T.: persona jurídica, trabajadores con menos de 10 salarios mínimos)
      </label>
      <div className="campos-empresa-nomina">
        <ListasEntidades entidades={resumen.entidades} />
        <label>ARL de la empresa<input list="lista-arl" value={arl} onChange={(e) => setArl(e.target.value)} placeholder="Ej. Positiva, Sura, Colmena…" /></label>
        <label>Caja de compensación<input list="lista-caja" value={caja} onChange={(e) => setCaja(e.target.value)} placeholder="Ej. Compensar, Cafam, Comfenalco…" /></label>
      </div>
      <p className="ayuda">La ARL la elige el empleador y cubre a todos los trabajadores; la clase de riesgo va en cada empleado.
        La caja es la de la empresa; si un trabajador labora en otro departamento, su caja va en su ficha.</p>
      <button>Guardar configuración</button>

      <h4>Cuentas contables (fijas)</h4>
      <p className="ayuda">Kaizen contabiliza la nómina con el PUC y no se editan. El gasto va a la cuenta del <b>área</b> que tiene cada
        empleado en su ficha. Los pasivos van a su cuenta, con una auxiliar por fondo o entidad que Kaizen crea al aprobar.</p>
      <div className="desplazable">
        <table className="tabla">
          <thead><tr><th>Gasto</th><th>Administración</th><th>Ventas</th><th>Costo</th></tr></thead>
          <tbody>{esquema.gastos.map((g) => (
            <tr key={g.concepto}><td>{g.concepto}</td><td>{g.adm}</td><td>{g.ven}</td><td>{g.cos}</td></tr>))}</tbody>
        </table>
        <table className="tabla">
          <thead><tr><th>Pasivo</th><th>Cuenta</th><th>Auxiliar</th></tr></thead>
          <tbody>{esquema.pasivos.map((p) => (
            <tr key={p.concepto}><td>{p.concepto}</td><td>{p.cuenta}</td><td>{p.auxiliar}</td></tr>))}</tbody>
        </table>
      </div>
    </form>
  );
}


// ------------------------------------------------------------------------------------------- prestaciones y contratos
const fechaHoy = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

/** Prima, cesantías con intereses y libro de vacaciones de todos los empleados al corte. */
function Prestaciones({ setMensaje }) {
  const [f, setF] = useState({ tipo: "prima", corte: fechaHoy() });
  const [d, setD] = useState(null);
  const cargar = () => api(`/api/nomina/prestaciones/?${new URLSearchParams(f)}`).then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, [f.tipo]); // eslint-disable-line react-hooks/exhaustive-deps
  const vac = f.tipo === "vacaciones";
  return (
    <div className="tarjeta">
      <div className="barra">
        <div className="subtabs">
          {[["prima", "Prima de servicios"], ["cesantias", "Cesantías e intereses"], ["vacaciones", "Libro de vacaciones"]].map(([id, n]) => (
            <button key={id} className={f.tipo === id ? "tab activa" : "tab"} onClick={() => (setF({ ...f, tipo: id }), setD(null))}>{n}</button>))}
        </div>
        <span className="acciones">
          <input type="date" value={f.corte} onChange={(e) => setF({ ...f, corte: e.target.value })} />
          <button className="secundario" onClick={cargar}>Calcular</button>
          <button className="secundario" onClick={() => descargar(`/api/nomina/prestaciones/?${new URLSearchParams({ ...f, formato: "xlsx" })}`,
            `${f.tipo}-${f.corte}.xlsx`).catch((e) => setMensaje({ error: e.message }))}>Excel</button>
        </span>
      </div>
      <p className="ayuda">{vac ? "15 días hábiles por año trabajado (art. 186 CST): causados, disfrutados (novedades de vacaciones) y pendientes."
        : f.tipo === "prima" ? "Base: salario + auxilio de transporte + promedio de lo variable salarial. Se paga a más tardar el 30 de junio y el 20 de diciembre."
          : "Cesantías del año (se consignan al fondo antes del 14 de febrero) e intereses del 12 % anual (se pagan al trabajador en enero)."}</p>
      {d && <>
        <h4>{d.titulo}</h4>
        <div className="desliza"><table className="tabla-nomina">
          <thead><tr><th>Empleado</th>{vac ? <><th>Ingreso</th><th>Días causados</th><th>Disfrutados</th><th>Pendientes</th><th>Valor pendiente</th></>
            : <><th>Días</th><th>Base</th><th>{f.tipo === "prima" ? "Prima" : "Cesantías"}</th>{f.tipo === "cesantias" && <><th>Intereses</th><th>Fondo</th></>}</>}</tr></thead>
          <tbody>{d.filas.map((x) => (
            <tr key={x.documento} className={x.alerta ? "alerta" : ""}><td><b>{x.empleado}</b><br /><small className="sub">{x.documento}</small></td>
              {vac ? <><td>{fecha(x.ingreso)}</td><td>{Number(x.causados)}</td><td>{Number(x.disfrutados)}</td>
                <td>{Number(x.pendientes)}{x.alerta ? " ⚠" : ""}</td><td>{pesos(x.valor_pendiente)}</td></>
                : <><td>{x.dias}</td><td>{pesos(x.base)}</td><td>{pesos(x.valor)}</td>{f.tipo === "cesantias" && <><td>{pesos(x.intereses)}</td><td>{x.fondo}</td></>}</>}
            </tr>))}</tbody>
          <tfoot><tr className="total"><td>Total</td>{vac ? <><td colSpan={4} /><td>{pesos(d.total_pendiente)}</td></>
            : <><td colSpan={2} /><td>{pesos(d.totales.valor)}</td>{f.tipo === "cesantias" && <><td>{pesos(d.totales.intereses)}</td><td /></>}</>}</tr></tfoot>
        </table></div>
        {vac && <p className="sub">⚠ Más de 30 días pendientes: el empleador debe concederlas (art. 187 CST); solo se compensan en dinero al terminar el contrato o hasta la mitad por acuerdo.</p>}
      </>}
    </div>
  );
}

/** Contratos vigentes con alertas (término fijo por vencer, periodo de prueba) y liquidación final del contrato. */
function Contratos({ setMensaje }) {
  const [d, setD] = useState(null);
  const [liq, setLiq] = useState(null); // {id, empleado, retiro, motivo, dias_salario, vacaciones, resultado}
  const cargar = () => api("/api/nomina/contratos/").then(setD).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []);
  if (!d) return <p className="vacio">Cargando…</p>;
  const cuerpo = (extra = {}) => ({ retiro: liq.retiro, motivo: liq.motivo, dias_salario: liq.dias_salario || 0, vacaciones: liq.vacaciones, ...extra });
  const calcular = () => enviarJSON(`/api/nomina/empleados/${liq.id}/liquidacion-contrato/`, "POST", cuerpo())
    .then((r) => setLiq({ ...liq, resultado: r })).catch((e) => setMensaje({ error: e.message }));
  const pdf = (registrar) => {
    if (registrar && !confirm(`¿Registrar el retiro de ${liq.empleado} el ${liq.retiro}? Se contabiliza el comprobante de liquidación y el empleado queda inactivo.`)) return;
    descargarPost(`/api/nomina/empleados/${liq.id}/liquidacion-contrato/`, cuerpo({ formato: "pdf", registrar_retiro: registrar }), `liquidacion-${liq.id}.pdf`)
      .then(() => (registrar ? (setMensaje({ ok: `Retiro de ${liq.empleado} registrado y contabilizado en el comprobante de liquidación (Contabilidad › Comprobantes). Liquidación descargada.` }), setLiq(null), cargar()) : null))
      .catch((e) => setMensaje({ error: e.message }));
  };
  return (
    <div className="tarjeta">
      <h4>Contratos de trabajo</h4>
      <div className="desliza"><table className="tabla-nomina">
        <thead><tr><th>Empleado</th><th>Contrato</th><th>Ingreso</th><th>Fin pactado</th><th>Salario</th><th>Alerta</th><th /></tr></thead>
        <tbody>{d.contratos.map((x) => (
          <tr key={x.id}><td><b>{x.empleado}</b><br /><small className="sub">{x.documento} · {x.cargo}</small></td><td>{x.contrato}</td>
            <td>{fecha(x.ingreso)}</td><td>{x.fin ? fecha(x.fin) : "—"}</td><td>{pesos(x.salario)}</td><td className={x.alerta ? "error" : ""}>{x.alerta}</td>
            <td><button className="secundario" onClick={() => descargar(`/api/nomina/empleados/${x.id}/contrato/`, `contrato-${x.documento}.docx`)
              .catch((e) => setMensaje({ error: e.message }))}>Contrato</button>{" "}
              <button className="secundario" onClick={() => setLiq({ id: x.id, empleado: x.empleado, retiro: x.fin || fechaHoy(),
                motivo: x.tipo === "FIJ" ? "PLA" : "REN", dias_salario: 0, vacaciones: true })}>Liquidar</button></td></tr>))}</tbody>
      </table></div>
      {liq && (
        <div className="tarjeta liquidacion-contrato">
          <h4>Liquidación de {liq.empleado}</h4>
          <div className="campos">
            <label>Fecha de retiro<input type="date" value={liq.retiro} onChange={(e) => setLiq({ ...liq, retiro: e.target.value, resultado: null })} /></label>
            <label>Motivo<select value={liq.motivo} onChange={(e) => setLiq({ ...liq, motivo: e.target.value, resultado: null })}>
              {d.motivos.map((m) => <option key={m.id} value={m.id}>{m.nombre}</option>)}</select></label>
            <label>Días de salario sin pagar<input type="number" min="0" max="30" value={liq.dias_salario}
              onChange={(e) => setLiq({ ...liq, dias_salario: e.target.value, resultado: null })} /></label>
            <label className="campo-si"><input type="checkbox" checked={liq.vacaciones} onChange={(e) => setLiq({ ...liq, vacaciones: e.target.checked, resultado: null })} />
              Compensar vacaciones pendientes</label>
          </div>
          <div className="acciones"><button className="secundario" onClick={() => setLiq(null)}>Cerrar</button><button onClick={calcular}>Calcular</button></div>
          {liq.resultado && (<>
            <table className="tabla-nomina"><tbody>
              {liq.resultado.lineas.map((l) => <tr key={l.concepto}><td>{l.concepto}</td><td className="sub">{l.dias ?? ""}</td><td>{pesos(l.valor)}</td></tr>)}
              <tr className="total"><td>Total devengado</td><td /><td>{pesos(liq.resultado.total)}</td></tr>
              {liq.resultado.deducciones.map((l) => <tr key={l.concepto}><td>{l.concepto}</td><td /><td>−{pesos(l.valor)}</td></tr>)}
              <tr className="neto"><td>Neto a pagar</td><td /><td>{pesos(liq.resultado.neto)}</td></tr>
            </tbody></table>
            {liq.resultado.avisos.map((a) => <p key={a} className="ayuda">{a}</p>)}
            <div className="acciones">
              <button className="secundario" onClick={() => pdf(false)}>Descargar PDF</button>
              <button onClick={() => pdf(true)}>Registrar retiro y descargar</button>
            </div>
          </>)}
        </div>
      )}
    </div>
  );
}
