import { useEffect, useMemo, useState } from "react";
import { api, enviar } from "./api";
import ConfiguracionPOS from "./ConfiguracionPOS";
import { InformeCaja } from "./InformeCaja";
import "./estilos/pos.css";

const pesos = (v) =>
  Number(v || 0).toLocaleString("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });

const CANALES = [
  { id: "MES", nombre: "Mesa" },
  { id: "BAR", nombre: "Barra" },
  { id: "LLE", nombre: "Para llevar" },
  { id: "DOM", nombre: "Domicilio" },
];
const FORMAS = [
  { id: "EFE", nombre: "Efectivo" },
  { id: "TAR", nombre: "Tarjeta" },
  { id: "LIN", nombre: "En línea" },
];

/** Minutos transcurridos, corrigiendo la diferencia entre el reloj del equipo y el del servidor. */
function useReloj(desfase) {
  const [ahora, setAhora] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setAhora(Date.now()), 30000);
    return () => clearInterval(id);
  }, []);
  return (desde) => Math.max(0, Math.floor((ahora + desfase - new Date(desde).getTime()) / 60000));
}
const duracion = (min) => (min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")} min`);

/** Propone la cuenta de caja o banco según el nombre (la cajera puede cambiarla). */
function cuentaSugerida(formas, forma) {
  const busca = { EFE: /caja|efectivo/i, TAR: /tarjeta|dat[aá]fono|banco/i, LIN: /nequi|daviplata|transfer|banco|qr/i }[forma];
  return (formas.find((f) => busca.test(f.nombre)) || formas.find((f) => f.por_defecto) || formas[0])?.id || "";
}

/**
 * Caja del POS: abrir turno, cuentas abiertas (mesas, barra, llevar, domicilio), carta con
 * selecciones, propina y recargo, envío a cocina, cobro con pagos combinados y cierre con arqueo ciego.
 */
export default function Caja({ empresa }) {
  const [configurando, setConfigurando] = useState(false);
  const configura = ["Administrador", "Contador"].includes(empresa.rol);
  if (configurando) return <ConfiguracionPOS empresa={empresa} volver={() => setConfigurando(false)} />;
  return <CajaOperacion empresa={empresa} configura={configura} configurar={() => setConfigurando(true)} />;
}

function CajaOperacion({ empresa, configura, configurar }) {
  const [carta, setCarta] = useState(null);
  const [puntoId, setPuntoId] = useState("");
  const [estado, setEstado] = useState(null);
  const [venta, setVenta] = useState(null);
  const [mesaNueva, setMesaNueva] = useState(null); // mesa libre elegida: se ocupa con la primera orden
  const [desfase, setDesfase] = useState(0);
  const [mensaje, setMensaje] = useState(null);
  const [recarga, setRecarga] = useState(0);
  const [plataformas, setPlataformas] = useState([]);

  useEffect(() => {
    setVenta(null);
    api("/api/pos/carta/")
      .then((c) => {
        setCarta(c);
        setPuntoId((p) => (c.puntos.some((x) => String(x.id) === String(p)) ? p : c.puntos[0]?.id || ""));
      })
      .catch((e) => setMensaje({ error: e.message }));
  }, [empresa.id]);

  useEffect(() => {
    api("/api/pos/plataformas/").then(setPlataformas).catch(() => setPlataformas([]));
  }, [empresa.id]);

  useEffect(() => {
    if (!puntoId) return;
    const cargar = () =>
      api(`/api/pos/puntos/${puntoId}/estado/`)
        .then((e) => {
          setEstado(e);
          setDesfase(new Date(e.ahora).getTime() - Date.now());
        })
        .catch((e) => setMensaje({ error: e.message }));
    cargar();
    const id = setInterval(cargar, 60000); // otras cajas o meseros pueden ocupar mesas
    return () => clearInterval(id);
  }, [puntoId, recarga]);

  const punto = carta?.puntos.find((p) => String(p.id) === String(puntoId));
  const reloj = useReloj(desfase);
  const refrescar = () => setRecarga((n) => n + 1);

  async function hacer(fn, ok) {
    setMensaje(null);
    try {
      const r = await fn();
      if (ok) setMensaje({ ok: typeof ok === "function" ? ok(r) : ok });
      return r;
    } catch (e) {
      setMensaje({ error: e.message });
      return null;
    }
  }

  if (!carta) return <p className="vacio">{mensaje?.error || "Cargando la carta…"}</p>;
  if (!carta.puntos.length)
    return (
      <div className="tarjeta">
        <p>Esta empresa aún no tiene puntos de venta.</p>
        {configura ? <button onClick={configurar}>⚙ Configurar el POS</button> : <p className="sub">Pida al administrador que configure el POS.</p>}
      </div>
    );

  return (
    <section className="caja">
      <div className="barra">
        <h2>Caja</h2>
        {carta.puntos.length > 1 && (
          <select value={puntoId} onChange={(e) => setPuntoId(e.target.value)}>
            {carta.puntos.map((p) => (
              <option key={p.id} value={p.id}>{p.nombre}</option>
            ))}
          </select>
        )}
        {punto && <span className="sub">{punto.facturacion === "POS" ? "Documento POS electrónico" : "Factura electrónica"}</span>}
        {configura && <button className="secundario" onClick={configurar}>⚙ Configurar</button>}
        {plataformas.filter((p) => String(p.punto_id) === String(puntoId) && p.activa).map((p) => (
          <button key={p.id} className="secundario" title={p.ultima_sincronizacion ? `Última descarga: ${new Date(p.ultima_sincronizacion).toLocaleString("es-CO")}` : "Sin descargas todavía"}
            onClick={() => hacer(() => enviar(`/api/pos/plataformas/${p.id}/sincronizar/`, {}), (r) =>
              `${p.plataforma}: ${r.recibidas} órdenes nuevas${r.rechazadas.length ? `, ${r.rechazadas.length} rechazadas (${r.rechazadas.join(" ")})` : ""}${r.avisos.length ? `. ${r.avisos.join(" ")}` : ""}`,
            ).then(refrescar)}>
            ⬇ Órdenes de {p.plataforma}
          </button>
        ))}
      </div>
      {carta.turnos_vencidos.length > 0 && (
        <p className="alerta">
          Turnos abiertos hace más de 24 horas: {carta.turnos_vencidos.map((t) => `${t.punto} (${t.cajero})`).join(", ")}. Ciérrelos con arqueo.
        </p>
      )}
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}

      {!estado ? (
        <p className="vacio">Cargando…</p>
      ) : !estado.turno ? (
        <AbrirTurno alAbrir={(base) => hacer(() => enviar("/api/pos/turnos/abrir/", { punto: puntoId, base_inicial: base }), "Turno abierto.").then(refrescar)} />
      ) : (
        <div className="pos">
          <Cuentas
            estado={estado}
            reloj={reloj}
            actual={venta?.id}
            mesaNueva={mesaNueva}
            abrir={(id) => (setMesaNueva(null), hacer(() => api(`/api/pos/ventas/${id}/`)).then((v) => v && setVenta(v)))}
            ocupar={(mesa) => (setVenta(null), setMesaNueva({ ...mesa, personas: Math.min(2, mesa.capacidad) }))}
            nueva={(canal, mesa) =>
              hacer(() => enviar("/api/pos/ventas/", { punto: puntoId, canal, mesa })).then((v) => {
                if (v) (setMesaNueva(null), setVenta(v));
                refrescar();
              })
            }
          />
          <Carta carta={carta} venta={venta || mesaNueva} punto={carta.puntos.find((p) => String(p.id) === String(puntoId))} agregar={(item, opciones) =>
            hacer(() =>
              venta
                ? enviar(`/api/pos/ventas/${venta.id}/agregar/`, { item: item.id, opciones })
                : enviar("/api/pos/ventas/", { punto: puntoId, mesa_id: mesaNueva.id, personas: mesaNueva.personas, item: item.id, opciones }),
            ).then((v) => {
              if (v) (setMesaNueva(null), setVenta(v));
              refrescar();
            })
          } />
          <Cuenta
            key={venta?.id || (mesaNueva ? `m${mesaNueva.id}` : "nada")}
            venta={venta}
            mesaNueva={mesaNueva}
            cambiarPersonas={(n) => setMesaNueva({ ...mesaNueva, personas: n })}
            reloj={reloj}
            punto={punto}
            formas={carta.formas_pago}
            hacer={hacer}
            alCambiar={(v) => {
              setVenta(v?.liberada ? null : v);
              if (v?.liberada) setMensaje({ ok: "La cuenta quedó sin productos: la mesa está libre." });
              refrescar();
            }}
            alCerrar={() => {
              setVenta(null);
              refrescar();
            }}
          />
          <Turno turno={estado.turno} cuentasAbiertas={estado.cuentas.length} hacer={hacer} alCerrar={refrescar} />
        </div>
      )}
    </section>
  );
}

