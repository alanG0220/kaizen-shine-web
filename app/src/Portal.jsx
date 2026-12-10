import { useEffect, useState } from "react";
import { api, descargar } from "./api";
import "./estilos/tareas.css";

const fecha = (v) => (v ? new Date(v.length <= 10 ? `${v}T00:00:00` : v).toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }) : "—");
const corta = (v) => (v ? new Date(`${String(v).slice(0, 10)}T00:00:00`).toLocaleDateString("es-CO", { day: "numeric", month: "short" }) : "—");
const pesos = (v) => (v == null || v === "" ? "—" : Number(v).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 }));
const kb = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

/** Portal del cliente: qué debe entregar, subir soportes, sus impuestos, compromisos e informes, y escribirle a su analista. */
export default function Portal() {
  const [d, setD] = useState(null);
  const [aviso, setAviso] = useState(null);
  const [subiendo, setSubiendo] = useState(null);
  const [informe, setInforme] = useState(null);
  const [texto, setTexto] = useState("");
  const cargar = () => api("/api/portal/").then(setD).catch((e) => setAviso({ error: e.message }));
  useEffect(() => { cargar(); }, []);

  async function subir(e, entrega) {
    const archivos = [...e.target.files];
    e.target.value = "";
    if (!archivos.length) return;
    const fd = new FormData();
    archivos.forEach((a) => fd.append("archivo", a));
    if (entrega) fd.append("entrega", entrega.id);
    else fd.append("descripcion", window.prompt("¿Qué está enviando? (ej.: facturas de compra de la semana)") || "");
    setSubiendo(entrega?.id ?? "otro");
    try {
      await api("/api/portal/soportes/", { method: "POST", body: fd });
      setAviso({ ok: `Recibimos ${archivos.length} archivo(s). Su analista los revisará.` });
      cargar();
    } catch (err) {
      setAviso({ error: err.message });
    } finally {
      setSubiendo(null);
    }
  }
  async function verInforme(periodo) {
    try {
      setInforme(await api(`/api/portal/informes/${periodo}/`));
    } catch (e) {
      setAviso({ error: e.message });
    }
  }
  async function escribir(e) {
    e.preventDefault();
    try {
      await api("/api/portal/mensajes/", { method: "POST", body: JSON.stringify({ texto }) });
      setTexto("");
      setAviso({ ok: "Mensaje enviado a su analista." });
    } catch (err) {
      setAviso({ error: err.message });
    }
  }
  if (!d) return <p className="centro">{aviso?.error || "Cargando…"}</p>;
  const atrasados = d.entregas.filter((x) => x.atrasado);

  return (
    <div className="portal-cliente">
      <h2>{d.cliente}</h2>
      {d.analista && <p className="sub">Su analista: <b>{d.analista.nombre}</b>{d.analista.correo && <> · <a href={`mailto:${d.analista.correo}`}>{d.analista.correo}</a></>}</p>}
      {aviso && <p className={aviso.error ? "error" : "ok"}>{aviso.error || aviso.ok}</p>}

      <section className="tarjeta">
        <h3>📥 Información para enviar {atrasados.length > 0 && <span className="contador alerta-roja">{atrasados.length} atrasada{atrasados.length > 1 ? "s" : ""}</span>}</h3>
        {d.entregas.length === 0 ? <p className="sub">No hay entregas periódicas acordadas.</p> : (
          <table className="tabla-manual">
            <thead><tr><th>Documento</th><th>Periodo</th><th>Estado</th><th /></tr></thead>
            <tbody>
              {d.entregas.map((x) => (
                <tr key={x.id} className={x.atrasado ? "rojo" : ""}>
                  <td>{x.documento} <small className="sub">{x.frecuencia}{x.medio ? ` · ${x.medio}` : ""}</small></td>
                  <td className="sin-salto">{corta(x.desde)} – {corta(x.hasta)}</td>
                  <td>{x.recibido ? "✔ Recibido" : x.soportes ? `Enviado (${x.soportes}), en revisión` : x.atrasado ? <b>Atrasado</b> : "Pendiente"}</td>
                  <td>{!x.recibido && (
                    <label className="boton secundario">{subiendo === x.id ? "Subiendo…" : "Subir archivos"}
                      <input type="file" multiple hidden disabled={subiendo !== null} onChange={(e) => subir(e, x)} />
                    </label>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <label className="boton secundario">{subiendo === "otro" ? "Subiendo…" : "Enviar otros soportes"}
          <input type="file" multiple hidden disabled={subiendo !== null} onChange={(e) => subir(e, null)} />
        </label>
        <p className="ayuda">PDF, imágenes, Excel, XML o ZIP, hasta 20 MB por archivo. Se guardan de forma privada: solo usted y la firma los ven.</p>
        {d.soportes.length > 0 && (
          <details>
            <summary>Archivos enviados ({d.soportes.length})</summary>
            <ul>
              {d.soportes.map((s) => (
                <li key={s.id}>
                  <button type="button" className="enlace" onClick={() => descargar(`/api/portal/soportes/${s.id}/archivo/`, s.nombre).catch((e) => setAviso({ error: e.message }))}>{s.nombre}</button>
                  <small className="sub"> {kb(s.tamano)} · {fecha(s.creado)}{s.revisado ? " · revisado" : ""}</small>
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      <section className="tarjeta">
        <h3>🗓️ Mis impuestos</h3>
        <h4>Próximos vencimientos</h4>
        {d.proximas.length === 0 ? <p className="sub">Nada vence en los próximos 60 días.</p> : (
          <table className="tabla-manual"><tbody>
            {d.proximas.map((t, i) => <tr key={i}><td>{t.obligacion}</td><td>{t.periodo}</td><td><b>{fecha(t.fecha_limite)}</b></td><td className="sub">{t.estado}</td></tr>)}
          </tbody></table>
        )}
        <h4>Presentados recientemente</h4>
        {d.presentadas.length === 0 ? <p className="sub">Sin registros de los últimos meses.</p> : (
          <table className="tabla-manual">
            <thead><tr><th>Obligación</th><th>Periodo</th><th>Estado</th><th>Formulario</th><th>Pagado</th></tr></thead>
            <tbody>
              {d.presentadas.map((t, i) => <tr key={i}><td>{t.obligacion}</td><td>{t.periodo}</td><td>{t.estado}</td><td>{t.numero_formulario || "—"}</td><td>{pesos(t.valor_pagado)}</td></tr>)}
            </tbody>
          </table>
        )}
      </section>

      {d.compromisos.length > 0 && (
        <section className="tarjeta">
          <h3>🤝 Compromisos pendientes</h3>
          <ul>{d.compromisos.map((c, i) => <li key={i} className={c.vencido ? "rojo" : ""}>{c.compromiso}{c.fecha && ` — ${fecha(c.fecha)}`}{c.vencido && <b> Vencido</b>}</li>)}</ul>
        </section>
      )}

      <section className="tarjeta">
        <h3>📊 Informes mensuales</h3>
        {d.informes.length === 0 ? <p className="sub">Aún no hay informes emitidos.</p> : (
          <div className="acciones-manual">{d.informes.map((i) => <button key={i.periodo} type="button" className="secundario" onClick={() => verInforme(i.periodo)}>{i.periodo}</button>)}</div>
        )}
        {informe && (
          <>
            <div className="acciones-manual">
              <button type="button" className="secundario" onClick={() => { const w = window.open("", "_blank"); w.document.write(`<html><body>${informe.html}</body></html>`); w.document.close(); w.print(); }}>Imprimir / PDF</button>
              <button type="button" className="secundario" onClick={() => setInforme(null)}>Cerrar</button>
            </div>
            <div className="vista-informe" dangerouslySetInnerHTML={{ __html: informe.html }} />
          </>
        )}
      </section>

      <section className="tarjeta">
        <h3>✉️ Escribirle a mi analista</h3>
        <form onSubmit={escribir} className="formulario-ficha">
          <textarea rows={3} required value={texto} onChange={(e) => setTexto(e.target.value)} placeholder="Su pregunta o novedad (ej.: contratamos un empleado nuevo desde el 1.º)…" />
          <button>Enviar</button>
        </form>
      </section>
    </div>
  );
}
