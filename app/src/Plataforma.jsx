import { useEffect, useState } from "react";
import { api } from "./api";
import "./estilos/plataforma.css";

const enviar = (ruta, metodo, datos) => api(ruta, { method: metodo, body: JSON.stringify(datos), sinEmpresa: true });

/** Organizaciones, empresas y usuarios: lo administra Kaizen (todas) o el administrador de cada organización (la suya). */
export default function Plataforma({ alCambiar }) {
  const [datos, setDatos] = useState(null);
  const [orgId, setOrgId] = useState(null);
  const [mensaje, setMensaje] = useState(null);
  const [formulario, setFormulario] = useState(null); // "org" | "empresa" | "usuario" | {usuario}
  const [marcadas, setMarcadas] = useState([]); // empresas elegidas para cambiar módulos en bloque

  const cargar = () => api("/api/plataforma/", { sinEmpresa: true }).then((r) => {
    setDatos(r);
    setOrgId((actual) => (r.organizaciones.some((o) => o.id === actual) ? actual : r.organizaciones[0]?.id ?? null));
  }).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []);
  if (!datos) return <p className="vacio">{mensaje?.error || "Cargando…"}</p>;

  const org = datos.organizaciones.find((o) => o.id === orgId);
  const listo = (texto) => {
    setFormulario(null);
    setMensaje({ ok: texto });
    cargar();
    alCambiar?.();
  };

  return (
    <section className="plataforma">
      <div className="barra-plataforma">
        {datos.organizaciones.length > 0 && (
          <label>Organización
            <select value={orgId ?? ""} onChange={(e) => (setOrgId(Number(e.target.value)), setFormulario(null))}>
              {datos.organizaciones.map((o) => <option key={o.id} value={o.id}>{o.nombre}{o.activa ? "" : " (suspendida)"}</option>)}
            </select>
          </label>
        )}
        {datos.plataforma && <button className="secundario" onClick={() => setFormulario("org")}>+ Organización</button>}
      </div>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}

      {formulario === "org" && <FormOrganizacion datos={datos} cerrar={() => setFormulario(null)} listo={listo} />}

      {!org ? (
        !formulario && (
          <div className="tarjeta bienvenida">
            <h3>Empecemos</h3>
            <p>Cree la organización de la firma (por ejemplo, Kaizen BG S.A.S.). Usted quedará como su administrador y luego podrá crear las empresas clientes y los usuarios.</p>
            {datos.plataforma && <button onClick={() => setFormulario("org")}>Crear la primera organización</button>}
          </div>
        )
      ) : (
        <>
          <div className="tarjeta resumen-org">
            <div><h3>{org.nombre}</h3><span className="sub">NIT {org.nit} · Plan {datos.planes.find((p) => p.id === org.plan)?.nombre}</span></div>
            <div className="cifras">
              <span><b>{org.empresas.length}</b> / {org.max_empresas} empresas</span>
              <span><b>{org.usuarios.length}</b> / {org.max_usuarios} usuarios</span>
              <span>{org.exigir_segundo_factor ? "Segundo factor obligatorio" : "Segundo factor opcional"}</span>
            </div>
            {datos.plataforma && <button className="secundario" onClick={() => setFormulario({ editarOrg: org })}>Editar</button>}
          </div>
          {formulario?.editarOrg && <FormOrganizacion datos={datos} org={formulario.editarOrg} cerrar={() => setFormulario(null)} listo={listo} />}

          <div className="tarjeta">
            <div className="barra"><h4>Empresas</h4><button onClick={() => setFormulario("empresa")}>+ Empresa</button></div>
            {formulario === "empresa" && <FormEmpresa datos={datos} org={org} cerrar={() => setFormulario(null)} listo={listo} />}
            {datos.plataforma && marcadas.length > 0 && (
              <ModulosEnBloque datos={datos} empresas={marcadas} limpiar={() => setMarcadas([])} listo={(t) => (setMarcadas([]), listo(t))} />
            )}
            {org.empresas.length === 0 ? <p className="sub">Aún no hay empresas.</p> : (
              <table className="tabla-plataforma">
                <thead><tr>
                  {datos.plataforma && <th><input type="checkbox" title="Elegir todas" checked={org.empresas.length > 0 && org.empresas.every((e) => marcadas.includes(e.id))}
                    onChange={(x) => setMarcadas(x.target.checked ? org.empresas.map((e) => e.id) : [])} /></th>}
                  <th>Empresa</th><th>Programa</th><th>Módulos</th><th>Estado</th></tr></thead>
                <tbody>
                  {org.empresas.map((e) => (
                    <tr key={e.id} className={e.activa ? "" : "inactiva"}>
                      {datos.plataforma && <td><input type="checkbox" checked={marcadas.includes(e.id)}
                        onChange={() => setMarcadas(marcadas.includes(e.id) ? marcadas.filter((x) => x !== e.id) : [...marcadas, e.id])} /></td>}
                      <td><b>{e.razon_social}</b><br /><small className="sub">NIT {e.nit}-{e.dv}</small></td>
                      <td>
                        <select value={e.programa_contable} title="Dónde lleva la contabilidad"
                          onChange={(x) => enviar(`/api/plataforma/empresas/${e.id}/`, "PATCH", { programa_contable: x.target.value })
                            .then(() => listo(`${e.razon_social}: programa contable actualizado.`)).catch((y) => setMensaje({ error: y.message }))}>
                          {datos.programas.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
                        </select>
                      </td>
                      <td>
                        {formulario?.modulosDe === e.id ? (
                          <EditarModulos datos={datos} empresa={e} cerrar={() => setFormulario(null)} listo={listo} />
                        ) : <>
                          {e.modulos.map((m) => datos.catalogo_modulos.find((c) => c.codigo === m)?.nombre || m).join(", ") || <span className="sub">Ninguno</span>}
                          {datos.plataforma && <> <button className="enlace" onClick={() => setFormulario({ modulosDe: e.id })}>Cambiar</button></>}
                        </>}
                      </td>
                      <td>
                        <button className="enlace" onClick={() => enviar(`/api/plataforma/empresas/${e.id}/`, "PATCH", { activa: !e.activa })
                          .then(() => listo(e.activa ? `${e.razon_social} desactivada.` : `${e.razon_social} activada.`)).catch((x) => setMensaje({ error: x.message }))}>
                          {e.activa ? "Activa · desactivar" : "Inactiva · activar"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="ayuda">Los módulos contratados se cambian con «Cambiar» en cada empresa, o marcando varias empresas para agregarles o quitarles módulos a la vez.
              Al pasar una empresa a «Kaizen (contabilidad propia)» se activa sola la Contabilidad.</p>
          </div>

          <div className="tarjeta">
            <div className="barra"><h4>Usuarios</h4><button onClick={() => setFormulario("usuario")}>+ Usuario</button></div>
            {(formulario === "usuario" || formulario?.usuario) && (
              <FormUsuario key={formulario?.usuario?.id || "nuevo"} datos={datos} org={org} usuario={formulario?.usuario}
                cerrar={() => setFormulario(null)} listo={listo} />
            )}
            <table className="tabla-plataforma">
              <thead><tr><th>Usuario</th><th>Tipo</th><th>Empresas</th><th /></tr></thead>
              <tbody>
                {org.usuarios.map((u) => (
                  <tr key={u.id} className={u.activo ? "" : "inactiva"}>
                    <td><b>{u.nombre || u.usuario}</b><br /><small className="sub">{u.usuario}{u.correo ? ` · ${u.correo}` : ""}</small></td>
                    <td>{u.tipo === "CLI" ? "Cliente" : u.admin_organizacion ? "Administrador" : "Personal de la firma"}</td>
                    <td>{u.admin_organizacion ? "Todas" : u.tipo === "CLI"
                      ? org.empresas.find((e) => e.id === u.empresa_cliente)?.razon_social
                      : u.accesos.map((a) => `${org.empresas.find((e) => e.id === a.empresa)?.razon_social} (${a.rol === "CON" ? "Contador" : "Auxiliar"})`).join(", ") || <span className="sub">Ninguna</span>}</td>
                    <td><button className="secundario" onClick={() => setFormulario({ usuario: u })}>Editar</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

function useEnvio(listo) {
  const [errores, setErrores] = useState({});
  const [enviando, setEnviando] = useState(false);
  const enviarForm = async (ruta, metodo, cuerpo, texto) => {
    setEnviando(true);
    setErrores({});
    try {
      await enviar(ruta, metodo, cuerpo);
      listo(texto);
    } catch (e) {
      setErrores({ ...(e.campos || {}), error: e.message });
    } finally {
      setEnviando(false);
    }
  };
  const error = (c) => errores[c] && <small className="error">{[].concat(errores[c]).join(" ")}</small>;
  return { enviarForm, error, errores, enviando };
}

function FormOrganizacion({ datos, org, cerrar, listo }) {
  const [f, setF] = useState(org ? { ...org } : { nombre: "", nit: "", plan: "PRUEBA", max_empresas: 5, max_usuarios: 5, exigir_segundo_factor: true });
  const { enviarForm, error, errores, enviando } = useEnvio(listo);
  const cuerpo = { nombre: f.nombre, nit: f.nit, plan: f.plan, max_empresas: Number(f.max_empresas), max_usuarios: Number(f.max_usuarios),
    exigir_segundo_factor: f.exigir_segundo_factor };
  return (
    <form className="tarjeta form-plataforma" onSubmit={(e) => (e.preventDefault(),
      org ? enviarForm(`/api/plataforma/organizaciones/${org.id}/`, "PATCH", cuerpo, "Organización actualizada.")
        : enviarForm("/api/plataforma/organizaciones/", "POST", cuerpo, `Se creó ${f.nombre}.`))}>
      <h4>{org ? `Editar ${org.nombre}` : "Nueva organización"}</h4>
      <div className="campos">
        <label>Nombre<input required value={f.nombre} onChange={(e) => setF({ ...f, nombre: e.target.value })} />{error("nombre")}</label>
        <label>NIT<input required value={f.nit} onChange={(e) => setF({ ...f, nit: e.target.value })} />{error("nit")}</label>
        <label>Plan<select value={f.plan} onChange={(e) => setF({ ...f, plan: e.target.value })}>{datos.planes.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select></label>
        <label>Máximo de empresas<input type="number" min="1" value={f.max_empresas} onChange={(e) => setF({ ...f, max_empresas: e.target.value })} /></label>
        <label>Máximo de usuarios<input type="number" min="1" value={f.max_usuarios} onChange={(e) => setF({ ...f, max_usuarios: e.target.value })} /></label>
        <label className="campo-si"><input type="checkbox" checked={f.exigir_segundo_factor} onChange={(e) => setF({ ...f, exigir_segundo_factor: e.target.checked })} />Exigir segundo factor a todos sus usuarios</label>
      </div>
      {errores.error && <p className="error">{errores.error}</p>}
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button><button disabled={enviando}>Guardar</button></div>
    </form>
  );
}

/** Agrega o quita módulos a varias empresas a la vez (solo Kaizen). */
function ModulosEnBloque({ datos, empresas, limpiar, listo }) {
  const [agregar, setAgregar] = useState([]);
  const [quitar, setQuitar] = useState([]);
  const [error, setError] = useState(null);
  const alternar = (lista, poner, otra, quitarDe) => (m) => {
    poner(lista.includes(m) ? lista.filter((x) => x !== m) : [...lista, m]);
    quitarDe(otra.filter((x) => x !== m));
  };
  const guardar = () => enviar("/api/plataforma/empresas/modulos/", "POST", { empresas, agregar, quitar })
    .then((r) => listo(`Módulos actualizados en ${r.empresas} empresas.`)).catch((x) => setError(x.message));
  return (
    <div className="modulos-bloque">
      <b>{empresas.length} empresas elegidas</b>
      <div><span className="sub">Agregar:</span> {datos.catalogo_modulos.map((m) => (
        <label key={m.codigo} className="campo-si"><input type="checkbox" checked={agregar.includes(m.codigo)}
          onChange={() => alternar(agregar, setAgregar, quitar, setQuitar)(m.codigo)} />{m.nombre}</label>))}</div>
      <div><span className="sub">Quitar:</span> {datos.catalogo_modulos.map((m) => (
        <label key={m.codigo} className="campo-si"><input type="checkbox" checked={quitar.includes(m.codigo)}
          onChange={() => alternar(quitar, setQuitar, agregar, setAgregar)(m.codigo)} />{m.nombre}</label>))}</div>
      {error && <p className="error">{error}</p>}
      <div className="acciones"><button type="button" className="secundario" onClick={limpiar}>Cancelar</button>
        <button type="button" disabled={!agregar.length && !quitar.length} onClick={guardar}>Aplicar</button></div>
    </div>
  );
}

/** Activa o desactiva los módulos contratados de una empresa existente (solo Kaizen). */
function EditarModulos({ datos, empresa, cerrar, listo }) {
  const [modulos, setModulos] = useState(empresa.modulos);
  const [error, setError] = useState(null);
  const alternar = (m) => setModulos(modulos.includes(m) ? modulos.filter((x) => x !== m) : [...modulos, m]);
  const guardar = () => enviar(`/api/plataforma/empresas/${empresa.id}/`, "PATCH", { modulos })
    .then(() => listo(`${empresa.razon_social}: módulos actualizados.`)).catch((x) => setError(x.message));
  return (
    <div className="editar-modulos">
      {datos.catalogo_modulos.map((m) => (
        <label key={m.codigo} className="campo-si"><input type="checkbox" checked={modulos.includes(m.codigo)} onChange={() => alternar(m.codigo)} />{m.nombre}</label>
      ))}
      {error && <p className="error">{error}</p>}
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button><button type="button" onClick={guardar}>Guardar</button></div>
    </div>
  );
}

function FormEmpresa({ datos, org, cerrar, listo }) {
  const [f, setF] = useState({ nit: "", dv: "", razon_social: "", programa_contable: "SIIGO", agente_retencion: true, gran_contribuyente: false,
    autorretenedor: false, regimen_simple: false, agente_retencion_iva: false, modulos: [], predeterminados: true });
  const [rut, setRut] = useState(null); // datos leídos del RUT
  const [leyendo, setLeyendo] = useState(false);
  const [errorRut, setErrorRut] = useState(null);
  const { enviarForm, error, errores, enviando } = useEnvio(listo);
  const alternar = (m) => setF({ ...f, modulos: f.modulos.includes(m) ? f.modulos.filter((x) => x !== m) : [...f.modulos, m] });
  const si = (k, texto) => <label className="campo-si"><input type="checkbox" checked={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.checked })} />{texto}</label>;

  async function leerRut(archivo) {
    if (!archivo) return;
    setLeyendo(true);
    setErrorRut(null);
    try {
      const cuerpo = new FormData();
      cuerpo.append("archivo", archivo);
      const d = await api("/api/plataforma/rut/", { method: "POST", body: cuerpo, sinEmpresa: true });
      setRut(d);
      setF((x) => ({ ...x, nit: d.nit, dv: d.dv, razon_social: d.razon_social, agente_retencion: d.agente_retencion,
        agente_retencion_iva: d.agente_retencion_iva, gran_contribuyente: d.gran_contribuyente,
        autorretenedor: d.autorretenedor, regimen_simple: d.regimen_simple }));
    } catch (e) {
      setRut(null);
      setErrorRut(e.message);
    } finally {
      setLeyendo(false);
    }
  }

  const cuerpo = () => ({ ...f, organizacion: org.id,
    ...(rut ? { responsabilidades: rut.responsabilidades.map((r) => r.codigo), datos_rut: rut } : {}) });
  return (
    <form className="form-plataforma" onSubmit={(e) => (e.preventDefault(),
      enviarForm("/api/plataforma/empresas/", "POST", cuerpo(), `Se creó ${f.razon_social}.`))}>
      <div className="rut-carga">
        <label className="boton-archivo">{leyendo ? "Leyendo RUT…" : rut ? "Leer otro RUT" : "Crear desde el RUT (PDF)"}
          <input type="file" accept="application/pdf" hidden disabled={leyendo} onChange={(e) => leerRut(e.target.files[0])} /></label>
        <span className="ayuda">El PDF que se descarga del portal de la DIAN (no escaneado). Solo se guardan los datos; el archivo no.</span>
      </div>
      {errorRut && <p className="error">{errorRut}</p>}
      {rut && (
        <div className="rut-resumen">
          {!rut.dv_valido && <p className="error">El dígito de verificación del RUT no coincide con el NIT: revise el documento.</p>}
          {rut.empresas_existentes.length > 0 && <p className="error">Ya existe una empresa con este NIT: {rut.empresas_existentes.map((e) => e.razon_social).join(", ")}.</p>}
          <dl>
            <dt>Dirección</dt><dd>{rut.direccion || "—"} · {rut.municipio.nombre} ({rut.municipio.codigo})</dd>
            <dt>Correo · teléfono</dt><dd>{rut.correo || "—"} · {rut.telefono || "—"}</dd>
            <dt>Actividades CIIU</dt><dd>{[rut.ciiu_principal, rut.ciiu_secundaria, ...rut.otras_actividades].filter(Boolean).join(" · ") || "—"}</dd>
            <dt>Representante legal</dt><dd>{rut.representante_legal.nombre || "—"}</dd>
            <dt>Fecha del RUT</dt><dd>{rut.fecha_formulario || "—"}</dd>
          </dl>
          <div className="responsabilidades">
            {rut.responsabilidades.map((r) => <span key={r.codigo} className="chip" title={r.nombre}>{r.codigo} · {r.nombre}</span>)}
          </div>
          <p className="ayuda">Las casillas de abajo se marcaron según las responsabilidades del RUT. Revíselas antes de crear la empresa.</p>
        </div>
      )}
      <div className="campos">
        <label>Razón social<input required value={f.razon_social} onChange={(e) => setF({ ...f, razon_social: e.target.value })} />{error("razon_social")}</label>
        <label>NIT (sin dígito)<input required inputMode="numeric" value={f.nit} onChange={(e) => setF({ ...f, nit: e.target.value.replace(/\D/g, "") })} />{error("nit")}</label>
        <label>DV (opcional: se calcula)<input maxLength={1} inputMode="numeric" value={f.dv} onChange={(e) => setF({ ...f, dv: e.target.value.replace(/\D/g, "") })} />{error("dv")}</label>
        <label>Programa contable<select value={f.programa_contable} onChange={(e) => setF({ ...f, programa_contable: e.target.value })}>{datos.programas.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select></label>
      </div>
      <div className="opciones">
        {si("agente_retencion", "Agente de retención")}{si("agente_retencion_iva", "Agente de retención de IVA")}
        {si("gran_contribuyente", "Gran contribuyente")}{si("autorretenedor", "Autorretenedor")}{si("regimen_simple", "Régimen simple")}
      </div>
      <h5>Módulos contratados</h5>
      <div className="opciones">
        {datos.catalogo_modulos.map((m) => (
          <label key={m.codigo} className="campo-si"><input type="checkbox" checked={f.modulos.includes(m.codigo)} onChange={() => alternar(m.codigo)} />{m.nombre}</label>
        ))}
      </div>
      {si("predeterminados", "Crear las retenciones legales y los tipos de documento predeterminados")}
      {errores.error && <p className="error">{errores.error}</p>}
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button><button disabled={enviando}>Crear empresa</button></div>
    </form>
  );
}

function FormUsuario({ datos, org, usuario, cerrar, listo }) {
  const [f, setF] = useState(usuario
    ? { ...usuario, nombre: usuario.nombre.split(" ")[0] || "", apellido: usuario.nombre.split(" ").slice(1).join(" "), accesos: usuario.accesos }
    : { usuario: "", clave: "", nombre: "", apellido: "", correo: "", tipo: "INT", admin_organizacion: false, empresa_cliente: "", accesos: [], activo: true });
  const { enviarForm, error, errores, enviando } = useEnvio(listo);
  const rolDe = (id) => f.accesos.find((a) => a.empresa === id)?.rol || "";
  const ponerRol = (id, rol) => setF({ ...f, accesos: [...f.accesos.filter((a) => a.empresa !== id), ...(rol ? [{ empresa: id, rol }] : [])] });

  function guardar(e) {
    e.preventDefault();
    const cuerpo = { nombre: f.nombre, apellido: f.apellido, correo: f.correo, tipo: f.tipo, activo: f.activo,
      admin_organizacion: f.tipo === "INT" && f.admin_organizacion,
      empresa_cliente: f.tipo === "CLI" ? Number(f.empresa_cliente) || null : null,
      accesos: f.tipo === "INT" && !f.admin_organizacion ? f.accesos : [] };
    if (usuario) enviarForm(`/api/plataforma/usuarios/${usuario.id}/`, "PATCH", cuerpo, "Usuario actualizado.");
    else enviarForm("/api/plataforma/usuarios/", "POST", { ...cuerpo, organizacion: org.id, usuario: f.usuario, clave: f.clave }, `Se creó el usuario ${f.usuario}.`);
  }
  return (
    <form className="form-plataforma" onSubmit={guardar}>
      <h4>{usuario ? `Editar ${usuario.usuario}` : "Nuevo usuario"}</h4>
      <div className="campos">
        {!usuario && <label>Usuario (para entrar)<input required autoComplete="off" value={f.usuario} onChange={(e) => setF({ ...f, usuario: e.target.value.trim() })} />{error("usuario")}</label>}
        {!usuario && <label>Clave inicial<input required type="password" autoComplete="new-password" value={f.clave} onChange={(e) => setF({ ...f, clave: e.target.value })} />{error("clave")}<small className="sub">La escribe y la entrega la persona responsable; mínimo 8 caracteres.</small></label>}
        <label>Nombres<input value={f.nombre} onChange={(e) => setF({ ...f, nombre: e.target.value })} /></label>
        <label>Apellidos<input value={f.apellido} onChange={(e) => setF({ ...f, apellido: e.target.value })} /></label>
        <label>Correo<input type="email" value={f.correo} onChange={(e) => setF({ ...f, correo: e.target.value })} />{error("correo")}</label>
        <label>Tipo<select value={f.tipo} onChange={(e) => setF({ ...f, tipo: e.target.value })}>
          <option value="INT">Personal de la firma</option><option value="CLI">Usuario de la empresa cliente</option></select></label>
      </div>
      {f.tipo === "INT" ? (
        <>
          <label className="campo-si"><input type="checkbox" checked={f.admin_organizacion} onChange={(e) => setF({ ...f, admin_organizacion: e.target.checked })} />Administrador de la organización (ve todas las empresas y crea usuarios)</label>
          {!f.admin_organizacion && (
            <div className="accesos">
              {org.empresas.map((e) => (
                <label key={e.id}>{e.razon_social}
                  <select value={rolDe(e.id)} onChange={(x) => ponerRol(e.id, x.target.value)}>
                    <option value="">Sin acceso</option>{datos.roles.map((r) => <option key={r.id} value={r.id}>{r.nombre}</option>)}
                  </select>
                </label>
              ))}
              {error("accesos")}
            </div>
          )}
        </>
      ) : (
        <label>Su empresa<select required value={f.empresa_cliente ?? ""} onChange={(e) => setF({ ...f, empresa_cliente: e.target.value })}>
          <option value="">Elija…</option>{org.empresas.map((e) => <option key={e.id} value={e.id}>{e.razon_social}</option>)}</select>{error("empresa_cliente")}</label>
      )}
      {usuario && <label className="campo-si"><input type="checkbox" checked={f.activo} onChange={(e) => setF({ ...f, activo: e.target.checked })} />Activo (puede entrar)</label>}
      {errores.error && <p className="error">{errores.error}</p>}
      <div className="acciones"><button type="button" className="secundario" onClick={cerrar}>Cancelar</button><button disabled={enviando}>Guardar</button></div>
    </form>
  );
}
