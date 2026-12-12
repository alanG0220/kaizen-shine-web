import { useEffect, useRef, useState } from "react";
import { api, descargar } from "./api";
import { SaldosIniciales } from "./Contabilidad";
import { ConciliacionDeclaraciones } from "./Impuestos";
import "./estilos/administracion.css";

/**
 * Módulo de Administración: un solo lugar para el administrador (y Kaizen) con todas las configuraciones
 * y las cargas masivas: terceros, artículos, recetas, saldos, carta, tablas tributarias y novedades normativas.
 */
const SECCIONES = [
  ["declaraciones", "Declaraciones (control)"],
  ["cargas", "Cargas masivas"],
  ["tablas", "Tablas tributarias"],
  ["novedades", "Reformas y novedades"],
  ["config", "Configuraciones"],
];

export default function Administracion({ empresa, yo, ir }) {
  const [vista, setVista] = useState("cargas");
  const [mensaje, setMensaje] = useState(null);
  return (
    <section className="administracion">
      <h2>Administración</h2>
      <p className="sub">Configuraciones y cargas masivas de {empresa?.razon_social || "la plataforma"}. Solo administradores, contadores y Kaizen.</p>
      <div className="subtabs">
        {SECCIONES.map(([id, n]) => (
          <button key={id} className={vista === id ? "tab activa" : "tab"} onClick={() => (setVista(id), setMensaje(null))}>{n}</button>
        ))}
      </div>
      {mensaje && <p className={mensaje.error ? "error" : "ok"}>{mensaje.texto}</p>}
      {vista === "declaraciones" && <ConciliacionDeclaraciones empresa={empresa} />}
      {vista === "cargas" && <Cargas empresa={empresa} yo={yo} ir={ir} setMensaje={setMensaje} />}
      {vista === "tablas" && <Tablas setMensaje={setMensaje} />}
      {vista === "novedades" && <Novedades yo={yo} setMensaje={setMensaje} />}
      {vista === "config" && <Configuraciones empresa={empresa} yo={yo} ir={ir} />}
    </section>
  );
}

// --------------------------------------------------------------------------- cargas masivas
const CARGAS = [
  { id: "terceros", titulo: "Terceros (clientes, proveedores, empleados)", ruta: "/api/terceros/importar/",
    plantilla: ["/api/terceros/importar/", "plantilla-terceros-kaizen.xlsx"], previa: true, global: true,
    ayuda: "Catálogo único para todas las empresas. Si el NIT ya existe solo se completan los datos que le falten; el DV se calcula." },
  { id: "articulos", titulo: "Artículos y materias primas", ruta: "/api/inventario/importar-materias-primas/", modulo: "COST",
    ayuda: "Hoja MATERIAS PRIMAS del formato de recetas: código, nombre, unidad, costo." },
  { id: "recetas", titulo: "Recetas (una hoja por receta)", ruta: "/api/inventario/importar-recetas/", modulo: "COST",
    ayuda: "BASE INGREDIENTES + una hoja por plato o subreceta." },
  { id: "saldos-inv", titulo: "Saldos iniciales de inventario (World Office)", ruta: "/api/inventario/importar-saldos-wo/", modulo: "COST", previa: true,
    ayuda: "Informe «Saldo de productos y valoración de inventarios» de World Office." },
  { id: "carta", titulo: "Carta del punto de venta", ruta: "/api/pos/config/carta/importar/", modulo: "POS",
    plantilla: ["/api/pos/config/carta/plantilla/", "plantilla-carta-kaizen.xlsx"],
    ayuda: "Productos, precios por lista (mesa, para llevar…) e impuesto por canal." },
];

