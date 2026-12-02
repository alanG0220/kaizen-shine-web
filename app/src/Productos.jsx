import { useEffect, useState } from "react";
import { api, enviar } from "./api";

/** Catálogo maestro: activar en la empresa los productos que usa, sin crearlos de nuevo. */
export default function Productos({ empresa }) {
  const [datos, setDatos] = useState({ grupos: [], productos: [] });
  const [grupo, setGrupo] = useState("");
  const [buscar, setBuscar] = useState("");
  const [soloActivos, setSoloActivos] = useState(false);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const puedeEditar = empresa.rol === "Administrador" || empresa.rol === "Contador";

  useEffect(() => {
    const q = new URLSearchParams({ ...(grupo && { grupo }), ...(buscar && { buscar }), ...(soloActivos && { solo_activos: "1" }) });
    const t = setTimeout(() => api(`/api/inventario/catalogo/?${q}`).then(setDatos).catch((e) => setError(e.message)), 250);
    return () => clearTimeout(t);
  }, [grupo, buscar, soloActivos, version]);

  async function cambiar(cuerpo) {
    setError("");
    try {
      await enviar("/api/inventario/activar/", cuerpo);
      setVersion((v) => v + 1);
    } catch (e) {
      setError(e.message);
    }
  }

  const activos = datos.productos.filter((p) => p.activo).length;

  return (
    <section className="tarjeta">
      <div className="fila">
        <h2>Productos e insumos · {empresa.razon_social}</h2>
        <small>{activos} activos de {datos.productos.length} mostrados</small>
      </div>
      <p className="sub">
        El catálogo es único para todas las empresas. Aquí solo se activan los que usa esta empresa.
      </p>
      <div className="filtros barra">
        <select value={grupo} onChange={(e) => setGrupo(e.target.value)}>
          <option value="">Todos los grupos</option>
          {datos.grupos.map((g) => (
            <option key={g.id} value={g.id}>{g.nombre}{g.materia_prima ? "" : " (no es materia prima)"}</option>
          ))}
        </select>
        <input placeholder="Buscar: cebolla, tomate, como viene en la factura…" value={buscar} onChange={(e) => setBuscar(e.target.value)} />
        <label className="check"><input type="checkbox" checked={soloActivos} onChange={(e) => setSoloActivos(e.target.checked)} /> Solo activos</label>
        {puedeEditar && grupo && (
          <>
            <button onClick={() => cambiar({ grupos: [Number(grupo)], activo: true })}>Activar grupo</button>
            <button className="secundario" onClick={() => cambiar({ grupos: [Number(grupo)], activo: false })}>Desactivar grupo</button>
          </>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr><th>Activo</th><th>Código</th><th>Producto</th><th>Grupo</th><th>Unidad</th><th>Origen</th></tr>
        </thead>
        <tbody>
          {datos.productos.map((p) => (
            <tr key={p.id}>
              <td>
                <input type="checkbox" checked={p.activo} disabled={!puedeEditar}
                  onChange={() => cambiar({ productos: [p.id], activo: !p.activo })} />
              </td>
              <td>{p.codigo}</td>
              <td>{p.nombre}</td>
              <td>{p.grupo}</td>
              <td>{p.unidad}</td>
              <td><small>{p.global ? "Catálogo Kaizen" : "Propio de la organización"}</small></td>
            </tr>
          ))}
          {datos.productos.length === 0 && <tr><td colSpan={6} className="vacio">Sin resultados.</td></tr>}
        </tbody>
      </table>
    </section>
  );
}