function AbrirTurno({ alAbrir }) {
  const [base, setBase] = useState("");
  return (
    <form className="tarjeta turno-nuevo" onSubmit={(e) => (e.preventDefault(), alAbrir(base || 0))}>
      <h3>Abrir turno</h3>
      <p className="ayuda">Cuente la base con la que inicia la caja.</p>
      <label>
        Base inicial en efectivo
        <input type="number" min="0" step="50" value={base} onChange={(e) => setBase(e.target.value)} placeholder="0" />
      </label>
      <button>Abrir turno</button>
    </form>
  );
}

function Cuentas({ estado, reloj, actual, mesaNueva, abrir, ocupar, nueva }) {
  const [canal, setCanal] = useState(estado.mesas.length ? "BAR" : "MES");
  const [nombre, setNombre] = useState("");
  const [zona, setZona] = useState("");
  const otras = estado.cuentas.filter((c) => !c.mesa_id);
  const mesas = estado.mesas.filter((m) => !zona || m.zona === zona);
  const ocupadas = estado.mesas.filter((m) => m.cuenta).length;

  return (
    <aside className="cuentas tarjeta">
      {estado.mesas.length > 0 && (
        <>
          <h3>Mesas <span className="sub">{ocupadas} de {estado.mesas.length} ocupadas</span></h3>
          {estado.zonas.length > 1 && (
            <div className="categorias">
              <button className={!zona ? "tab activa" : "tab"} onClick={() => setZona("")}>Todas</button>
              {estado.zonas.map((z) => (
                <button key={z} className={zona === z ? "tab activa" : "tab"} onClick={() => setZona(z)}>{z}</button>
              ))}
            </div>
          )}
          <div className="mesas">
            {mesas.map((m) => {
              const c = m.cuenta;
              const min = c ? reloj(c.abierta) : 0;
              const clase = ["mesa", c ? "ocupada" : "libre", c && min >= 90 ? "larga" : "",
                (c && c.id === actual) || mesaNueva?.id === m.id ? "activa" : ""].join(" ");
              return (
                <button key={m.id} className={clase} onClick={() => (c ? abrir(c.id) : ocupar(m))}
                  title={c ? `${c.personas} personas · ${duracion(min)}` : `Libre · ${m.capacidad} puestos`}>
                  <b>{m.nombre}</b>
                  {c ? (
                    <>
                      <span>⏱ {duracion(min)}</span>
                      <span>👥 {c.personas} · {pesos(c.total)}</span>
                      {c.pendientes_cocina > 0 && <span className="pendiente">{c.pendientes_cocina} sin enviar</span>}
                    </>
                  ) : (
                    <span>Libre · {m.capacidad} pto.</span>
                  )}
                </button>
              );
            })}
          </div>
        </>
      )}

      <h3>{estado.mesas.length ? "Barra, llevar y domicilios" : "Cuentas abiertas"}</h3>
      <form className="nueva" onSubmit={(e) => (e.preventDefault(), nueva(canal, nombre), setNombre(""))}>
        <select value={canal} onChange={(e) => setCanal(e.target.value)}>
          {CANALES.filter((c) => c.id !== "MES" || !estado.mesas.length).map((c) => (
            <option key={c.id} value={c.id}>{c.nombre}</option>
          ))}
        </select>
        <input value={nombre} onChange={(e) => setNombre(e.target.value)} placeholder={canal === "DOM" ? "Cliente / dirección" : "Nombre"} />
        <button>Nueva</button>
      </form>
      {otras.length === 0 && <p className="vacio">No hay cuentas abiertas.</p>}
      <ul>
        {otras.map((c) => (
          <li key={c.id}>
            <button className={c.id === actual ? "cuenta activa" : "cuenta"} onClick={() => abrir(c.id)}>
              <b>{c.mesa || c.canal_nombre}</b>
              <span>{c.plataforma ? <i className="etiqueta-plataforma">{c.plataforma}</i> : c.canal_nombre} · ⏱ {duracion(reloj(c.abierta))}</span>
              <span className="num">{pesos(c.total)}</span>
              {c.pendientes_cocina > 0 && <span className="pendiente">{c.pendientes_cocina} sin enviar a cocina</span>}
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}

/** Precio que se cobra: el de la lista que el punto usa en el canal de la cuenta, o el de la carta. */
function precioDe(item, punto, venta) {
  const lista = punto?.listas?.[venta?.canal || "MES"];
  return lista && item.precios?.[lista] != null ? item.precios[lista] : item.precio;
}

function Carta({ carta, venta, punto, agregar }) {
  const [categoria, setCategoria] = useState("fav");
  const [buscar, setBuscar] = useState("");
  const [eligiendo, setEligiendo] = useState(null);
  const items = useMemo(() => {
    const q = buscar.trim().toLowerCase();
    if (q) return carta.items.filter((i) => i.nombre.toLowerCase().includes(q) || (i.codigo || "").toLowerCase().includes(q));
    if (categoria === "fav") return carta.items.filter((i) => i.favorito);
    return carta.items.filter((i) => String(i.categoria_id) === String(categoria));
  }, [carta, categoria, buscar]);

  function tocar(item) {
    if (!venta) return;
    if (item.selecciones.length) setEligiendo(item);
    else agregar(item, []);
  }

  return (
    <div className="carta tarjeta">
      <input className="buscar" value={buscar} onChange={(e) => setBuscar(e.target.value)} placeholder="Buscar producto o código" />
      <div className="categorias">
        <button className={categoria === "fav" ? "tab activa" : "tab"} onClick={() => setCategoria("fav")}>★ Favoritos</button>
        {carta.categorias.map((c) => (
          <button key={c.id} className={String(categoria) === String(c.id) ? "tab activa" : "tab"} onClick={() => setCategoria(c.id)}>
            {c.nombre}
          </button>
        ))}
      </div>
      {!venta && <p className="ayuda">Elija una mesa o abra una cuenta para agregar productos.</p>}
      <div className="items">
        {items.map((i) => (
          <button key={i.id} className="item" disabled={!venta} onClick={() => tocar(i)}>
            <b>{i.nombre}</b>
            <span>{pesos(precioDe(i, punto, venta))}</span>
          </button>
        ))}
        {items.length === 0 && <p className="vacio">{categoria === "fav" && !buscar ? "Marque productos como favoritos para verlos aquí." : "Sin productos."}</p>}
      </div>
      {eligiendo && (
        <Selecciones item={eligiendo} precio={precioDe(eligiendo, punto, venta)} cancelar={() => setEligiendo(null)} listo={(ops) => (agregar(eligiendo, ops), setEligiendo(null))} />
      )}
    </div>
  );
}

function Selecciones({ item, precio, cancelar, listo }) {
  const [elegidas, setElegidas] = useState(new Set());
  const adicional = item.selecciones.flatMap((g) => g.opciones).filter((o) => elegidas.has(o.id))
    .reduce((s, o) => s + Number(o.ajuste_precio), 0);
  const faltan = item.selecciones.filter((g) => {
    const n = g.opciones.filter((o) => elegidas.has(o.id)).length;
    return n < Math.max(g.minimo, g.obligatorio ? 1 : 0);
  });

  function alternar(g, o) {
    const s = new Set(elegidas);
    if (s.has(o.id)) s.delete(o.id);
    else {
      if (g.maximo === 1) g.opciones.forEach((x) => s.delete(x.id));
      else if (g.maximo && g.opciones.filter((x) => s.has(x.id)).length >= g.maximo) return;
      s.add(o.id);
    }
    setElegidas(s);
  }

  return (
    <div className="modal" onClick={cancelar}>
      <div className="tarjeta" onClick={(e) => e.stopPropagation()}>
        <h3>{item.nombre}</h3>
        {item.selecciones.map((g) => (
          <fieldset key={g.id}>
            <legend>
              {g.nombre} {g.obligatorio ? <span className="obligatorio">obligatorio</span> : <span className="sub">opcional</span>}
              {g.maximo > 1 && <span className="sub"> · hasta {g.maximo}</span>}
            </legend>
            <div className="opciones">
              {g.opciones.map((o) => (
                <button key={o.id} type="button" className={elegidas.has(o.id) ? "opcion activa" : "opcion"} onClick={() => alternar(g, o)}>
                  {o.nombre}
                  {Number(o.ajuste_precio) !== 0 && <span> {Number(o.ajuste_precio) > 0 ? "+" : ""}{pesos(o.ajuste_precio)}</span>}
                </button>
              ))}
            </div>
          </fieldset>
        ))}
        <div className="acciones">
          <button type="button" className="secundario" onClick={cancelar}>Cancelar</button>
          <button type="button" disabled={faltan.length > 0} onClick={() => listo([...elegidas])}
            title={faltan.length ? `Falta elegir: ${faltan.map((g) => g.nombre).join(", ")}` : ""}>
            Agregar {pesos(Number(precio ?? item.precio) + adicional)}
          </button>
        </div>
      </div>
    </div>
  );
}

function Cuenta({ venta, mesaNueva, cambiarPersonas, reloj, punto, formas, hacer, alCambiar, alCerrar }) {
  const [cobrando, setCobrando] = useState(false);
  const [cerrada, setCerrada] = useState(null);

  if (cerrada)
    return (
      <div className="cuenta-actual tarjeta">
        <h3>{cerrada.mesa_id ? `${cerrada.mesa} pagada: queda libre` : "Cuenta pagada"}</h3>
        <p>Documento <b>{cerrada.numero}</b></p>
        <p>{cerrada.estado_nombre}{cerrada.respuesta_dian ? ` · ${cerrada.respuesta_dian}` : ""}</p>
        {Number(cerrada.cambio) > 0 && <p className="cambio">Cambio: <b>{pesos(cerrada.cambio)}</b></p>}
        {cerrada.avisos?.map((a, i) => <p key={i} className="alerta">{a}</p>)}
        <button onClick={alCerrar}>Siguiente cuenta</button>
      </div>
    );
  if (mesaNueva)
    return (
      <div className="cuenta-actual tarjeta">
        <h3>{mesaNueva.nombre} <span className="sub">libre</span></h3>
        <label className="personas">
          Personas en la mesa
          <input type="number" min="1" max="200" value={mesaNueva.personas} onChange={(e) => cambiarPersonas(Number(e.target.value) || 1)} />
        </label>
        <p className="ayuda">La mesa se ocupa y empieza a contar el tiempo con la primera orden. El número de factura se toma al cobrar.</p>
      </div>
    );
  if (!venta) return <div className="cuenta-actual tarjeta vacio">Seleccione una mesa o una cuenta.</div>;

  const t = venta.totales;
  const sinEnviar = venta.lineas.filter((l) => !l.enviada).length;
  const accion = (ruta, datos, ok) => hacer(() => enviar(`/api/pos/ventas/${venta.id}/${ruta}/`, datos), ok).then((v) => v && alCambiar(v));

  return (
    <div className="cuenta-actual tarjeta">
      <h3>{venta.mesa || CANALES.find((c) => c.id === venta.canal)?.nombre} <span className="sub">⏱ {duracion(reloj(venta.abierta))}</span></h3>
      {venta.mesa_id && (
        <label className="personas">
          Personas
          <input type="number" min="1" max="200" defaultValue={venta.personas}
            onBlur={(e) => Number(e.target.value) !== venta.personas && accion("ajustar", { personas: Number(e.target.value) || 1 })} />
        </label>
      )}
      <p className="sub">Pre-cuenta: el número de factura de la resolución DIAN se asigna al cobrar.</p>
      <ul className="lineas">
        {venta.lineas.map((l) => (
          <li key={l.id}>
            <span className="num">{Number(l.cantidad)}×</span>
            <div>
              {l.descripcion}
              {l.selecciones.length > 0 && <small>{l.selecciones.map((s) => s.nombre).join(", ")}</small>}
              {l.enviada && <small className="enviada">en cocina</small>}
            </div>
            <span className="num">{pesos((Number(l.precio) + l.selecciones.reduce((s, x) => s + Number(x.ajuste), 0)) * Number(l.cantidad))}</span>
            {!l.enviada && <button className="quitar" title="Quitar" onClick={() => accion("quitar", { linea: l.id })}>×</button>}
          </li>
        ))}
        {venta.lineas.length === 0 && <li className="vacio">Sin productos.</li>}
      </ul>

      {venta.plataforma && (
        <p className="sub">Orden {venta.orden_externa} de {venta.plataforma}: el domicilio lo presta y lo cobra la plataforma; se factura el precio que pagó el cliente en la app.</p>
      )}
      {!venta.plataforma && punto?.es_restaurante && <Ajuste etiqueta="Propina" modo={venta.propina_modo} valor={venta.propina_valor ?? punto.propina_sugerida}
        conSinValor guardar={(modo, valor) => accion("ajustar", { propina_modo: modo, propina_valor: valor })} />}
      {venta.canal === "DOM" && !venta.plataforma && (
        <div className="ajuste">
          <span>Domiciliario</span>
          <select value={venta.domicilio_por} onChange={(e) => accion("ajustar", { domicilio_por: e.target.value })}>
            <option value="PRO">Propio (ingreso del negocio)</option>
            <option value="TER">Tercero (para terceros)</option>
          </select>
        </div>
      )}
      {venta.canal === "DOM" && !venta.plataforma && <Ajuste etiqueta="Recargo domicilio" modo={venta.recargo_modo || "VAL"} valor={venta.recargo_valor ?? ""}
        guardar={(modo, valor) => accion("ajustar", { recargo_modo: modo, recargo_valor: valor })} />}

      <dl className="totales">
        <dt>Subtotal (base)</dt><dd>{pesos(t.base)}</dd>
        {Number(t.inc) > 0 && (<><dt>Impoconsumo</dt><dd>{pesos(t.inc)}</dd></>)}
        {Number(t.iva) > 0 && (<><dt>IVA</dt><dd>{pesos(t.iva)}</dd></>)}
        {Number(t.propina) > 0 && (<><dt>Propina voluntaria</dt><dd>{pesos(t.propina)}</dd></>)}
        {Number(t.recargo_domicilio) > 0 && (<><dt>Recargo domicilio</dt><dd>{pesos(t.recargo_domicilio)}</dd></>)}
        <dt className="total">Total</dt><dd className="total">{pesos(t.total)}</dd>
      </dl>

      {!cobrando ? (
        <div className="acciones">
          <button className="secundario" disabled={!sinEnviar}
            onClick={() => hacer(() => enviar(`/api/pos/ventas/${venta.id}/comandas/`, {}),
              (cs) => `Enviado a: ${[...new Set(cs.map((c) => c.impresora))].join(", ")}.`).then(() =>
              hacer(() => api(`/api/pos/ventas/${venta.id}/`)).then((v) => v && alCambiar(v)))}>
            Enviar a cocina{sinEnviar ? ` (${sinEnviar})` : ""}
          </button>
          <button disabled={!venta.lineas.length} onClick={() => setCobrando(true)}>Cobrar</button>
        </div>
      ) : (
        <Cobro total={Number(t.total)} formas={formas} cancelar={() => setCobrando(false)}
          cobrar={(pagos) => hacer(() => enviar(`/api/pos/ventas/${venta.id}/cerrar/`, { pagos })).then((r) => r && setCerrada(r))} />
      )}
    </div>
  );
}

function Ajuste({ etiqueta, modo, valor, guardar, conSinValor }) {
  const [m, setM] = useState(modo);
  const [v, setV] = useState(valor ?? "");
  const cambiar = (nm, nv) => {
    setM(nm);
    setV(nv);
    guardar(nm, nm === "NO" ? null : nv === "" ? null : nv);
  };
  return (
    <div className="ajuste">
      <span>{etiqueta}</span>
      <select value={m} onChange={(e) => cambiar(e.target.value, v)}>
        <option value="POR">%</option>
        <option value="VAL">$</option>
        {conSinValor && <option value="NO">Sin propina</option>}
      </select>
      {m !== "NO" && (
        <input type="number" min="0" step={m === "POR" ? "1" : "100"} value={v ?? ""} onChange={(e) => setV(e.target.value)}
          onBlur={() => cambiar(m, v)} />
      )}
    </div>
  );
}

function Cobro({ total, formas, cobrar, cancelar }) {
  const nuevoPago = (forma, valor) => ({ forma, valor, tipo: "", referencia: "", forma_pago: cuentaSugerida(formas, forma) });
  const aPagar = Math.ceil(total); // en caja no se manejan centavos
  const [pagos, setPagos] = useState([nuevoPago("EFE", aPagar)]);
  const pagado = pagos.reduce((s, p) => s + Number(p.valor || 0), 0);
  const falta = Math.max(total - pagado, 0) < 1 ? 0 : total - pagado;
  const cambio = Math.max(Math.round(pagado - total), 0);
  const editar = (i, campo, valor) =>
    setPagos(pagos.map((p, j) => (j !== i ? p : campo === "forma" ? { ...p, forma: valor, tipo: "", forma_pago: cuentaSugerida(formas, valor) } : { ...p, [campo]: valor })));
  const redondeos = [...new Set([aPagar, Math.ceil(total / 10000) * 10000, Math.ceil(total / 50000) * 50000, Math.ceil(total / 100000) * 100000])];

  return (
    <div className="cobro">
      <h4>Formas de pago</h4>
      {pagos.map((p, i) => (
        <div key={i} className="pago">
          <select value={p.forma} onChange={(e) => editar(i, "forma", e.target.value)}>
            {FORMAS.map((f) => <option key={f.id} value={f.id}>{f.nombre}</option>)}
          </select>
          <input type="number" min="0" value={p.valor} onChange={(e) => editar(i, "valor", e.target.value)} />
          {p.forma !== "EFE" && (
            <>
              {p.forma === "TAR" ? (
                <select value={p.tipo} onChange={(e) => editar(i, "tipo", e.target.value)} className={p.tipo ? "" : "falta"}>
                  <option value="">¿Crédito o débito?</option>
                  <option>Crédito</option>
                  <option>Débito</option>
                </select>
              ) : (
                <input placeholder="Nequi, Daviplata, QR…" value={p.tipo} onChange={(e) => editar(i, "tipo", e.target.value)} />
              )}
              <input placeholder={p.forma === "TAR" ? "N.º voucher" : "Referencia"} value={p.referencia} onChange={(e) => editar(i, "referencia", e.target.value)} />
            </>
          )}
          <select value={p.forma_pago} onChange={(e) => editar(i, "forma_pago", e.target.value)} title="Cuenta donde entra el dinero">
            {formas.map((f) => <option key={f.id} value={f.id}>{f.nombre}</option>)}
          </select>
          {pagos.length > 1 && <button className="quitar" onClick={() => setPagos(pagos.filter((_, j) => j !== i))}>×</button>}
        </div>
      ))}
      {pagos.length === 1 && pagos[0].forma === "EFE" && (
        <div className="redondeos">
          {redondeos.map((r) => <button key={r} className="secundario" onClick={() => editar(0, "valor", r)}>{pesos(r)}</button>)}
        </div>
      )}
      <button className="secundario" disabled={!falta} onClick={() => setPagos([...pagos, nuevoPago("TAR", Math.ceil(falta))])}>+ Combinar con otra forma</button>
      <p>
        {falta > 0 ? <>Falta <b>{pesos(falta)}</b></> : cambio > 0 ? <>Cambio <b className="cambio">{pesos(cambio)}</b></> : "Pago exacto"}
      </p>
      <div className="acciones">
        <button className="secundario" onClick={cancelar}>Volver</button>
        <button disabled={falta > 0 || pagos.some((p) => p.forma === "TAR" && (!p.tipo || !p.referencia))}
          title={pagos.some((p) => p.forma === "TAR" && (!p.tipo || !p.referencia)) ? "En tarjeta indique crédito o débito y el voucher" : ""}
          onClick={() => cobrar(pagos.map((p) => ({ ...p, forma_pago: Number(p.forma_pago) })))}>
          Cerrar y enviar a la DIAN
        </button>
      </div>
    </div>
  );
}

function Turno({ turno, cuentasAbiertas, hacer, alCerrar }) {
  const [panel, setPanel] = useState(null);
  const [tipo, setTipo] = useState("RET");
  const [valor, setValor] = useState("");
  const [motivo, setMotivo] = useState("");
  const [resultado, setResultado] = useState(null);

  async function movimiento(e) {
    e.preventDefault();
    const r = await hacer(() => enviar(`/api/pos/turnos/${turno.id}/movimiento/`, { tipo, valor, motivo }),
      `${tipo === "RET" ? "Retiro" : "Ingreso"} de ${pesos(valor)} registrado.`);
    if (r) (setValor(""), setMotivo(""), setPanel(null));
  }
  async function cerrar(e) {
    e.preventDefault();
    const r = await hacer(() => enviar(`/api/pos/turnos/${turno.id}/cerrar/`, { efectivo_contado: valor, observacion: motivo }));
    if (r) setResultado(r);
  }

  if (resultado)
    return (
      <div className="turno-cerrado">
        <InformeCaja informe={resultado}
          acciones={<button onClick={() => (setResultado(null), setValor(""), setMotivo(""), alCerrar())}>Listo</button>} />
      </div>
    );
  const vence = turno.cierre_programado && new Date(turno.cierre_programado) < new Date();

  return (
    <div className="turno tarjeta">
      <span className="sub">Turno desde {new Date(turno.abierto).toLocaleString("es-CO", { dateStyle: "short", timeStyle: "short" })} · base {pesos(turno.base_inicial)}</span>
      {vence && <p className="alerta">La jornada de este turno ya terminó: haga el arqueo y ciérrelo.</p>}
      <div className="acciones">
        <button className="secundario" onClick={() => setPanel(panel === "mov" ? null : "mov")}>Ingreso / retiro</button>
        <button className="secundario" disabled={cuentasAbiertas > 0} title={cuentasAbiertas ? "Cierre primero las cuentas abiertas" : ""}
          onClick={() => setPanel(panel === "cierre" ? null : "cierre")}>Cerrar turno</button>
      </div>
      {panel === "mov" && (
        <form onSubmit={movimiento} className="fila">
          <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
            <option value="RET">Retiro</option>
            <option value="ING">Ingreso</option>
          </select>
          <input type="number" min="1" required value={valor} onChange={(e) => setValor(e.target.value)} placeholder="Valor" />
          <input required value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Motivo" />
          <button>Registrar</button>
        </form>
      )}
      {panel === "cierre" && (
        <form onSubmit={cerrar} className="fila">
          <p className="ayuda">Cuente el efectivo de la caja y escriba el total. El sistema le mostrará la diferencia después.</p>
          <input type="number" min="0" required value={valor} onChange={(e) => setValor(e.target.value)} placeholder="Efectivo contado" />
          <input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Observación (opcional)" />
          <button>Cerrar turno</button>
        </form>
      )}
    </div>
  );
}
