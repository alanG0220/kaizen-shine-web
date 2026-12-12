import { useEffect, useState } from "react";
import { useLatido } from "./actividad";
import { api, entrar, haySesion, salir, setEmpresaActiva } from "./api";
import Bandeja from "./Bandeja";
import Nomina from "./Nomina";
import Plataforma from "./Plataforma";
import Productos from "./Productos";
import SincronizarDIAN from "./SincronizarDIAN";
import Productividad from "./Productividad";
import Caja from "./Caja";
import FacturacionElectronica from "./FacturacionElectronica";
import Contabilidad from "./Contabilidad";
import Administracion from "./Administracion";
import CRM from "./CRM";
import Tablero from "./Tablero";
import Cobros from "./Cobros";
import Cocina from "./Cocina";
import MiSuscripcion from "./MiSuscripcion";
import AlarmasTributarias from "./AlarmasTributarias";
import Seguridad, { ActivarSegundoFactor, VerificarSegundoFactor } from "./Seguridad";
import Produccion from "./Produccion";
import AuditoriaCaja from "./InformeCaja";
import Tareas from "./Tareas";
import Portal from "./Portal";
import Reportes from "./Reportes";

const pesos = (v) =>
  Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });

function Login({ alEntrar }) {
  const [usuario, setUsuario] = useState("");
  const [clave, setClave] = useState("");
  const [error, setError] = useState("");
  const [cargando, setCargando] = useState(false);
  const [paso, setPaso] = useState(null); // {segundo_factor, desafio} cuando la contraseña pide el código

  async function enviar(e) {
    e.preventDefault();
    setError("");
    setCargando(true);
    try {
      const r = await entrar(usuario, clave);
      if (r.segundo_factor) setPaso(r);
      else alEntrar();
    } catch (err) {
      setError(err.message);
    } finally {
      setCargando(false);
    }
  }

  if (paso)
    return (
      <main className="login">
        <div className="tarjeta">
          <div className="login-logo"><img src="/logo-kaizen-3d.webp" alt="Kaizen BG S.A.S." width="1122" height="679" /></div>
          {paso.segundo_factor === "verificar" ? (
            <VerificarSegundoFactor desafio={paso.desafio} alEntrar={() => alEntrar()} volver={() => (setPaso(null), setClave(""))} />
          ) : (
            <>
              <p className="aviso-ok">Por seguridad, su cuenta debe usar un segundo factor antes de entrar.</p>
              <ActivarSegundoFactor desafio={paso.desafio} alTerminar={() => alEntrar()} />
            </>
          )}
        </div>
      </main>
    );

  return (
    <main className="login">
      <form onSubmit={enviar} className="tarjeta">
        <div className="login-logo"><img src="/logo-kaizen-3d.webp" alt="Kaizen BG S.A.S." width="1122" height="679" /></div>
        <h1>Plataforma Kaizen</h1>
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

/** Pantallas de cada módulo. La facturación electrónica también se usa desde el POS. */
const PANTALLAS_MODULO = {
  CONT: ["documentos", "contabilidad"],
  FACT: ["fe"],
  POS: ["caja", "cocina", "auditoria-caja", "fe"],
  NOM: ["nomina"],
  COST: ["productos", "produccion"],
};

/** Módulos de la empresa: cada módulo contratado es un botón que lleva a sus pantallas. */
function Modulos({ empresa, catalogo, pestanas, ir }) {
  const activos = empresa.modulos || [];
  const disponibles = (codigo) => (PANTALLAS_MODULO[codigo] || [])
    .filter((id) => !(codigo === "POS" && id === "fe" && activos.includes("FACT")))
    .map((id) => pestanas.find((p) => p.id === id)).filter(Boolean);
  return (
    <section>
      <h2>Módulos de {empresa.razon_social}</h2>
      <p className="ayuda">Toca un módulo para entrar. Kaizen se contrata por módulos: para activar uno nuevo, comunícate con tu asesor de Kaizen.</p>
      <div className="modulos">
        {catalogo.map((m) => {
          const contratado = activos.includes(m.codigo);
          const destinos = contratado ? disponibles(m.codigo) : [];
          return contratado && destinos.length ? (
            <div key={m.codigo} className="modulo activo">
              <button type="button" className="modulo-entrar" onClick={() => ir(destinos[0].id)}>
                <b>{m.nombre}</b>
                <span>Contratado · Entrar →</span>
              </button>
              {destinos.length > 1 && (
                <div className="modulo-pantallas">
                  {destinos.map((d) => <button key={d.id} type="button" className="enlace" onClick={() => ir(d.id)}>{d.nombre}</button>)}
                </div>
              )}
            </div>
          ) : (
            <div key={m.codigo} className={contratado ? "modulo activo" : "modulo"}>
              <b>{m.nombre}</b>
              <span>{contratado ? "Contratado (sin pantallas para tu rol)" : "Disponible para contratar"}</span>
            </div>
          );
        })}
      </div>
    </section>
  );
}

export default function App() {
  const [sesion, setSesion] = useState(haySesion());
  const [yo, setYo] = useState(null);
  const [empresaId, setEmpresaId] = useState("");
  const [version, setVersion] = useState(0);
  const [vista, setVista] = useState("inicio");
  const [subvista, setSubvista] = useState(null); // pantalla interna al llegar desde Administración
  const [recargaYo, setRecargaYo] = useState(0);
  useLatido(sesion);

  useEffect(() => {
    if (!sesion) return;
    api("/api/yo/", { sinEmpresa: true })
      .then((r) => {
        setYo(r);
        // Sin empresas todavía: el administrador arranca en «Empresas y usuarios»
        if (!r.empresas.length && (r.plataforma || r.administrador)) setVista("plataforma");
        setEmpresaId((actual) => (r.empresas.some((e) => String(e.id) === actual) ? actual : r.empresas.length ? String(r.empresas[0].id) : ""));
      })
      .catch(() => { salir(); setSesion(false); });
  }, [sesion, recargaYo]);

  if (!sesion) return <Login alEntrar={() => setSesion(true)} />;
  if (!yo) return <p className="centro">Cargando…</p>;
  const empresa = yo.empresas.find((e) => String(e.id) === empresaId);
  setEmpresaActiva(empresa?.id);
  // Venta por módulos: solo se muestra lo que la empresa tiene contratado.
  const modulos = empresa?.modulos || [];
  const pestanas = [
    ...(yo.cliente ? [{ id: "portal", nombre: "Mi portal" }] : []),
    ...(empresa ? [{ id: "inicio", nombre: "Inicio" }] : []),
    ...(!yo.cliente ? [{ id: "tareas", nombre: "Tareas" }] : []),
    { id: "documentos", nombre: "Causación automática DIAN", modulo: "CONT" },
    ...(!yo.cliente ? [{ id: "contabilidad", nombre: "Contabilidad", modulo: "CONT" }] : []),
    ...(!yo.cliente && ["Administrador", "Contador", "Auxiliar"].includes(empresa?.rol) ? [{ id: "reportes", nombre: "Reportes" }] : []),
    { id: "productos", nombre: "Productos", modulo: "COST" },
    { id: "produccion", nombre: "Producción", modulo: "COST" },
    { id: "caja", nombre: "Caja", modulo: "POS" },
    { id: "cocina", nombre: "Cocina", modulo: "POS" },
    ...(["Administrador", "Contador", "Auxiliar"].includes(empresa?.rol) && ["FACT", "POS", "CONT"].some((m) => modulos.includes(m))
      ? [{ id: "fe", nombre: "Facturación electrónica" }] : []),
    ...(["Administrador", "Contador"].includes(empresa?.rol)
      ? [{ id: "auditoria-caja", nombre: "Auditoría de caja", modulo: "POS" }] : []),
    ...(!yo.cliente ? [{ id: "nomina", nombre: "Nómina", modulo: "NOM" }] : []),
    ...(!yo.cliente ? [{ id: "productividad", nombre: "Productividad" }] : []),
    { id: "modulos", nombre: "Módulos" },
    ...(yo.plataforma || yo.administrador || ["Administrador", "Contador"].includes(empresa?.rol)
      ? [{ id: "administracion", nombre: "Administración" }] : []),
    ...(yo.plataforma || yo.administrador ? [{ id: "plataforma", nombre: "Empresas y usuarios" }] : []),
    ...(yo.plataforma ? [{ id: "crm", nombre: "CRM" }, { id: "cobros", nombre: "Cobros" }] : []),
    ...(yo.administrador && !yo.plataforma ? [{ id: "suscripcion", nombre: "Mi suscripción" }] : []),
    { id: "seguridad", nombre: "Seguridad" },
  ].filter((p) => !p.modulo || modulos.includes(p.modulo));
  const inicial = yo.cliente && vista === "inicio" ? "portal" : vista;  // el cliente entra a su portal
  const vistaActual = pestanas.some((p) => p.id === inicial) ? inicial : pestanas[0].id;

  return (
    <>
      <header>
        <img src="/logo-kaizen-metal.svg" alt="Kaizen BG S.A.S." className="logo" width="1095" height="650" />
        {yo.organizacion && <small>{yo.organizacion}</small>}
        {yo.selector ? (yo.empresas.length > 0 &&
          <select value={empresaId} onChange={(e) => setEmpresaId(e.target.value)}>
            {yo.empresas.map((e) => (
              <option key={e.id} value={e.id}>{e.es_plantilla ? "📋 Plantilla: " : ""}{e.razon_social} · {{ WO: "World Office", KAI: "Kaizen" }[e.programa_contable] || "SIIGO"}</option>
            ))}
          </select>
        ) : (
          <b className="empresa-fija">{empresa?.razon_social}</b>
        )}
        <nav>
          {pestanas.map((p) => (
            <button key={p.id} className={vistaActual === p.id ? "tab activa" : "tab"} onClick={() => (setSubvista(null), setVista(p.id))}>{p.nombre}</button>
          ))}
        </nav>
        <span className="usuario">{yo.nombre}{empresa?.rol && ` · ${empresa.rol}`}</span>
        <button className="secundario" onClick={async () => { await salir(); setSesion(false); setYo(null); }}>Salir</button>
      </header>
      <main className={["tareas", "crm", "cocina", "portal"].includes(vistaActual) ? "ancho-completo" : ""}>
        <AlarmasTributarias visible={yo.plataforma || yo.administrador || ["Administrador", "Contador"].includes(empresa?.rol)} />
        {vistaActual === "tareas" ? (
          <Tareas />
        ) : vistaActual === "portal" ? (
          <Portal />
        ) : vistaActual === "seguridad" ? (
          <Seguridad empresa={empresa} yo={yo} />
        ) : vistaActual === "plataforma" ? (
          <Plataforma alCambiar={() => setRecargaYo((n) => n + 1)} />
        ) : vistaActual === "crm" ? (
          <CRM />
        ) : vistaActual === "cobros" ? (
          <Cobros />
        ) : vistaActual === "suscripcion" ? (
          <MiSuscripcion />
        ) : vistaActual === "administracion" ? (
          <Administracion key={empresa?.id || "plataforma"} empresa={empresa} yo={yo} ir={(id, sub) => (setSubvista(sub || null), setVista(id))} />
        ) : !empresa ? (
          <p className="centro">No tienes empresas asignadas. Pide acceso al administrador.</p>
        ) : vistaActual === "inicio" ? (
          <Tablero key={empresa.id} empresa={empresa} ir={(id) => (setSubvista(null), setVista(id))} />
        ) : vistaActual === "modulos" ? (
          <Modulos empresa={empresa} catalogo={yo.catalogo_modulos} pestanas={pestanas} ir={setVista} />
        ) : vistaActual === "productividad" ? (
          <Productividad key={empresa.id} empresa={empresa} />
        ) : vistaActual === "produccion" ? (
          <Produccion key={`${empresa.id}-${subvista || ""}`} empresa={empresa} inicial={subvista} />
        ) : vistaActual === "cocina" ? (
          <Cocina key={empresa.id} />
        ) : vistaActual === "caja" ? (
          <Caja key={empresa.id} empresa={empresa} />
        ) : vistaActual === "auditoria-caja" ? (
          <AuditoriaCaja key={empresa.id} empresa={empresa} />
        ) : vistaActual === "reportes" ? (
          <Reportes key={empresa.id} pestanas={pestanas} ir={(id, sub) => (setSubvista(sub || null), setVista(id))} />
        ) : vistaActual === "nomina" ? (
          <Nomina key={`${empresa.id}-${subvista || ""}`} empresa={empresa} inicial={subvista} />
        ) : vistaActual === "fe" ? (
          <FacturacionElectronica key={empresa.id} empresa={empresa} />
        ) : vistaActual === "contabilidad" ? (
          <Contabilidad key={`${empresa.id}-${subvista || ""}`} empresa={empresa} inicial={subvista} />
        ) : vistaActual === "productos" ? (
          <Productos key={empresa.id} empresa={empresa} />
        ) : (
          <>
            <SincronizarDIAN key={`s${empresa.id}`} alTerminar={() => setVersion((v) => v + 1)} />
            <Carga key={`c${empresa.id}`} empresa={empresa} alTerminar={() => setVersion((v) => v + 1)} />
            <Bandeja key={`d${empresa.id}`} empresa={empresa} version={version} />
          </>
        )}
      </main>
    </>
  );
}
