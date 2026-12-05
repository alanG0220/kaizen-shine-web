import { useEffect, useState } from "react";
import { api } from "./api";
import "./estilos/cobros.css";

const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });

/** Para el administrador de la organización: cuánto paga, cómo pagar con llave Bre-B o QR, y su historial. */
export default function MiSuscripcion() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [copiado, setCopiado] = useState(false);
  const cargar = () => api("/api/cobros/mios/", { sinEmpresa: true }).then(setD).catch((e) => setError(e.message));
  useEffect(() => { cargar(); }, []);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="centro">Cargando…</p>;
  const reportar = (c) => {
    const ref = window.prompt("¿Cuándo y desde qué cuenta pagó? (opcional)", "Pagué con la llave Bre-B");
    if (ref === null) return;
    api(`/api/cobros/${c.id}/reportar/`, { method: "POST", body: JSON.stringify({ referencia: ref }), sinEmpresa: true }).then(cargar);
  };
  const total = d.proximo.reduce((s, l) => s + Number(l.valor), 0);
  return (
    <section className="cobros mi-suscripcion">
      <h2>Mi suscripción · {d.organizacion}</h2>
      {d.exenta && <p className="aviso-ok">Su organización no tiene cobro de mensualidad.</p>}
      {d.abiertos.map((c) => (
        <div key={c.id} className={`tarjeta pagar ${c.vencido ? "vencido" : ""}`}>
          <h3>Mensualidad {c.periodo}{c.vencido && " · vencida"}</h3>
          <p className="valor">Pague exactamente <b>{pesos(c.valor_total)}</b></p>
          <p className="sub">Los últimos {c.ajuste} pesos identifican su pago: así queda registrado solo, sin enviar soportes. Vence el {c.vence}.</p>
          <div className="medios">
            <div>
              <small>Llave Bre-B</small>
              <b className="llave">{d.pago.llave_breb || "pendiente de configurar"}</b>
              {d.pago.llave_breb && <button className="secundario" onClick={() => navigator.clipboard?.writeText(d.pago.llave_breb).then(() => setCopiado(true))}>{copiado ? "Copiada" : "Copiar llave"}</button>}
              <small>{d.pago.titular}{d.pago.banco && ` · ${d.pago.banco}`}</small>
              <small>Desde la app de su banco o billetera: Transferir › Bre-B › llave.</small>
            </div>
            {d.pago.qr && <img src={d.pago.qr} alt="QR de pago de Kaizen BG" className="qr" />}
          </div>
          {c.estado === "REP" ? <p className="aviso-ok">Reportó el pago: lo confirmamos en cuanto aparezca en el banco.</p>
            : <button onClick={() => reportar(c)}>Ya pagué</button>}
          <details><summary>Detalle</summary>{c.detalle.map((l, i) => <div key={i}><small>{l.empresa} · {l.nombre}: {pesos(l.valor)}</small></div>)}</details>
        </div>
      ))}
      {d.abiertos.length === 0 && !d.exenta && <p className="aviso-ok">Está al día. 👌</p>}
      <div className="tarjeta">
        <h4>Sus módulos hoy · {pesos(total)} al mes</h4>
        {d.proximo.length === 0 ? <p className="sub">No tiene módulos con cobro.</p> :
          <table className="tabla"><tbody>{d.proximo.map((l, i) => <tr key={i}><td>{l.empresa}</td><td>{l.nombre}</td><td className="num">{pesos(l.valor)}</td></tr>)}</tbody></table>}
      </div>
      {d.cobros.length > 0 && (
        <div className="tarjeta"><h4>Historial</h4>
          <table className="tabla"><tbody>{d.cobros.map((c) => (
            <tr key={c.id}><td>{c.periodo}</td><td className="num">{pesos(c.valor_total)}</td><td>{c.estado_nombre}{c.pagado_en && ` el ${c.pagado_en}`}</td></tr>
          ))}</tbody></table></div>
      )}
    </section>
  );
}
