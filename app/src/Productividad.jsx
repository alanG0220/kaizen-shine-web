import { useEffect, useState } from "react";
import { api } from "./api";

// Fecha local (no UTC), para que en Colombia de noche no salte al día siguiente
const fechaLocal = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const hoy = () => fechaLocal(new Date());
const haceDias = (n) => fechaLocal(new Date(Date.now() - n * 864e5));
const minSeg = (s) => (s == null ? "—" : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`);

export default function Productividad({ empresa }) {
  const [desde, setDesde] = useState(haceDias(6));
  const [hasta, setHasta] = useState(hoy());
  const [datos, setDatos] = useState(null);
  const [soloEmpresa, setSoloEmpresa] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setError("");
    api(`/api/actividad/productividad/?desde=${desde}&hasta=${hasta}`, { sinEmpresa: !soloEmpresa })
      .then(setDatos)
      .catch((e) => setError(e.message));
  }, [desde, hasta, soloEmpresa]);

  return (
    <section className="tarjeta">
      <div className="fila">
        <h2>Productividad del equipo</h2>
        <div className="filtros">
          <label className="check"><input type="checkbox" checked={soloEmpresa} onChange={(e) => setSoloEmpresa(e.target.checked)} /> Solo {empresa.razon_social}</label>
          <label>Desde <input type="date" value={desde} max={hasta} onChange={(e) => setDesde(e.target.value)} /></label>
          <label>Hasta <input type="date" value={hasta} min={desde} max={hoy()} onChange={(e) => setHasta(e.target.value)} /></label>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      {datos && (
        <>
          <p className="sub">
            Tiempo activo = pestaña visible con uso de mouse o teclado en los últimos 2 minutos.
            Meta: menos de {minSeg(datos.meta_seg_por_documento)} min por documento.
          </p>
          <table>
            <thead>
              <tr>
                <th>Usuario</th>
                <th className="num">Días</th>
                <th className="num">Horas conectado</th>
                <th className="num">Horas activo</th>
                <th className="num">% activo</th>
                <th className="num">Docs cargados</th>
                <th className="num">Docs trabajados</th>
                <th className="num">Aprobados</th>
                <th className="num">Docs / hora activa</th>
                <th className="num">Tiempo prom. / doc</th>
              </tr>
            </thead>
            <tbody>
              {datos.usuarios.map((u) => (
                <tr key={u.usuario_id}>
                  <td>{u.nombre}<br /><small>{u.usuario}</small></td>
                  <td className="num">{u.dias_conectado}</td>
                  <td className="num">{u.horas_conectado.toFixed(1)}</td>
                  <td className="num">{u.horas_activo.toFixed(1)}</td>
                  <td className="num"><span className={u.porcentaje_activo < 50 ? "alerta" : ""}>{u.porcentaje_activo}%</span></td>
                  <td className="num">{u.documentos_cargados}</td>
                  <td className="num">{u.documentos_trabajados}</td>
                  <td className="num">{u.aprobados}</td>
                  <td className="num">{u.documentos_por_hora_activa}</td>
                  <td className="num">
                    {u.seg_promedio_por_documento == null ? "—" : (
                      <span className={`estado ${u.cumple_meta ? "e-APR" : "e-PEN"}`}>{minSeg(u.seg_promedio_por_documento)}</span>
                    )}
                  </td>
                </tr>
              ))}
              {datos.usuarios.length === 0 && (
                <tr><td colSpan={10} className="vacio">Sin actividad en este periodo.</td></tr>
              )}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
