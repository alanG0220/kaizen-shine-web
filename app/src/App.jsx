import { Fragment, useEffect, useRef, useState } from "react";
import { registrarVista, useLatido } from "./actividad";
import { api, entrar, haySesion, salir, setEmpresaActiva } from "./api";
import Productos from "./Productos";
import SincronizarDIAN from "./SincronizarDIAN";
import Productividad from "./Productividad";

const pesos = (v) =>
  Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });

function Login({ alEntrar }) {
  const [usuario, setUsuario] = useState("");
  const [clave, setClave] = useState("");
  const [error, setError] = useState("");
  const [cargando, setCargando] = useState(false);

  async function enviar(e) {
    e.preventDefault();
    setError("");
    setCargando(true);
    try {
      await entrar(usuario, clave);
      alEntrar();
    } catch (err) {
      setError(err.message);
    } finally {
      setCargando(false);
    }
  }

  return (
    <main className="login">
      <form onSubmit={enviar} className="tarjeta">
        <h1>Kaizen Causación</h1>
        <p className="sub">Ingresa con tu usuario de Kaizen</p>
        <label>
          Usuario
          <input value={usuario} onChange={(e) => setUsuario(e.target.value)} autoComplete="username" required />
        </label>
        <label>
          Contraseña
          <input type="password" value={clave} onChange={(e) => setClave(e.target.value)} autoComplete="current-password" required />
        </label>
        {error && <p className="error">{error}</p>}
        <button disabled={cargando}>{cargando ? "Ingresando…" : "Iniciar sesión"}</button>
      </form>
    </main>
  );
}

