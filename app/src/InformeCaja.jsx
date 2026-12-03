import { useEffect, useState } from "react";
import { api, enviar } from "./api";

const pesos = (v) =>
  Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const fecha = (v) => (v ? new Date(v).toLocaleString("es-CO", { dateStyle: "short", timeStyle: "short" }) : "—");
const hora = (v) => new Date(v).toLocaleTimeString("es-CO", { hour: "2-digit", minute: "2-digit" });

/** Informe final de caja: ventas, formas de pago, ingresos y retiros, y arqueo. Se puede imprimir. */
export function InformeCaja({ informe, acciones }) {
  const { turno, resumen, arqueo } = informe;
  const dif = Number(arqueo.diferencia || 0);
  return (
    <article className="informe tarjeta">
      <div className="informe-cabeza">
        <h3>Informe de caja · Turno {turno.id}</h3>
        <p className="sub">
          {turno.punto} · Cajero: {turno.cajero} · {fecha(turno.abierto)} a {fecha(turno.cerrado)}
        </p>
        <p className={`estado-turno t-${turno.estado}`}>{turno.estado_nombre}</p>
      </div>

      <section>
        <h4>Resumen de ventas</h4>
        <dl className="totales">
          <dt>Documentos</dt><dd>{resumen.cantidad}{resumen.anuladas ? ` (+${resumen.anuladas} anuladas)` : ""}</dd>
          {resumen.personas > 0 && (<><dt>Personas atendidas en mesa</dt><dd>{resumen.personas}</dd></>)}
          <dt>Base</dt><dd>{pesos(resumen.base)}</dd>
          {Number(resumen.inc) > 0 && (<><dt>Impoconsumo</dt><dd>{pesos(resumen.inc)}</dd></>)}
          {Number(resumen.iva) > 0 && (<><dt>IVA</dt><dd>{pesos(resumen.iva)}</dd></>)}
          {Number(resumen.propinas) > 0 && (<><dt>Propinas (para terceros)</dt><dd>{pesos(resumen.propinas)}</dd></>)}
          {Number(resumen.recargos_domicilio_propio) > 0 && (<><dt>Domicilios propios (ingreso)</dt><dd>{pesos(resumen.recargos_domicilio_propio)}</dd></>)}
          {Number(resumen.recargos_domicilio_terceros) > 0 && (<><dt>Domicilios de terceros (para terceros)</dt><dd>{pesos(resumen.recargos_domicilio_terceros)}</dd></>)}
          <dt className="total">Total vendido</dt><dd className="total">{pesos(resumen.total)}</dd>
        </dl>
        {(resumen.rechazadas_dian > 0 || resumen.pendientes_dian > 0) && (
          <p className="alerta">
            DIAN: {resumen.rechazadas_dian} rechazadas y {resumen.pendientes_dian} pendientes de envío. Revíselas antes de dar el turno por revisado.
          </p>
        )}
      </section>

      <section>
        <h4>Formas de pago</h4>
        <table>
          <thead><tr><th>Forma</th><th>Detalle</th><th className="num">Pagos</th><th className="num">Valor</th></tr></thead>
          <tbody>
            {informe.formas_pago.map((f, i) => (
              <tr key={i}><td>{f.forma}</td><td>{f.tipo}</td><td className="num">{f.cantidad}</td><td className="num">{pesos(f.valor)}</td></tr>
            ))}
          </tbody>
        </table>
        <h4>Por cuenta de caja o banco</h4>
        <table>
          <tbody>
            {informe.por_cuenta.map((c) => (
              <tr key={c.cuenta}><td>{c.cuenta}</td><td className="num">{pesos(c.valor)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <h4>Arqueo de efectivo</h4>
        <dl className="totales">
          <dt>Base inicial</dt><dd>{pesos(arqueo.base_inicial)}</dd>
          <dt>+ Ventas en efectivo</dt><dd>{pesos(arqueo.ventas_efectivo)}</dd>
          <dt>− Cambios entregados</dt><dd>{pesos(arqueo.cambios)}</dd>
          <dt>+ Ingresos de efectivo</dt><dd>{pesos(arqueo.ingresos)}</dd>
          <dt>− Retiros</dt><dd>{pesos(arqueo.retiros)}</dd>
          <dt className="total">Efectivo esperado</dt><dd className="total">{pesos(arqueo.esperado)}</dd>
          <dt>Contado por el cajero</dt><dd>{arqueo.contado == null ? "Turno abierto" : pesos(arqueo.contado)}</dd>
          <dt className="total">Diferencia</dt>
          <dd className={dif === 0 ? "total" : "total error"}>{arqueo.contado == null ? "—" : `${pesos(dif)} ${dif < 0 ? "(faltante)" : dif > 0 ? "(sobrante)" : ""}`}</dd>
        </dl>
        {turno.observacion_cierre && <p>Observación del cajero: {turno.observacion_cierre}</p>}
      </section>

      {informe.movimientos.length > 0 && (
        <section>
          <h4>Ingresos y retiros</h4>
          <table>
            <tbody>
              {informe.movimientos.map((m, i) => (
                <tr key={i}><td>{hora(m.hora)}</td><td>{m.tipo}</td><td>{m.motivo}</td><td>{m.usuario}</td><td className="num">{pesos(m.valor)}</td></tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <section>
        <h4>Ventas del turno</h4>
        <table>
          <thead><tr><th>Hora</th><th>Documento</th><th>Mesa / cliente</th><th>Pagos</th><th>Estado</th><th className="num">Total</th></tr></thead>
          <tbody>
            {informe.ventas.map((v) => (
              <tr key={v.id} className={v.anulada ? "anulada" : ""}>
                <td>{hora(v.hora)}</td><td>{v.numero}</td><td>{v.mesa || v.canal}</td><td>{v.pagos}</td><td>{v.estado}</td>
                <td className="num">{pesos(v.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {(turno.revisado || turno.recibido) && (
        <section>
          <h4>Auditoría</h4>
          {turno.revisado && <p>Revisado por {turno.revisado_por} el {fecha(turno.revisado)}{turno.nota_revision ? `: ${turno.nota_revision}` : ""}</p>}
          {turno.recibido && <p>Recibido por contabilidad ({turno.recibido_por}) el {fecha(turno.recibido)}</p>}
        </section>
      )}

      <div className="acciones no-imprimir">
        <button className="secundario" onClick={() => window.print()}>Imprimir</button>
        {acciones}
      </div>
    </article>
  );
}

const ESTADOS = [
  { id: "CER", nombre: "Por revisar (administrador)" },
  { id: "REV", nombre: "Por recibir (contabilidad)" },
  { id: "CON", nombre: "Recibidos por contabilidad" },
  { id: "ABI", nombre: "Abiertos" },
];

/** Auditoría de caja: el administrador revisa cada turno cerrado y contabilidad lo recibe. */
export default function AuditoriaCaja({ empresa }) {
  const [estado, setEstado] = useState("CER");
  const [turnos, setTurnos] = useState([]);
  const [informe, setInforme] = useState(null);
  const [nota, setNota] = useState("");
  const [mensaje, setMensaje] = useState(null);
  const [recarga, setRecarga] = useState(0);
  const esAdmin = empresa.rol === "Administrador";

  useEffect(() => {
    api(`/api/pos/turnos/?estado=${estado}`).then(setTurnos).catch((e) => setMensaje({ error: e.message }));
  }, [empresa.id, estado, recarga]);

  async function ver(id) {
    setMensaje(null);
    setNota("");
    try {
      setInforme(await api(`/api/pos/turnos/${id}/informe/`));
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }
  async function paso(ruta, datos, ok) {
    setMensaje(null);
    try {
      setInforme(await enviar(`/api/pos/turnos/${informe.turno.id}/${ruta}/`, datos));
      setMensaje({ ok });
      setRecarga((n) => n + 1);
    } catch (e) {
      setMensaje({ error: e.message });
    }
  }

  const t = informe?.turno;
  return (
    <section className="auditoria">
      <div className="barra">
        <h2>Auditoría de caja</h2>
        <select value={estado} onChange={(e) => (setEstado(e.target.value), setInforme(null))}>
          {ESTADOS.map((e) => <option key={e.id} value={e.id}>{e.nombre}</option>)}
        </select>
      </div>
      <p className="ayuda">El cajero cierra con arqueo ciego → el administrador revisa el informe → contabilidad lo recibe.</p>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}
      <table className="no-imprimir">
        <thead><tr><th>Turno</th><th>Punto</th><th>Cajero</th><th>Abierto</th><th>Cerrado</th><th className="num">Diferencia</th><th /></tr></thead>
        <tbody>
          {turnos.map((x) => (
            <tr key={x.id} className={x.vencido ? "alerta" : ""}>
              <td>{x.id}</td><td>{x.punto}</td><td>{x.cajero}</td><td>{fecha(x.abierto)}{x.vencido ? " · sin cerrar" : ""}</td>
              <td>{fecha(x.cerrado)}</td>
              <td className={Number(x.diferencia || 0) === 0 ? "num" : "num error"}>{x.diferencia == null ? "—" : pesos(x.diferencia)}</td>
              <td><button className="secundario" onClick={() => ver(x.id)}>Ver informe</button></td>
            </tr>
          ))}
          {turnos.length === 0 && <tr><td colSpan="7" className="vacio">No hay turnos en este estado.</td></tr>}
        </tbody>
      </table>
      {informe && (
        <InformeCaja
          informe={informe}
          acciones={
            <>
              {t.estado === "CER" && esAdmin && (
                <>
                  <input value={nota} onChange={(e) => setNota(e.target.value)}
                    placeholder={Number(informe.arqueo.diferencia || 0) ? "Explique la diferencia (obligatorio)" : "Nota (opcional)"} />
                  <button onClick={() => paso("revisar", { nota }, "Turno revisado: pasa a contabilidad.")}>Dar por revisado</button>
                </>
              )}
              {t.estado === "REV" && (
                <button onClick={() => paso("recibir", {}, "Turno recibido por contabilidad.")}>Recibir en contabilidad</button>
              )}
            </>
          }
        />
      )}
    </section>
  );
}
