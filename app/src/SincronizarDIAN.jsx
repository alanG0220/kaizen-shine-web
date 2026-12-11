import { useEffect, useState } from "react";
import { api, enviar } from "./api";

const fechaLocal = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Trae el listado de recibidos con el enlace del token de la DIAN. El token no se guarda en ningún lado. */
export default function SincronizarDIAN({ alTerminar }) {
  const hoy = new Date();
  const [token, setToken] = useState("");
  const [desde, setDesde] = useState(fechaLocal(new Date(hoy.getFullYear(), hoy.getMonth(), 1)));
  const [hasta, setHasta] = useState(fechaLocal(hoy));
  const [lista, setLista] = useState([]);
  const [error, setError] = useState("");
  const enCurso = lista.some((s) => s.estado === "PEN" || s.estado === "EJE");

  const cargar = () => api("/api/dian/sincronizar/").then(setLista).catch(() => {});
  useEffect(() => { cargar(); }, []);
  useEffect(() => {
    if (!enCurso) return;
    const id = setInterval(async () => {
      const l = await api("/api/dian/sincronizar/").catch(() => null);
      if (l) {
        setLista(l);
        if (!l.some((s) => s.estado === "PEN" || s.estado === "EJE")) alTerminar();
      }
    }, 3000);
    return () => clearInterval(id);
  }, [enCurso]);

  async function sincronizar(e) {
    e.preventDefault();
    setError("");
    try {
      await enviar("/api/dian/sincronizar/", { token, desde, hasta });
      setToken(""); // se borra de la pantalla de inmediato
      cargar();
      alTerminar();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <section className="tarjeta">
      <h2>Sincronizar con la DIAN</h2>
      <p className="sub">Pegue el <b>enlace completo</b> del correo de la DIAN (https://catalogo-vpfe.dian.gov.co/User/AuthToken…) de esta empresa.
        Kaizen trae el listado de facturas recibidas: los gastos y servicios se causan con él; las compras de inventario
        piden el XML (súbalo en ZIP abajo). El enlace se usa solo en esta sincronización y no se guarda.</p>
      <form onSubmit={sincronizar} className="sinc">
        <label>Enlace del token DIAN<input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} required /></label>
        <label>Desde<input type="date" value={desde} max={hasta} onChange={(e) => setDesde(e.target.value)} /></label>
        <label>Hasta<input type="date" value={hasta} min={desde} onChange={(e) => setHasta(e.target.value)} /></label>
        <button disabled={enCurso || !token}>{enCurso ? "Sincronizando…" : "Sincronizar"}</button>
      </form>
      {error && <p className="error">{error}</p>}
      {lista.length > 0 && (
        <table>
          <thead><tr><th>Periodo</th><th>Estado</th><th className="num">En la DIAN</th><th className="num">Nuevos</th><th className="num">Sin XML</th><th>Por</th></tr></thead>
          <tbody>
            {lista.map((s) => (
              <tr key={s.id}>
                <td>{s.desde} a {s.hasta}</td>
                <td>
                  <span className={`estado ${s.estado === "OK" ? "e-APR" : s.estado === "ERR" ? "e-PEN" : ""}`}>{s.estado_nombre}</span>
                  {s.estado === "EJE" && <small> {s.procesados}/{s.listados}</small>}
                  {s.mensaje && <><br /><small>{s.mensaje}</small></>}
                </td>
                <td className="num">{s.listados}</td>
                <td className="num">{s.nuevos}</td>
                <td className="num">{s.pendientes_sin_xml}</td>
                <td><small>{s.usuario}</small></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
