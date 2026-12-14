import { useEffect, useState } from "react";
import { api, descargar } from "./api";
import "./estilos/configuracion.css";

const pesos = (v) => Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const pedir = (ruta, metodo, datos) => api(ruta, { method: metodo, body: datos ? JSON.stringify(datos) : undefined });

// Campos de cada sección. tipo: texto | numero | dinero | bool | hora | fecha | select (opciones: catálogo)
const CUENTA = (nombre, etiqueta, ayuda) => ({ nombre, etiqueta, tipo: "select", opciones: "cuentas", ayuda, oculto: true });
const SECCIONES = [
  {
    id: "sedes", titulo: "Sedes", ayuda: "Cada local o centro de costo de la empresa. Todo punto de venta pertenece a una sede.",
    campos: [
      { nombre: "nombre", etiqueta: "Nombre", tipo: "texto", requerido: true },
      { nombre: "centro_costo", etiqueta: "Centro de costo", tipo: "texto", requerido: true, ayuda: "Código corto, ej. 01 o el del programa contable." },
      { nombre: "municipio", etiqueta: "Municipio (código DANE)", tipo: "texto", ayuda: "Ej. 11001 Bogotá." },
    ],
  },
  {
    id: "bodegas", titulo: "Bodegas", ayuda: "Dónde se guarda el inventario de cada sede. El punto de venta descuenta de su bodega.",
    campos: [
      { nombre: "sede", etiqueta: "Sede", tipo: "select", opciones: "sedes", requerido: true, crear: "sedes" },
      { nombre: "nombre", etiqueta: "Nombre", tipo: "texto", requerido: true },
      { nombre: "codigo_programa", etiqueta: "Código", tipo: "texto", requerido: true, ayuda: "Código corto, ej. 01 o el del programa contable." },
    ],
  },
  {
    id: "puntos", titulo: "Puntos de venta", ayuda: "Cada caja o local: cómo factura, su resolución DIAN, horario, propina, domicilios y cuentas contables.",
    campos: [
      { nombre: "nombre", etiqueta: "Nombre", tipo: "texto", requerido: true },
      { nombre: "sede", etiqueta: "Sede", tipo: "select", opciones: "sedes", requerido: true, crear: "sedes" },
      { nombre: "facturacion", etiqueta: "Factura con", tipo: "select", opciones: "facturacion" },
      { nombre: "resolucion", etiqueta: "Resolución DIAN", tipo: "select", opciones: "resoluciones" },
      { nombre: "hora_apertura", etiqueta: "Abre", tipo: "hora" },
      { nombre: "hora_cierre", etiqueta: "Cierra", tipo: "hora", ayuda: "Si cierra después de medianoche, ponga la hora del día siguiente (ej. 02:00)." },
      { nombre: "es_restaurante", etiqueta: "Restaurante (sugiere propina)", tipo: "bool" },
      { nombre: "propina_sugerida", etiqueta: "Propina sugerida %", tipo: "numero", oculto: true },
      { nombre: "maneja_inventario", etiqueta: "Descuenta inventario", tipo: "bool" },
      { nombre: "bodega", etiqueta: "Bodega", tipo: "select", opciones: "bodegas", oculto: true, crear: "bodegas" },
      { nombre: "tipo_comprobante", etiqueta: "Comprobante contable", tipo: "select", opciones: "tipos_comprobante", oculto: true },
      { nombre: "domicilio_por_defecto", etiqueta: "Domiciliario por defecto", tipo: "select", opciones: "domicilio", oculto: true },
      { nombre: "recargo_domicilio_modo", etiqueta: "Recargo domicilio", tipo: "select", opciones: "modo", oculto: true },
      { nombre: "recargo_domicilio", etiqueta: "Recargo (% o valor)", tipo: "numero", oculto: true },
      CUENTA("cuenta_ingresos", "Cuenta de ingresos", "Ej. 4140 restaurantes"),
      CUENTA("cuenta_propinas", "Cuenta de propinas", "Debe ser una cuenta 28: no es ingreso del negocio"),
      CUENTA("cuenta_recargo_domicilio", "Cuenta domicilio de tercero", "Cuenta 28"),
      CUENTA("cuenta_domicilio_propio", "Cuenta domicilio propio", "Cuenta clase 4"),
      CUENTA("cuenta_inventario", "Cuenta de inventario"),
      CUENTA("cuenta_costo", "Cuenta de costo"),
      { nombre: "lista_mesa", etiqueta: "Lista de precios en mesa", tipo: "select", opciones: "listas", oculto: true, ayuda: "Vacío: el precio de la carta." },
      { nombre: "lista_llevar", etiqueta: "Lista de precios para llevar", tipo: "select", opciones: "listas", oculto: true },
      { nombre: "lista_domicilio", etiqueta: "Lista de precios a domicilio", tipo: "select", opciones: "listas", oculto: true },
      { nombre: "activo", etiqueta: "Activo", tipo: "bool", predeterminado: true },
    ],
  },
  {
    id: "resoluciones", titulo: "Resoluciones DIAN", ayuda: "Rangos de numeración autorizados (formulario 1876). El número se toma al cobrar.",
    campos: [
      { nombre: "tipo_documento", etiqueta: "Documento", tipo: "select", opciones: "tipo_documento", requerido: true },
      { nombre: "numero_resolucion", etiqueta: "N.º de resolución", tipo: "texto", requerido: true },
      { nombre: "fecha_resolucion", etiqueta: "Fecha", tipo: "fecha", requerido: true },
      { nombre: "prefijo", etiqueta: "Prefijo", tipo: "texto" },
      { nombre: "desde", etiqueta: "Desde", tipo: "numero", requerido: true },
      { nombre: "hasta", etiqueta: "Hasta", tipo: "numero", requerido: true },
      { nombre: "vigencia_desde", etiqueta: "Vigente desde", tipo: "fecha", requerido: true },
      { nombre: "vigencia_hasta", etiqueta: "Vigente hasta", tipo: "fecha", requerido: true },
      { nombre: "consecutivo_actual", etiqueta: "Último usado", tipo: "numero", soloLectura: true },
      { nombre: "activa", etiqueta: "Activa", tipo: "bool", predeterminado: true },
    ],
  },
  {
    id: "zonas", titulo: "Zonas", porPunto: true, ayuda: "Opcional: Salón, Terraza, Segundo piso. Un negocio pequeño no las necesita.",
    campos: [
      { nombre: "nombre", etiqueta: "Zona", tipo: "texto", requerido: true },
      { nombre: "orden", etiqueta: "Orden", tipo: "numero" },
      { nombre: "activa", etiqueta: "Activa", tipo: "bool", predeterminado: true },
    ],
  },
  {
    id: "mesas", titulo: "Mesas", porPunto: true, ayuda: "Se ocupan con la primera orden y quedan libres al pagar.",
    campos: [
      { nombre: "nombre", etiqueta: "Mesa", tipo: "texto", requerido: true },
      { nombre: "zona", etiqueta: "Zona", tipo: "select", opciones: "zonas" },
      { nombre: "capacidad", etiqueta: "Puestos", tipo: "numero", predeterminado: 4 },
      { nombre: "orden", etiqueta: "Orden", tipo: "numero" },
      { nombre: "activa", etiqueta: "Activa", tipo: "bool", predeterminado: true },
    ],
  },
  {
    id: "categorias", titulo: "Categorías de la carta",
    campos: [
      { nombre: "nombre", etiqueta: "Categoría", tipo: "texto", requerido: true },
      { nombre: "orden", etiqueta: "Orden", tipo: "numero" },
    ],
  },
  {
    id: "carta", titulo: "Carta", ayuda: "El código es el que cruza con los SKU de Rappi o DiDi. El precio incluye impuestos.",
    campos: [
      { nombre: "nombre", etiqueta: "Producto", tipo: "texto", requerido: true },
      { nombre: "codigo", etiqueta: "Código", tipo: "texto" },
      { nombre: "categoria", etiqueta: "Categoría", tipo: "select", opciones: "categorias", requerido: true },
      { nombre: "precio", etiqueta: "Precio", tipo: "dinero", requerido: true },
      { nombre: "tarifa_inc", etiqueta: "INC %", tipo: "numero", predeterminado: 8 },
      { nombre: "tarifa_iva", etiqueta: "IVA %", tipo: "numero", predeterminado: 0, oculto: true },
      { nombre: "impuesto_mesa", etiqueta: "Impuesto en mesa", tipo: "select", opciones: "impuesto", predeterminado: "AUT", oculto: true,
        ayuda: "Ej. impoconsumo en la mesa e IVA para llevar. Las tiendas del grupo 1 del SIMPLE: Sin impuesto." },
      { nombre: "impuesto_llevar", etiqueta: "Impuesto para llevar", tipo: "select", opciones: "impuesto", predeterminado: "AUT", oculto: true },
      { nombre: "impuesto_domicilio", etiqueta: "Impuesto a domicilio", tipo: "select", opciones: "impuesto", predeterminado: "AUT", oculto: true },
      { nombre: "receta", etiqueta: "Receta", tipo: "select", opciones: "recetas", oculto: true },
      { nombre: "producto", etiqueta: "Producto de inventario (reventa)", tipo: "select", opciones: "productos", oculto: true },
      { nombre: "favorito", etiqueta: "Favorito", tipo: "bool" },
      { nombre: "activo", etiqueta: "Activo", tipo: "bool", predeterminado: true },
    ],
  },
  {
    id: "listas", titulo: "Listas de precios",
    ayuda: "Precios distintos a los de la carta, p. ej. «Para llevar» o «Domicilio». Cada punto de venta elige qué lista usa en cada canal (Puntos de venta → Más opciones).",
    campos: [
      { nombre: "nombre", etiqueta: "Lista", tipo: "texto", requerido: true },
      { nombre: "activa", etiqueta: "Activa", tipo: "bool", predeterminado: true },
    ],
  },
  {
    id: "precios-lista", titulo: "Precios de cada lista", ayuda: "Si un producto no está en la lista, se cobra el precio de la carta. También se cargan desde el Excel con columnas «Precio <lista>».",
    campos: [
      { nombre: "lista", etiqueta: "Lista", tipo: "select", opciones: "listas", requerido: true },
      { nombre: "item", etiqueta: "Producto de la carta", tipo: "select", opciones: "carta", requerido: true },
      { nombre: "precio", etiqueta: "Precio (con impuestos)", tipo: "dinero", requerido: true },
    ],
  },
  {
    id: "grupos", titulo: "Grupos de selección", ayuda: "Ej. «Término de la carne» (obligatorio, 1) o «Salsas adicionales» (opcional, hasta 2).",
    campos: [
      { nombre: "nombre", etiqueta: "Grupo", tipo: "texto", requerido: true },
      { nombre: "obligatorio", etiqueta: "Obligatorio", tipo: "bool" },
      { nombre: "minimo", etiqueta: "Mínimo", tipo: "numero" },
      { nombre: "maximo", etiqueta: "Máximo (0 = sin límite)", tipo: "numero" },
    ],
  },
  {
    id: "opciones", titulo: "Opciones de los grupos",
    campos: [
      { nombre: "grupo", etiqueta: "Grupo", tipo: "select", opciones: "grupos", requerido: true },
      { nombre: "nombre", etiqueta: "Opción", tipo: "texto", requerido: true },
      { nombre: "ajuste_precio", etiqueta: "Cambia el precio en", tipo: "dinero" },
      { nombre: "producto", etiqueta: "Descuenta producto", tipo: "select", opciones: "productos", oculto: true },
      { nombre: "receta", etiqueta: "Descuenta receta", tipo: "select", opciones: "recetas", oculto: true },
      { nombre: "cantidad", etiqueta: "Cantidad", tipo: "numero", oculto: true },
      { nombre: "unidad", etiqueta: "Unidad", tipo: "select", opciones: "unidades", oculto: true },
      { nombre: "por_defecto", etiqueta: "Por defecto", tipo: "bool" },
    ],
  },
  {
    id: "selecciones-item", titulo: "Selecciones de cada producto",
    campos: [
      { nombre: "item", etiqueta: "Producto de la carta", tipo: "select", opciones: "carta", requerido: true },
      { nombre: "grupo", etiqueta: "Grupo de selección", tipo: "select", opciones: "grupos", requerido: true },
      { nombre: "orden", etiqueta: "Orden", tipo: "numero" },
    ],
  },
  {
    id: "impresoras", titulo: "Impresoras", porPunto: true, ayuda: "Una de salida (facturas) y las de comanda (bar, cocina fría, cocina caliente).",
    campos: [
      { nombre: "nombre", etiqueta: "Impresora", tipo: "texto", requerido: true },
      { nombre: "uso", etiqueta: "Uso", tipo: "select", opciones: "uso_impresora" },
      { nombre: "conexion", etiqueta: "Conexión", tipo: "select", opciones: "conexion_impresora" },
      { nombre: "direccion", etiqueta: "IP:puerto o nombre", tipo: "texto" },
      { nombre: "ancho_papel", etiqueta: "Papel (mm)", tipo: "numero", predeterminado: 80 },
      { nombre: "copias", etiqueta: "Copias", tipo: "numero", predeterminado: 1 },
      { nombre: "activa", etiqueta: "Activa", tipo: "bool", predeterminado: true },
    ],
  },
  {
    id: "rutas", titulo: "Qué imprime cada impresora", porPunto: true, ayuda: "Cada categoría de la carta sale por su impresora de comanda.",
    campos: [
      { nombre: "categoria", etiqueta: "Categoría", tipo: "select", opciones: "categorias", requerido: true },
      { nombre: "impresora", etiqueta: "Impresora", tipo: "select", opciones: "impresoras", requerido: true },
    ],
  },
  {
    id: "plataformas", titulo: "Plataformas de domicilio", porPunto: true, ayuda: "Rappi, DiDi Food o un agregador. Las credenciales van en el servidor: aquí solo el nombre del secreto.",
    campos: [
      { nombre: "plataforma", etiqueta: "Plataforma", tipo: "select", opciones: "plataforma", requerido: true },
      { nombre: "id_tienda", etiqueta: "ID de la tienda", tipo: "texto", requerido: true },
      { nombre: "secreto_credenciales", etiqueta: "Nombre del secreto", tipo: "texto" },
      { nombre: "forma_pago", etiqueta: "Cuenta por cobrar", tipo: "select", opciones: "formas_pago" },
      { nombre: "activa", etiqueta: "Activa", tipo: "bool", predeterminado: true },
    ],
  },
];
const GRUPOS_MENU = [
  ["Sedes y bodegas", ["sedes", "bodegas"]],
  ["Puntos de venta", ["puntos", "resoluciones"]],
  ["Salón", ["zonas", "mesas"]],
  ["Carta", ["categorias", "carta", "listas", "precios-lista", "grupos", "opciones", "selecciones-item"]],
  ["Impresión", ["impresoras", "rutas"]],
  ["Domicilios", ["plataformas"]],
];