function Cargas({ empresa, yo, ir, setMensaje }) {
  const [abierta, setAbierta] = useState(null);
  const [buscar, setBuscar] = useState("");
  const modulos = empresa?.modulos || [];
  const coincide = (c) => !buscar.trim() || `${c.titulo} ${c.ayuda || ""}`.toLowerCase().includes(buscar.trim().toLowerCase());
  const visibles = CARGAS.filter((c) => (c.global ? true : empresa && modulos.includes(c.modulo)));
  return (
    <>
      <div className="lista-cargas">
        <input className="buscar-carga" type="search" placeholder="Buscar carga (terceros, recetas, saldos…)" value={buscar}
          onChange={(e) => setBuscar(e.target.value)} />
        {[...visibles.map((c) => ({ id: c.id, titulo: c.titulo, ayuda: c.ayuda })),
          ...(empresa && modulos.includes("CONT") ? [{ id: "saldos", titulo: "Saldos iniciales y arranque de la contabilidad",
            ayuda: "Migración desde World Office, plan de cuentas y saldos iniciales." }] : [])].filter(coincide).map((c) => (
          <div key={c.id} className={abierta === c.id ? "fila-carga abierta" : "fila-carga"}>
            <button type="button" className="titulo-carga" onClick={() => setAbierta(abierta === c.id ? null : c.id)} aria-expanded={abierta === c.id}>
              <span><b>{c.titulo}</b>{c.ayuda && <small>{c.ayuda}</small>}</span><span className="flecha">{abierta === c.id ? "▴" : "▾"}</span>
            </button>
            {abierta === c.id && (
              <div className="cuerpo-carga">
                {c.id === "saldos" ? <SaldosIniciales setMensaje={setMensaje} />
                  : <Carga carga={visibles.find((x) => x.id === c.id)} yo={yo} setMensaje={setMensaje} />}
              </div>
            )}
          </div>
        ))}
      </div>
      <p className="sub">
        Importación de ingresos: <button className="enlace" onClick={() => ir("contabilidad", "ventas-pos")}>Contabilidad › Importación de ingresos</button>.
        {" "}Activos fijos: <button className="enlace" onClick={() => ir("contabilidad", "activos")}>Contabilidad › Activos fijos</button>.
      </p>
    </>
  );
}