function Carga({ empresa, alTerminar }) {
  const [zip, setZip] = useState(null);
  const [listado, setListado] = useState(null);
  const [res, setRes] = useState(null);
  const [error, setError] = useState("");
  const [cargando, setCargando] = useState(false);

  async function subir(e) {
    e.preventDefault();
    setError("");
    setRes(null);
    setCargando(true);
    const fd = new FormData();
    if (zip) fd.append("zip", zip);
    if (listado) fd.append("listado", listado);
    try {
      setRes(await api("/api/documentos/cargar/", { method: "POST", body: fd }));
      alTerminar();
    } catch (err) {
      setError(err.message);
    } finally {
      setCargando(false);
    }
  }

  return (
    <form onSubmit={subir} className="tarjeta carga">
      <h2>Cargar archivos (respaldo)</h2>
      <label>
        ZIP con XML de la DIAN
        <input type="file" accept=".zip" onChange={(e) => setZip(e.target.files[0])} />
      </label>
      <label>
        Listado Excel de la DIAN
        <input type="file" accept=".xlsx" onChange={(e) => setListado(e.target.files[0])} />
      </label>
      <button disabled={cargando || (!zip && !listado)}>{cargando ? "Procesando…" : "Cargar"}</button>
      {error && <p className="error">{error}</p>}
      {res && (
        <div className="resultado">
          <p>
            Nuevos: <b>{res.nuevos}</b> · Repetidos: <b>{res.repetidos}</b> · Sin XML: <b>{res.pendientes_sin_xml}</b> · XML sin listado: <b>{res.xml_sin_listado}</b>
          </p>
          {[...res.errores, ...res.avisos].length > 0 && (
            <ul>
              {[...res.errores, ...res.avisos].map((a, i) => (
                <li key={i}>{a}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </form>
  );
}

function Modulos({ empresa, catalogo }) {
  const activos = empresa.modulos || [];
  return (
    <section>
      <h2>Módulos de {empresa.razon_social}</h2>
      <p className="ayuda">Kaizen se contrata por módulos. Para activar uno nuevo, comunícate con tu asesor de Kaizen.</p>
      <div className="modulos">
        {catalogo.map((m) => (
          <div key={m.codigo} className={activos.includes(m.codigo) ? "modulo activo" : "modulo"}>
            <b>{m.nombre}</b>
            <span>{activos.includes(m.codigo) ? "Contratado" : "Disponible para contratar"}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

function Documentos({ empresa, version }) {
  const [docs, setDocs] = useState([]);
  const [estado, setEstado] = useState("");
  const [abierto, setAbierto] = useState(null);
  const abiertoDesde = useRef(null);

  function alternar(id) {
    if (abierto) registrarVista(abierto, abiertoDesde.current);
    if (abierto === id) {
      setAbierto(null);
    } else {
      setAbierto(id);
      abiertoDesde.current = Date.now();
    }
  }

  useEffect(() => {
    const q = new URLSearchParams(estado ? { estado } : {});
    api(`/api/documentos/?${q}`).then((r) => setDocs(r.results)).catch(() => setDocs([]));
  }, [empresa.id, estado, version]);

  return (
    <section className="tarjeta">
      <div className="fila">
        <h2>Documentos</h2>
        <select value={estado} onChange={(e) => setEstado(e.target.value)}>
          <option value="">Todos los estados</option>
          <option value="IMP">Importado</option>
          <option value="PEN">Pendiente</option>
          <option value="PRO">Propuesto</option>
          <option value="APR">Aprobado</option>
          <option value="EXP">Exportado</option>
        </select>
      </div>
      <table>
        <thead>
          <tr>
            <th>Fecha</th><th>Documento</th><th>Proveedor</th><th className="num">IVA</th><th className="num">Total</th><th>Estado</th>
          </tr>
        </thead>
        <tbody>
          {docs.map((d) => (
            <Fragment key={d.id}>
              <tr onClick={() => alternar(d.id)} className="clic">
                <td>{d.fecha || "—"}</td>
                <td>{d.prefijo}{d.numero}</td>
                <td>{d.tercero_nombre}<br /><small>{d.tercero_nit}</small></td>
                <td className="num">{pesos(d.iva)}</td>
                <td className="num">{pesos(d.total)}</td>
                <td><span className={`estado e-${d.estado}`}>{d.estado_nombre}</span>{d.motivo_pendiente && <small> · {d.motivo_pendiente}</small>}</td>
              </tr>
              {abierto === d.id && (
                <tr className="detalle">
                  <td colSpan={6}>
                    {d.lineas.length === 0 ? "Sin líneas (falta XML)" : d.lineas.map((l) => (
                      <div key={l.orden}>{l.orden}. {l.descripcion} — {Number(l.cantidad)} × base {pesos(l.base)} · IVA {pesos(l.iva)}</div>
                    ))}
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
          {docs.length === 0 && (
            <tr><td colSpan={6} className="vacio">No hay documentos todavía.</td></tr>
          )}
        </tbody>
      </table>
    </section>
  );
}

export default function App() {
  const [sesion, setSesion] = useState(haySesion());
  const [yo, setYo] = useState(null);
  const [empresaId, setEmpresaId] = useState("");
  const [version, setVersion] = useState(0);
  const [vista, setVista] = useState("documentos");
  useLatido(sesion);

  useEffect(() => {
    if (!sesion) return;
    api("/api/yo/", { sinEmpresa: true })
      .then((r) => {
        setYo(r);
        if (r.empresas.length) setEmpresaId(String(r.empresas[0].id));
      })
      .catch(() => { salir(); setSesion(false); });
  }, [sesion]);

  if (!sesion) return <Login alEntrar={() => setSesion(true)} />;
  if (!yo) return <p className="centro">Cargando…</p>;
  const empresa = yo.empresas.find((e) => String(e.id) === empresaId);
  setEmpresaActiva(empresa?.id);
  // Venta por módulos: solo se muestra lo que la empresa tiene contratado.
  const modulos = empresa?.modulos || [];
  const pestanas = [
    { id: "documentos", nombre: "Documentos", modulo: "CONT" },
    { id: "productos", nombre: "Productos", modulo: "COST" },
    ...(!yo.cliente ? [{ id: "productividad", nombre: "Productividad" }] : []),
    { id: "modulos", nombre: "Módulos" },
  ].filter((p) => !p.modulo || modulos.includes(p.modulo));
  const vistaActual = pestanas.some((p) => p.id === vista) ? vista : pestanas[0].id;

  return (
    <>
      <header>
        <b>Kaizen Causación</b>
        {yo.organizacion && <small>{yo.organizacion}</small>}
        {yo.selector ? (
          <select value={empresaId} onChange={(e) => setEmpresaId(e.target.value)}>
            {yo.empresas.map((e) => (
              <option key={e.id} value={e.id}>{e.es_plantilla ? "📋 Plantilla: " : ""}{e.razon_social} · {e.programa_contable === "WO" ? "World Office" : "SIIGO"}</option>
            ))}
          </select>
        ) : (
          <b className="empresa-fija">{empresa?.razon_social}</b>
        )}
        <nav>
          {pestanas.map((p) => (
            <button key={p.id} className={vistaActual === p.id ? "tab activa" : "tab"} onClick={() => setVista(p.id)}>{p.nombre}</button>
          ))}
        </nav>
        <span className="usuario">{yo.nombre}{empresa?.rol && ` · ${empresa.rol}`}</span>
        <button className="secundario" onClick={async () => { await salir(); setSesion(false); setYo(null); }}>Salir</button>
      </header>
      <main>
        {!empresa ? (
          <p className="centro">No tienes empresas asignadas. Pide acceso al administrador.</p>
        ) : vistaActual === "modulos" ? (
          <Modulos empresa={empresa} catalogo={yo.catalogo_modulos} />
        ) : vistaActual === "productividad" ? (
          <Productividad key={empresa.id} empresa={empresa} />
        ) : vistaActual === "productos" ? (
          <Productos key={empresa.id} empresa={empresa} />
        ) : (
          <>
            <SincronizarDIAN key={`s${empresa.id}`} alTerminar={() => setVersion((v) => v + 1)} />
            <Carga key={`c${empresa.id}`} empresa={empresa} alTerminar={() => setVersion((v) => v + 1)} />
            <Documentos key={`d${empresa.id}`} empresa={empresa} version={version} />
          </>
        )}
      </main>
    </>
  );
}