/** Configuración del POS: secciones con un editor genérico (tabla + formulario). */
export default function ConfiguracionPOS({ empresa, volver }) {
  const [catalogos, setCatalogos] = useState(null);
  const [listas, setListas] = useState({});
  const [seccion, setSeccion] = useState("puntos");
  const [punto, setPunto] = useState("");
  const [error, setError] = useState("");
  const [recarga, setRecarga] = useState(0);

  async function cargarListas() {
    const [puntos, resoluciones, categorias, carta, grupos, listasPrecios, sedes, bodegas] = await Promise.all(
      ["puntos", "resoluciones", "categorias", "carta", "grupos", "listas", "sedes", "bodegas"].map((r) => api(`/api/pos/config/${r}/`)));
    const nombreSede = Object.fromEntries(sedes.map((s) => [s.id, s.nombre]));
    setListas((l) => ({
      ...l, puntos, categorias, grupos, listas: listasPrecios,
      sedes: sedes.map((s) => ({ id: s.id, nombre: `${s.nombre} [${s.centro_costo}]` })),
      bodegas: bodegas.map((b) => ({ id: b.id, nombre: `${b.nombre} [${b.codigo_programa}] · ${nombreSede[b.sede] || ""}` })),
      resoluciones: resoluciones.map((r) => ({ id: r.id, nombre: `${r.tipo_documento === "20" ? "POS" : "FE"} ${r.prefijo}${r.desde}–${r.prefijo}${r.hasta} (${r.numero_resolucion})` })),
      carta: carta.map((i) => ({ id: i.id, nombre: `${i.codigo ? `${i.codigo} · ` : ""}${i.nombre}` })),
    }));
    setPunto((p) => p || (puntos[0] ? String(puntos[0].id) : ""));
  }

  useEffect(() => {
    api("/api/pos/config/catalogos/").then(setCatalogos).catch((e) => setError(e.message));
    cargarListas().catch((e) => setError(e.message));
  }, [empresa.id]);

  useEffect(() => {
    if (!punto) return;
    Promise.all(["zonas", "impresoras"].map((r) => api(`/api/pos/config/${r}/?punto_venta=${punto}`)))
      .then(([zonas, impresoras]) => setListas((l) => ({ ...l, zonas, impresoras })))
      .catch(() => {});
  }, [punto, seccion]);

  if (error) return <p className="error">{error}</p>;
  if (!catalogos) return <p className="vacio">Cargando la configuración…</p>;
  const actual = SECCIONES.find((s) => s.id === seccion);
  const opciones = { ...catalogos, ...listas };

  return (
    <section className="config-pos">
      <div className="barra">
        <h2>Configuración del POS</h2>
        <button className="secundario" onClick={volver}>← Volver a la caja</button>
      </div>
      <div className="config-cuerpo">
        <nav className="config-menu">
          {GRUPOS_MENU.map(([titulo, ids]) => (
            <div key={titulo}>
              <h4>{titulo}</h4>
              {ids.map((id) => (
                <button key={id} className={seccion === id ? "activa" : ""} onClick={() => setSeccion(id)}>
                  {SECCIONES.find((s) => s.id === id).titulo}
                </button>
              ))}
            </div>
          ))}
        </nav>
        <div className="config-contenido">
          {actual.porPunto && (
            <label className="punto">Punto de venta
              <select value={punto} onChange={(e) => setPunto(e.target.value)}>
                {(listas.puntos || []).map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
              </select>
            </label>
          )}
          {actual.porPunto && !punto ? (
            <p className="alerta">Primero cree un punto de venta.</p>
          ) : (
            <>
            {seccion === "carta" && <CargaCarta alCambiar={() => cargarListas().then(() => setRecarga((n) => n + 1)).catch(() => {})} />}
            {seccion === "resoluciones" && <SincronizarResoluciones alCambiar={() => cargarListas().then(() => setRecarga((n) => n + 1)).catch(() => {})} />}
            <Editor key={`${seccion}-${actual.porPunto ? punto : ""}-${recarga}`} seccion={actual} opciones={opciones}
              punto={actual.porPunto ? punto : null} alCambiar={() => cargarListas().catch(() => {})} ir={setSeccion} />
            </>
          )}
        </div>
      </div>
    </section>
  );
}

/** Carga de la carta de una vez: desde Excel o desde las recetas con precio de carta. */
/** Trae de la DIAN los rangos autorizados al NIT y al software de la empresa (con su certificado). */
function SincronizarResoluciones({ alCambiar }) {
  const [r, setR] = useState(null);
  const [tipos, setTipos] = useState({});
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");
  const sincronizar = (agregar = []) => {
    setOcupado(true);
    setError("");
    pedir("/api/pos/config/resoluciones-dian/", "POST", { agregar })
      .then((x) => (setR(x), alCambiar()))
      .catch((e) => setError(e.message))
      .finally(() => setOcupado(false));
  };
  const clave = (n) => `${n.numero_resolucion}|${n.prefijo}`;
  return (
    <div className="carga-carta">
      <button disabled={ocupado} onClick={() => sincronizar()}>{ocupado ? "Consultando la DIAN…" : "Sincronizar con la DIAN"}</button>
      <small> Trae los rangos autorizados al NIT y al software de la empresa, con su clave técnica, firmando con su certificado.</small>
      {error && <p className="error">{error}</p>}
      {r && (
        <div>
          {!r.produccion && <p className="alerta">La empresa está en {r.ambiente}: la DIAN devuelve rangos de prueba. Sincronice cuando esté en producción.</p>}
          <p>{r.actualizadas} resoluciones actualizadas con la DIAN.</p>
          {r.nuevas.length > 0 && (
            <table className="tabla"><thead><tr><th>Resolución</th><th>Prefijo</th><th>Rango</th><th>Vigencia</th><th>Tipo de documento</th><th /></tr></thead>
              <tbody>{r.nuevas.map((n) => (
                <tr key={clave(n)}><td>{n.numero_resolucion}</td><td>{n.prefijo}</td><td>{n.desde}–{n.hasta}</td>
                  <td>{n.vigencia_desde} a {n.vigencia_hasta}</td>
                  <td><select value={tipos[clave(n)] || ""} onChange={(e) => setTipos({ ...tipos, [clave(n)]: e.target.value })}>
                    <option value="" disabled>Elegir…</option><option value="20">POS electrónico</option><option value="01">Factura de venta</option>
                    <option value="03">Contingencia</option><option value="05">Documento soporte</option></select></td>
                  <td><button disabled={!tipos[clave(n)] || ocupado}
                    onClick={() => sincronizar([{ numero_resolucion: n.numero_resolucion, prefijo: n.prefijo, tipo: tipos[clave(n)] }])}>Agregar</button></td></tr>
              ))}</tbody></table>
          )}
          {r.solo_en_kaizen.length > 0 && (
            <p className="alerta">No están en la DIAN para este software: {r.solo_en_kaizen.map((x) => `${x.prefijo} ${x.numero_resolucion} (${x.tipo})`).join(", ")}.
              Revise si son de otro software o de habilitación.</p>
          )}
        </div>
      )}
    </div>
  );
}

function CargaCarta({ alCambiar }) {
  const [archivo, setArchivo] = useState(null);
  const [inc, setInc] = useState("8");
  const [categoria, setCategoria] = useState("Platos");
  const [r, setR] = useState(null);
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");
  async function enviar(ruta, cuerpo) {
    setOcupado(true);
    setError("");
    try {
      const x = await api(ruta, { method: "POST", body: cuerpo });
      setR(x);
      if (x.creados.length || x.actualizados.length) alCambiar();
    } catch (e) {
      setError(e.message);
    } finally {
      setOcupado(false);
    }
  }
  const excel = () => {
    const fd = new FormData();
    fd.append("archivo", archivo);
    fd.append("impoconsumo", inc);
    enviar("/api/pos/config/carta/importar/", fd);
  };
  return (
    <details className="carga-carta" open>
      <summary>Cargar la carta sin digitarla</summary>
      <div className="opciones-carga">
        <div>
          <h5>Desde Excel</h5>
          <p className="ayuda">Columnas: Categoría, Nombre, Precio (con impuestos) y, si aplica, Código, Impoconsumo %, IVA %, Tipo (plato o producto), Receta,
            Impuesto mesa / para llevar / domicilio (Impoconsumo, IVA o Ninguno) y una columna «Precio …» por cada lista de precios.
            <a href="#" onClick={(e) => (e.preventDefault(), descargar("/api/pos/config/carta/plantilla/", "plantilla-carta-kaizen.xlsx").catch((x) => setError(x.message)))}> Descargar plantilla</a></p>
          <input type="file" accept=".xlsx,.xlsm" onChange={(e) => setArchivo(e.target.files[0])} />
          <button disabled={!archivo || ocupado} onClick={excel}>{ocupado ? "Cargando…" : "Importar carta"}</button>
        </div>
        <div>
          <h5>Desde las recetas</h5>
          <p className="ayuda">Pasa a la carta los platos que tienen precio de carta y aún no están en ella.</p>
          <label>Categoría <input value={categoria} onChange={(e) => setCategoria(e.target.value)} /></label>
          <button className="secundario" disabled={ocupado} onClick={() => enviar("/api/pos/config/carta/desde-recetas/",
            JSON.stringify({ categoria, impoconsumo: inc }))}>Pasar recetas a la carta</button>
        </div>
        <label className="inc">Impoconsumo por defecto (%) <input type="number" min="0" max="100" step="0.01" value={inc} onChange={(e) => setInc(e.target.value)} />
          <small className="sub">Si el negocio no cobra impoconsumo, ponga 0.</small></label>
      </div>
      {error && <p className="error">{error}</p>}
      {r && (
        <div className="resultado-carga">
          <p>{r.creados.length} nuevos · {r.actualizados.length} actualizados
            {r.recetas_borrador.length > 0 && ` · ${r.recetas_borrador.length} platos sin receta (quedaron en borrador para completarla)`}
            {r.productos_nuevos.length > 0 && ` · ${r.productos_nuevos.length} productos de reventa nuevos`}
            {r.listas?.length > 0 && ` · listas de precios: ${r.listas.join(", ")}`}</p>
          {r.errores.length > 0 && <ul>{r.errores.map((x, i) => <li key={i} className="error">{x}</li>)}</ul>}
        </div>
      )}
    </details>
  );
}

function valorInicial(campos) {
  return Object.fromEntries(campos.filter((c) => !c.soloLectura).map((c) => [c.nombre, c.predeterminado ?? (c.tipo === "bool" ? false : "")]));
}

function Editor({ seccion, opciones, punto, alCambiar, ir }) {
  const [filas, setFilas] = useState(null);
  const [editando, setEditando] = useState(null); // null | "nuevo" | id
  const [datos, setDatos] = useState({});
  const [errores, setErrores] = useState({});
  const [todos, setTodos] = useState(false);
  const ruta = `/api/pos/config/${seccion.id}/`;

  const cargar = () => api(`${ruta}${punto ? `?punto_venta=${punto}` : ""}`).then(setFilas).catch((e) => setErrores({ error: e.message }));
  useEffect(() => { cargar(); }, []);

  const nombreDe = (campo, valor) => {
    if (valor === null || valor === "" || valor === undefined) return "—";
    if (campo.tipo === "bool") return valor ? "Sí" : "No";
    if (campo.tipo === "dinero") return pesos(valor);
    if (campo.tipo === "hora") return String(valor).slice(0, 5);
    if (campo.tipo === "select") return (opciones[campo.opciones] || []).find((o) => String(o.id) === String(valor))?.nombre ?? valor;
    return String(valor);
  };

  function abrir(fila) {
    setErrores({});
    if (fila === "nuevo") {
      setDatos(valorInicial(seccion.campos));
      setEditando("nuevo");
    } else {
      setDatos(Object.fromEntries(seccion.campos.filter((c) => !c.soloLectura).map((c) => [c.nombre, fila[c.nombre] ?? (c.tipo === "bool" ? false : "")])));
      setEditando(fila.id);
    }
  }

  async function guardar(e) {
    e.preventDefault();
    // Vacío: en una lista desplegable quita la referencia (null); en número o texto se deja el valor por defecto
    const tipo = Object.fromEntries(seccion.campos.map((c) => [c.nombre, c.tipo]));
    const cuerpo = Object.fromEntries(Object.entries(datos)
      .filter(([k, v]) => v !== "" || tipo[k] === "select" || tipo[k] === "hora")
      .map(([k, v]) => [k, v === "" ? null : v]));
    if (punto) cuerpo.punto_venta = Number(punto);
    try {
      if (editando === "nuevo") await pedir(ruta, "POST", cuerpo);
      else await pedir(`${ruta}${editando}/`, "PATCH", cuerpo);
      setEditando(null);
      cargar();
      alCambiar();
    } catch (err) {
      setErrores({ ...(err.campos || {}), error: err.message });
    }
  }

  async function borrar(fila) {
    if (!window.confirm(`¿Borrar «${fila.nombre || fila.id}»?`)) return;
    try {
      await api(`${ruta}${fila.id}/`, { method: "DELETE" });
      cargar();
      alCambiar();
    } catch (err) {
      setErrores({ error: err.message });
    }
  }

  const visibles = seccion.campos.filter((c) => !c.oculto);
  const enFormulario = seccion.campos.filter((c) => !c.soloLectura || editando !== "nuevo");

  return (
    <div className="editor">
      <div className="barra">
        <h3>{seccion.titulo}</h3>
        {editando === null && <button onClick={() => abrir("nuevo")}>+ Agregar</button>}
      </div>
      {seccion.ayuda && <p className="ayuda">{seccion.ayuda}</p>}
      {errores.error && <p className="error">{errores.error}</p>}

      {editando !== null && (
        <form className="tarjeta formulario-config" onSubmit={guardar}>
          <div className="campos">
            {enFormulario.filter((c) => todos || !c.oculto || editando !== "nuevo" || c.requerido).map((c) => (
              <Campo key={c.nombre} campo={c} valor={datos[c.nombre]} opciones={opciones[c.opciones] || []}
                error={errores[c.nombre]} cambiar={(v) => setDatos({ ...datos, [c.nombre]: v })} ir={ir} />
            ))}
          </div>
          {editando === "nuevo" && seccion.campos.some((c) => c.oculto) && (
            <button type="button" className="enlace" onClick={() => setTodos(!todos)}>{todos ? "Menos opciones" : "Más opciones (cuentas, inventario…)"}</button>
          )}
          <div className="acciones">
            <button type="button" className="secundario" onClick={() => setEditando(null)}>Cancelar</button>
            <button>Guardar</button>
          </div>
        </form>
      )}

      {!filas ? <p className="vacio">Cargando…</p> : (
        <div className="desliza">
          <table className="tabla-config">
            <thead><tr>{visibles.map((c) => <th key={c.nombre}>{c.etiqueta}</th>)}<th /></tr></thead>
            <tbody>
              {filas.map((f) => (
                <tr key={f.id} className={f.activo === false || f.activa === false ? "inactiva" : ""}>
                  {visibles.map((c) => <td key={c.nombre}>{nombreDe(c, f[c.nombre])}</td>)}
                  <td className="acciones-fila">
                    <button className="secundario" onClick={() => abrir(f)}>Editar</button>
                    <button className="quitar" title="Borrar" onClick={() => borrar(f)}>×</button>
                  </td>
                </tr>
              ))}
              {filas.length === 0 && <tr><td colSpan={visibles.length + 1} className="vacio">Todavía no hay registros.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Campo({ campo, valor, opciones, error, cambiar, ir }) {
  const comun = { disabled: campo.soloLectura };
  let control;
  if (campo.tipo === "bool") control = <input type="checkbox" checked={!!valor} onChange={(e) => cambiar(e.target.checked)} {...comun} />;
  else if (campo.tipo === "select")
    control = (
      <select value={valor ?? ""} onChange={(e) => cambiar(e.target.value === "" ? "" : (isNaN(e.target.value) ? e.target.value : Number(e.target.value)))} required={campo.requerido} {...comun}>
        <option value="">{campo.requerido ? "Elija…" : "—"}</option>
        {opciones.map((o) => <option key={o.id} value={o.id}>{o.nombre}</option>)}
      </select>
    );
  else
    control = (
      <input type={{ numero: "number", dinero: "number", hora: "time", fecha: "date" }[campo.tipo] || "text"} step="any"
        value={campo.tipo === "hora" && valor ? String(valor).slice(0, 5) : valor ?? ""} required={campo.requerido}
        onChange={(e) => cambiar(e.target.value)} {...comun} />
    );
  return (
    <label className={campo.tipo === "bool" ? "campo campo-bool" : "campo"}>
      <span>{campo.etiqueta}{campo.requerido ? " *" : ""}</span>
      {control}
      {campo.ayuda && <small className="sub">{campo.ayuda}</small>}
      {campo.crear && ir && opciones.length === 0 && (
        <small className="sub">Todavía no hay {SECCIONES.find((s) => s.id === campo.crear).titulo.toLowerCase()}.{" "}
          <button type="button" className="enlace" onClick={() => ir(campo.crear)}>Crear {campo.crear === "sedes" ? "sede" : "bodega"}</button></small>
      )}
      {error && <small className="error">{[].concat(error).join(" ")}</small>}
    </label>
  );
}