function Carga({ carga, yo, setMensaje }) {
  const [archivo, setArchivo] = useState(null);
  const [actualizar, setActualizar] = useState(false);
  const [resultado, setResultado] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  const campo = useRef(null);

  async function subir(registrar) {
    // El campo puede mostrar un archivo que el estado perdió (p. ej., al cambiar de empresa): se toma del campo
    const elegido = archivo || campo.current?.files?.[0];
    if (!elegido) return setMensaje({ error: true, texto: "Elija el archivo de Excel." });
    const f = new FormData();
    f.append("archivo", elegido);
    if (registrar) f.append("registrar", "1");
    if (actualizar) f.append("actualizar", "1");
    setOcupado(true);
    try {
      const r = await api(carga.ruta, { method: "POST", body: f, sinEmpresa: carga.global });
      setResultado({ ...r, registrado: registrar || !carga.previa });
      const errores = r.errores?.length || 0;
      setMensaje({ error: errores > 0, texto: errores ? `${errores} filas con errores: revíselas y vuelva a subir.`
        : registrar || !carga.previa ? `${carga.titulo}: cargado.` : "Vista previa lista: revise y confirme." });
    } catch (e) {
      setMensaje({ error: true, texto: e.message });
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="tarjeta">
      <h3>{carga.titulo}</h3>
      <p className="sub">{carga.ayuda}</p>
      {carga.plantilla && (
        <button className="enlace" onClick={() => descargar(...carga.plantilla).catch((e) => setMensaje({ error: true, texto: e.message }))}>
          Descargar plantilla
        </button>
      )}
      <input ref={campo} type="file" accept=".xlsx,.xlsm" onClick={(e) => { e.target.value = ""; }}
        onChange={(e) => (setArchivo(e.target.files[0]), setResultado(null))} />
      {carga.id === "terceros" && yo.plataforma && (
        <label><input type="checkbox" checked={actualizar} onChange={(e) => setActualizar(e.target.checked)} /> Reemplazar datos de terceros existentes</label>
      )}
      <div className="acciones">
        {carga.previa ? (
          <>
            <button className="secundario" disabled={ocupado} onClick={() => subir(false)}>Vista previa</button>
            <button disabled={ocupado || !resultado || resultado.registrado || resultado.errores?.length > 0} onClick={() => subir(true)}>Cargar</button>
          </>
        ) : (
          <button disabled={ocupado} onClick={() => subir(true)}>Cargar</button>
        )}
      </div>
      {resultado && <ResumenCarga r={resultado} />}
    </div>
  );
}

/** Muestra cualquier resultado de importador: listas como conteo (con detalle plegable) y números tal cual. */
function ResumenCarga({ r }) {
  const filas = Object.entries(r).filter(([k]) => k !== "registrado");
  return (
    <ul className="resumen-carga">
      {filas.map(([k, v]) => {
        const nombre = k.replaceAll("_", " ");
        if (Array.isArray(v)) {
          if (!v.length) return null;
          return (
            <li key={k} className={k === "errores" ? "error" : ""}>
              <details open={k === "errores"}>
                <summary>{nombre}: {v.length}</summary>
                <ul>{v.slice(0, 200).map((x, i) => <li key={i}>{typeof x === "string" ? x : JSON.stringify(x)}</li>)}</ul>
              </details>
            </li>
          );
        }
        if (v === null || typeof v === "object") return null;
        return <li key={k}>{nombre}: {String(v)}</li>;
      })}
    </ul>
  );
}

// --------------------------------------------------------------------------- tablas tributarias
function Tablas({ setMensaje }) {
  const [d, setD] = useState(null);
  const [abierta, setAbierta] = useState(null);
  const cargar = () => api("/api/tributario/tablas/", { sinEmpresa: true }).then(setD).catch((e) => setMensaje({ error: true, texto: e.message }));
  useEffect(() => { cargar(); }, []);
  if (!d) return <p>Cargando…</p>;
  if (abierta) return <Tabla id={abierta} edita={d.edita} cerrar={() => (setAbierta(null), cargar())} setMensaje={setMensaje} />;
  return (
    <>
      {!d.edita && <p className="sub">Las tablas son de todas las empresas: las valida y cambia Kaizen con el contador. Aquí puede consultarlas.</p>}
      <table>
        <thead><tr><th>Tabla</th><th>Alcance</th><th>Vigencia</th><th>UVT</th><th>Estado</th><th /></tr></thead>
        <tbody>
          {d.tablas.map((t) => (
            <tr key={t.id}>
              <td>{t.nombre}<br /><small>{t.norma}</small></td>
              <td>{t.alcance_nombre}{t.municipio && ` · ${t.municipio}`}</td>
              <td>{t.vigente_desde}{t.vigente_hasta ? ` a ${t.vigente_hasta}` : " en adelante"}</td>
              <td>{t.uvt ? Number(t.uvt).toLocaleString("es-CO") : "—"}</td>
              <td className={t.estado === "VAL" ? "ok" : "error"}>{t.estado_nombre}{t.validada_por && <small><br />{t.validada_por}</small>}</td>
              <td><button className="enlace" onClick={() => setAbierta(t.id)}>Ver</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function Tabla({ id, edita, cerrar, setMensaje }) {
  const [t, setT] = useState(null);
  const [version, setVersion] = useState(null);
  const ruta = `/api/tributario/tablas/${id}/`;
  const cargar = () => api(ruta, { sinEmpresa: true }).then(setT).catch((e) => setMensaje({ error: true, texto: e.message }));
  useEffect(() => { cargar(); }, [id]);
  if (!t) return <p>Cargando…</p>;
  const borrador = edita && t.estado === "BOR";

  async function cambiar(tipo, fila, campo, valor) {
    try {
      await api(`${ruta}${tipo}/${fila}/`, { method: "PATCH", sinEmpresa: true, body: JSON.stringify({ [campo]: valor }) });
      cargar();
    } catch (e) { setMensaje({ error: true, texto: e.message }); }
  }
  async function accion(fn, ok) {
    try { await fn(); setMensaje({ texto: ok }); cargar(); } catch (e) { setMensaje({ error: true, texto: e.message }); }
  }
  const celda = (tipo, fila, campo) => borrador
    ? <input className="num" defaultValue={fila[campo]} onBlur={(e) => e.target.value !== String(fila[campo]) && cambiar(tipo, fila.id, campo, e.target.value)} />
    : fila[campo];

  return (
    <>
      <button className="enlace" onClick={cerrar}>← Tablas</button>
      <h3>{t.nombre} <small className={t.estado === "VAL" ? "ok" : "error"}>{t.estado_nombre}</small></h3>
      <p className="sub">{t.norma} · desde {t.vigente_desde}{t.uvt && ` · UVT ${Number(t.uvt).toLocaleString("es-CO")}`}</p>
      {edita && (
        <div className="acciones">
          {t.estado === "BOR" && (
            <button onClick={() => window.confirm("¿Validar la tabla? Desde ese momento se usará para calcular retenciones e impuestos y no se podrá editar.")
              && accion(() => api(`${ruta}validar/`, { method: "POST", sinEmpresa: true }), "Tabla validada.")}>Validar con el contador</button>
          )}
          <button className="secundario" onClick={() => setVersion({ vigente_desde: "", norma: "", uvt: t.uvt || "" })}>Nueva versión (reforma o nueva UVT)</button>
        </div>
      )}
      {version && (
        <div className="tarjeta">
          <label>Rige desde <input type="date" value={version.vigente_desde} onChange={(e) => setVersion({ ...version, vigente_desde: e.target.value })} /></label>
          <label>Norma <input value={version.norma} onChange={(e) => setVersion({ ...version, norma: e.target.value })} /></label>
          <label>UVT <input className="num" value={version.uvt} onChange={(e) => setVersion({ ...version, uvt: e.target.value })} /></label>
          <button onClick={async () => {
            try {
              const n = await enviarSin(`${ruta}nueva-version/`, version);
              setVersion(null);
              setMensaje({ texto: `Nueva versión creada en borrador (${n.nombre}). Ajuste las tarifas y valídela.` });
              cerrar();
            } catch (e) { setMensaje({ error: true, texto: e.message }); }
          }}>Crear</button>
          <button className="secundario" onClick={() => setVersion(null)}>Cancelar</button>
        </div>
      )}
      {t.estado === "VAL" && edita && <p className="sub">Validada: para cambiar tarifas cree una nueva versión.</p>}

      <h4>IVA e impoconsumo</h4>
      <table>
        <thead><tr><th>Impuesto</th><th>Tarifa %</th><th>Nombre</th><th>Norma</th>{borrador && <th />}</tr></thead>
        <tbody>
          {t.impuestos.map((x) => (
            <tr key={x.id}>
              <td>{x.impuesto}</td><td>{celda("impuesto", x, "tarifa")}</td><td>{x.nombre}</td><td>{x.norma}</td>
              {borrador && <td><button className="enlace" onClick={() => accion(() => api(`${ruta}impuesto/${x.id}/`, { method: "DELETE", sinEmpresa: true }), "Tarifa quitada.")}>Quitar</button></td>}
            </tr>
          ))}
        </tbody>
      </table>
      {borrador && <NuevaTarifa alGuardar={(d) => accion(() => enviarSin(`${ruta}impuesto/`, d), "Tarifa agregada.")} />}

      <h4>Conceptos de retención</h4>
      <table>
        <thead><tr><th>Código</th><th>Concepto</th><th>Tipo</th><th>Base mín. (UVT)</th><th>Declarante %</th><th>No declarante %</th><th>Cuenta</th></tr></thead>
        <tbody>
          {t.conceptos.map((c) => (
            <tr key={c.id}>
              <td>{c.codigo}</td><td>{c.nombre}</td><td>{c.tipo}</td><td>{celda("concepto", c, "base_minima_uvt")}</td>
              <td>{celda("concepto", c, "tarifa_declarante")}</td><td>{celda("concepto", c, "tarifa_no_declarante")}</td><td>{c.cuenta_puc}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {t.ica.length > 0 && (
        <>
          <h4>ICA</h4>
          <table>
            <thead><tr><th>Actividad</th><th>Descripción</th><th>Tipo</th><th>Tarifa (por mil)</th></tr></thead>
            <tbody>
              {t.ica.map((x) => <tr key={x.id}><td>{x.codigo_actividad}</td><td>{x.descripcion}</td><td>{x.tipo}</td><td>{celda("ica", x, "tarifa_por_mil")}</td></tr>)}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}

const enviarSin = (ruta, datos) => api(ruta, { method: "POST", sinEmpresa: true, body: JSON.stringify(datos) });

function NuevaTarifa({ alGuardar }) {
  const [d, setD] = useState({ impuesto: "IVA", tarifa: "", nombre: "", norma: "" });
  return (
    <div className="fila-form">
      <select value={d.impuesto} onChange={(e) => setD({ ...d, impuesto: e.target.value })}><option>IVA</option><option>INC</option></select>
      <input className="num" placeholder="Tarifa %" value={d.tarifa} onChange={(e) => setD({ ...d, tarifa: e.target.value })} />
      <input placeholder="Nombre" value={d.nombre} onChange={(e) => setD({ ...d, nombre: e.target.value })} />
      <input placeholder="Norma" value={d.norma} onChange={(e) => setD({ ...d, norma: e.target.value })} />
      <button className="secundario" disabled={!d.tarifa} onClick={() => (alGuardar(d), setD({ ...d, tarifa: "", nombre: "", norma: "" }))}>Agregar</button>
    </div>
  );
}

// --------------------------------------------------------------------------- novedades normativas
const ESTADOS_NOVEDAD = { PRO: "Proyecto en trámite", APR: "Aprobada, por entrar en vigencia", VIG: "Vigente", DES: "Archivada o caída" };

function Novedades({ yo, setMensaje }) {
  const [lista, setLista] = useState(null);
  const [form, setForm] = useState(null);
  const cargar = () => api("/api/tributario/novedades/", { sinEmpresa: true }).then(setLista).catch((e) => setMensaje({ error: true, texto: e.message }));
  useEffect(() => { cargar(); }, []);
  if (!lista) return <p>Cargando…</p>;

  async function guardar() {
    try {
      const datos = { ...form, vigencia_desde: form.vigencia_desde || null };
      if (form.id) await api(`/api/tributario/novedades/${form.id}/`, { method: "PATCH", sinEmpresa: true, body: JSON.stringify(datos) });
      else await enviarSin("/api/tributario/novedades/", datos);
      setForm(null);
      setMensaje({ texto: "Novedad guardada: las alarmas se actualizan para todos." });
      cargar();
    } catch (e) { setMensaje({ error: true, texto: e.message }); }
  }
  const campo = (k, etiqueta, props = {}) => (
    <label>{etiqueta} <input value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: e.target.value })} {...props} /></label>
  );

  return (
    <>
      <p className="sub">Reformas, decretos y proyectos que pueden cambiar tarifas. Mientras una novedad no tenga sus tablas actualizadas, sale como alarma arriba de cada pantalla.</p>
      {yo.plataforma && !form && <button onClick={() => setForm({ titulo: "", norma: "", estado: "PRO", impuestos: "", vigencia_desde: "", resumen: "", enlace: "", tablas_actualizadas: false })}>Registrar novedad</button>}
      {form && (
        <div className="tarjeta">
          {campo("titulo", "Título")}
          {campo("norma", "Norma o proyecto")}
          <label>Estado <select value={form.estado} onChange={(e) => setForm({ ...form, estado: e.target.value })}>
            {Object.entries(ESTADOS_NOVEDAD).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select></label>
          {campo("impuestos", "Impuestos que afecta")}
          {campo("vigencia_desde", "Aplicaría desde", { type: "date" })}
          {campo("enlace", "Enlace a la fuente", { type: "url" })}
          <label>Resumen <textarea value={form.resumen} onChange={(e) => setForm({ ...form, resumen: e.target.value })} /></label>
          <label><input type="checkbox" checked={form.tablas_actualizadas} onChange={(e) => setForm({ ...form, tablas_actualizadas: e.target.checked })} /> Las tablas ya reflejan esta norma (apaga la alarma)</label>
          <div className="acciones"><button onClick={guardar}>Guardar</button><button className="secundario" onClick={() => setForm(null)}>Cancelar</button></div>
        </div>
      )}
      <table>
        <thead><tr><th>Novedad</th><th>Estado</th><th>Impuestos</th><th>Desde</th><th>Tablas</th>{yo.plataforma && <th />}</tr></thead>
        <tbody>
          {lista.map((n) => (
            <tr key={n.id}>
              <td><b>{n.titulo}</b><br /><small>{n.norma}</small>{n.enlace && <> · <a href={n.enlace} target="_blank" rel="noreferrer">fuente</a></>}</td>
              <td>{n.estado_nombre}</td><td>{n.impuestos}</td><td>{n.vigencia_desde || "—"}</td>
              <td className={n.tablas_actualizadas ? "ok" : "error"}>{n.tablas_actualizadas ? "Actualizadas" : "Pendiente"}</td>
              {yo.plataforma && <td><button className="enlace" onClick={() => setForm({ ...n, vigencia_desde: n.vigencia_desde || "", enlace: n.enlace || "" })}>Editar</button></td>}
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

// --------------------------------------------------------------------------- accesos a configuraciones existentes
function Configuraciones({ empresa, yo, ir }) {
  const m = empresa?.modulos || [];
  const items = [
    ["CONT", "Plan de cuentas", "Crear auxiliares, activar o inactivar cuentas.", () => ir("contabilidad", "plan")],
    ["CONT", "Formas de cobro y recaudos", "Subcuentas 1305 de tarjetas, Rappi, DiDi y su abono al banco.", () => ir("contabilidad", "recaudos")],
    ["CONT", "Exógena: conceptos y topes", "Reglas cuenta → formato y concepto (nacional y Bogotá) que valida el contador.", () => ir("contabilidad", "exogena")],
    ["CONT", "Conciliación bancaria", "Extractos de los bancos cruzados contra la contabilidad.", () => ir("contabilidad", "conciliacion")],
    ["CONT", "Importación de ingresos", "Reportes de ventas diarias de otros sistemas de punto de venta a la contabilidad.", () => ir("contabilidad", "ventas-pos")],
    ["CONT", "Activos fijos", "Grupos, vidas útiles y depreciación.", () => ir("contabilidad", "activos")],
    ["FACT", "Facturación electrónica", "Emisor, certificado, numeración y cuentas contables de las facturas.", () => ir("fe")],
    ["POS", "Punto de venta", "Carta, listas de precios por canal, impuestos, puntos y cajas.", () => ir("caja")],
    [null, "Responsabilidades y tareas", "Crear, activar o desactivar responsabilidades y obligaciones.", () => ir("tareas")],
    [null, "Seguridad y respaldos", "Usuarios, segundo factor y respaldos nocturnos.", () => ir("seguridad")],
    ...(yo.plataforma || yo.administrador ? [[null, "Empresas, módulos y usuarios", "Crear empresas y activar módulos (uno a uno o en bloque).", () => ir("plataforma")]] : []),
  ].filter(([mod]) => !mod || m.includes(mod) || (mod === "FACT" && m.includes("POS")));
  return (
    <div className="tarjetas-admin">
      {items.map(([, titulo, ayuda, accion]) => (
        <button key={titulo} className="tarjeta boton-modulo" onClick={accion}>
          <b>{titulo}</b>
          <span>{ayuda}</span>
        </button>
      ))}
    </div>
  );
}
