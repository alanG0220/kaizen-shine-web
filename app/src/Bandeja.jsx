import { Fragment, useEffect, useRef, useState } from "react";
import { registrarVista } from "./actividad";
import { api } from "./api";

const pesos = (v) =>
  Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });

const CLASES = { GAS: "Costo / gasto", IVA: "IVA descontable", RET: "Retención", CXP: "Por pagar" };
const BLOQUEADOS = ["APR", "EXP"];

/**
 * Bandeja de revisión: el sistema propone el asiento de cada documento con lo aprendido;
 * el auxiliar corrige y marca revisado; el contador aprueba uno a uno o en lote.
 * Cada aprobación enseña al sistema para que la próxima factura salga sola.
 */
export default function Bandeja({ empresa, version }) {
  const [docs, setDocs] = useState([]);
  const [estado, setEstado] = useState("");
  const [abierto, setAbierto] = useState(null);
  const [seleccion, setSeleccion] = useState(new Set());
  const [cuentas, setCuentas] = useState([]);
  const [mensaje, setMensaje] = useState(null);
  const [trabajando, setTrabajando] = useState(false);
  const [recarga, setRecarga] = useState(0);
  const abiertoDesde = useRef(null);
  const puedeAprobar = ["Administrador", "Contador"].includes(empresa.rol);
  const puedeCausar = empresa.rol !== "Cliente";

  useEffect(() => {
    const q = new URLSearchParams(estado ? { estado } : {});
    api(`/api/documentos/?${q}`).then((r) => setDocs(r.results)).catch(() => setDocs([]));
  }, [empresa.id, estado, version, recarga]);

  useEffect(() => {
    if (puedeCausar) api("/api/cuentas/").then(setCuentas).catch(() => setCuentas([]));
  }, [empresa.id, puedeCausar]);

  function alternar(id) {
    if (abierto) registrarVista(abierto, abiertoDesde.current);
    setAbierto(abierto === id ? null : id);
    abiertoDesde.current = Date.now();
  }

  function marcar(id) {
    const s = new Set(seleccion);
    s.has(id) ? s.delete(id) : s.add(id);
    setSeleccion(s);
  }

  async function accion(fn, exito) {
    setTrabajando(true);
    setMensaje(null);
    try {
      const r = await fn();
      setMensaje({ ok: true, texto: exito(r) });
      setRecarga((n) => n + 1);
    } catch (e) {
      setMensaje({ ok: false, texto: e.message });
    } finally {
      setTrabajando(false);
    }
  }

  const causarImportados = () =>
    accion(
      () => api("/api/documentos/causar-pendientes/", { method: "POST" }),
      (r) => `${r.causados} ${r.causados === 1 ? "documento causado" : "documentos causados"}`
        + (r.pendientes ? `; ${r.pendientes} ${r.pendientes === 1 ? "quedó pendiente" : "quedaron pendientes"}` : "") + ".",
    );

  const aprobarLote = () =>
    accion(
      () => api("/api/documentos/aprobar-lote/", { method: "POST", body: JSON.stringify({ ids: [...seleccion] }) }),
      (r) => {
        setSeleccion(new Set());
        const errores = Object.entries(r.errores);
        return `${r.aprobados.length} ${r.aprobados.length === 1 ? "aprobado" : "aprobados"}.` + (errores.length ? ` No se aprobaron ${errores.length}: ${errores.map(([, m]) => m).join(" · ")}` : "");
      },
    );

  return (
    <section className="tarjeta">
      <div className="fila barra">
        <h2>Bandeja de revisión</h2>
        <div className="acciones">
          <select value={estado} onChange={(e) => setEstado(e.target.value)}>
            <option value="">Todos los estados</option>
            <option value="IMP">Importado</option>
            <option value="PRO">Propuesto</option>
            <option value="REV">Revisado</option>
            <option value="PEN">Pendiente</option>
            <option value="APR">Aprobado</option>
            <option value="EXP">Exportado</option>
          </select>
          {puedeCausar && <button className="secundario" disabled={trabajando} onClick={causarImportados}>Causar importados</button>}
          {puedeAprobar && (
            <button disabled={trabajando || seleccion.size === 0} onClick={aprobarLote}>
              Aprobar seleccionados ({seleccion.size})
            </button>
          )}
        </div>
      </div>
      {mensaje && <p className={mensaje.ok ? "aviso-ok" : "error"}>{mensaje.texto}</p>}
      <table>
        <thead>
          <tr>
            {puedeAprobar && <th />}
            <th>Fecha</th><th>Documento</th><th>Proveedor</th><th className="num">IVA</th><th className="num">Total</th><th>Estado</th>
          </tr>
        </thead>
        <tbody>
          {docs.map((d) => (
            <Fragment key={d.id}>
              <tr className="clic" onClick={() => alternar(d.id)}>
                {puedeAprobar && (
                  <td onClick={(e) => e.stopPropagation()}>
                    {!BLOQUEADOS.includes(d.estado) && d.estado !== "IMP" && (
                      <input type="checkbox" aria-label={`Seleccionar ${d.prefijo}${d.numero}`}
                        checked={seleccion.has(d.id)} onChange={() => marcar(d.id)} />
                    )}
                  </td>
                )}
                <td>{d.fecha || "—"}</td>
                <td>{d.prefijo}{d.numero}</td>
                <td>{d.tercero_nombre}<br /><small>{d.tercero_nit}</small></td>
                <td className="num">{pesos(d.iva)}</td>
                <td className="num">{pesos(d.total)}</td>
                <td><span className={`estado e-${d.estado}`}>{d.estado_nombre}</span>{d.motivo_pendiente && <small> · {d.motivo_pendiente}</small>}</td>
              </tr>
              {abierto === d.id && (
                <tr className="detalle">
                  <td colSpan={puedeAprobar ? 7 : 6}>
                    <Asiento id={d.id} cuentas={cuentas} puedeCausar={puedeCausar} puedeAprobar={puedeAprobar}
                      alCambiar={() => setRecarga((n) => n + 1)} />
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
          {docs.length === 0 && (
            <tr><td colSpan={7} className="vacio">No hay documentos con este filtro.</td></tr>
          )}
        </tbody>
      </table>
    </section>
  );
}

function Asiento({ id, cuentas, puedeCausar, puedeAprobar, alCambiar }) {
  const [datos, setDatos] = useState(null);
  const [cambios, setCambios] = useState({});
  const [error, setError] = useState(null);
  const [trabajando, setTrabajando] = useState(false);

  useEffect(() => {
    api(`/api/documentos/${id}/causacion/`).then(setDatos).catch((e) => setError(e.message));
  }, [id]);

  async function enviar(ruta, cuerpo) {
    setTrabajando(true);
    setError(null);
    try {
      setDatos(await api(ruta, { method: "POST", body: JSON.stringify(cuerpo) }));
      setCambios({});
      alCambiar();
    } catch (e) {
      setError(e.message);
    } finally {
      setTrabajando(false);
    }
  }

  if (!datos) return error ? <p className="error">{error}</p> : <p>Cargando…</p>;
  const { documento: d, causacion: c } = datos;
  const bloqueado = BLOQUEADOS.includes(d.estado);
  const faltan = c ? c.movimientos.filter((m) => m.clase === "GAS" && !m.cuenta_id && !cambios[m.id]).length : 0;

  return (
    <div className="asiento">
      <div className="lineas">
        {d.lineas.length === 0 ? "Sin líneas (falta XML)" : d.lineas.map((l) => (
          <div key={l.orden}>{l.orden}. {l.descripcion} — {Number(l.cantidad)} × base {pesos(l.base)} · IVA {pesos(l.iva)}</div>
        ))}
      </div>
      {!c ? (
        puedeCausar && <button disabled={trabajando} onClick={() => enviar(`/api/documentos/${id}/causacion/`, {})}>Causar</button>
      ) : (
        <>
          <p className="origen">
            <b>{c.origen_nombre}</b>{c.confianza > 0 && ` · confianza ${Math.round(c.confianza * 100)} %`} · {c.motivo}
            {c.concepto_retencion && <> · concepto <code>{c.concepto_retencion}</code></>} · versión {c.version}
          </p>
          <table className="movimientos">
            <thead>
              <tr><th>Tipo</th><th>Cuenta</th><th>Detalle</th><th className="num">Débito</th><th className="num">Crédito</th></tr>
            </thead>
            <tbody>
              {c.movimientos.map((m) => (
                <tr key={m.id} className={!m.cuenta_id && !cambios[m.id] ? "sin-cuenta" : ""}>
                  <td>{CLASES[m.clase]}</td>
                  <td>
                    {m.clase === "GAS" && puedeCausar && !bloqueado ? (
                      <select aria-label={`Cuenta para ${m.descripcion}`} value={cambios[m.id] ?? m.cuenta_id ?? ""}
                        onChange={(e) => setCambios({ ...cambios, [m.id]: Number(e.target.value) })}>
                        <option value="" disabled>Elegir cuenta…</option>
                        {cuentas.map((x) => <option key={x.id} value={x.id}>{x.codigo} {x.nombre}</option>)}
                      </select>
                    ) : (m.cuenta || <span className="error">Sin cuenta</span>)}
                  </td>
                  <td>{m.descripcion}{m.motivo && <><br /><small>{m.motivo}</small></>}</td>
                  <td className="num">{Number(m.debito) ? pesos(m.debito) : ""}</td>
                  <td className="num">{Number(m.credito) ? pesos(m.credito) : ""}</td>
                </tr>
              ))}
              <tr className="total">
                <td colSpan={3}>{c.cuadra ? "El asiento cuadra" : <span className="error">El asiento no cuadra</span>}</td>
                <td className="num">{pesos(c.debitos)}</td>
                <td className="num">{pesos(c.creditos)}</td>
              </tr>
            </tbody>
          </table>
          {c.avisos.length > 0 && (
            <ul className="avisos">{c.avisos.map((a) => <li key={a}>{a}</li>)}</ul>
          )}
          {error && <p className="error">{error}</p>}
          {!bloqueado && puedeCausar && (
            <div className="acciones">
              <button className="secundario" disabled={trabajando} onClick={() => enviar(`/api/documentos/${id}/causacion/`, {})}>
                Volver a causar
              </button>
              <button className="secundario" disabled={trabajando || faltan > 0}
                onClick={() => enviar(`/api/documentos/${id}/aprobar/`, { cambios, solo_revisar: true })}>
                Marcar revisado
              </button>
              {puedeAprobar && (
                <button disabled={trabajando || faltan > 0}
                  onClick={() => enviar(`/api/documentos/${id}/aprobar/`, { cambios })}>
                  Aprobar{Object.keys(cambios).length ? " con corrección" : ""}
                </button>
              )}
              {faltan > 0 && <small>Elija la cuenta de {faltan} línea{faltan > 1 ? "s" : ""} para continuar.</small>}
            </div>
          )}
        </>
      )}
    </div>
  );
}
