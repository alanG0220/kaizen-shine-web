import QRCode from "qrcode";
import { useEffect, useState } from "react";
import { api, descargar, enviar, pasoSegundoFactor } from "./api";
import "./estilos/seguridad.css";
import { fechaLocal } from "./fechas";

/** QR + código para activar el segundo factor. Con `desafio` funciona antes de tener sesión (login). */
export function ActivarSegundoFactor({ desafio, alTerminar }) {
  const [datos, setDatos] = useState(null);
  const [qr, setQr] = useState("");
  const [codigo, setCodigo] = useState("");
  const [respaldo, setRespaldo] = useState(null);
  const [error, setError] = useState("");
  const llamar = (paso, cuerpo) => (desafio ? pasoSegundoFactor(paso, { ...cuerpo, desafio }) : enviar(`/api/auth/2fa/${paso}/`, cuerpo));

  useEffect(() => {
    llamar("iniciar", {}).then(async (d) => {
      setDatos(d);
      setQr(await QRCode.toDataURL(d.uri, { margin: 1, width: 200 }));
    }).catch((e) => setError(e.message));
  }, []);

  async function activar(e) {
    e.preventDefault();
    setError("");
    try {
      setRespaldo((await llamar("activar", { codigo })).codigos_respaldo);
    } catch (err) {
      setError(err.message);
    }
  }

  if (respaldo)
    return (
      <div className="segundo-factor">
        <h3>✅ Segundo factor activado</h3>
        <p>Guarde estos <b>códigos de respaldo</b> en un lugar seguro. Cada uno sirve una sola vez si pierde el celular. No se volverán a mostrar.</p>
        <div className="codigos">{respaldo.map((c) => <code key={c}>{c.slice(0, 4)} {c.slice(4)}</code>)}</div>
        <button onClick={alTerminar}>Ya los guardé</button>
      </div>
    );
  return (
    <form className="segundo-factor" onSubmit={activar}>
      <h3>Active el segundo factor</h3>
      <ol>
        <li>Instale en su celular Google Authenticator o Microsoft Authenticator.</li>
        <li>Escanee este código QR con la app.</li>
        <li>Escriba el código de 6 dígitos que aparece.</li>
      </ol>
      {qr ? <img src={qr} alt="Código QR para la app de autenticación" width="200" height="200" /> : !error && <p className="sub">Generando…</p>}
      {datos && <p className="sub">¿No puede escanear? Escriba esta clave en la app: <code>{datos.secreto.match(/.{1,4}/g).join(" ")}</code></p>}
      <input inputMode="numeric" autoComplete="one-time-code" maxLength="6" placeholder="000000" value={codigo}
        onChange={(e) => setCodigo(e.target.value.replace(/\D/g, ""))} required />
      {error && <p className="error">{error}</p>}
      <button disabled={codigo.length !== 6}>Activar</button>
    </form>
  );
}

/** Segundo paso del login: código de la app o uno de respaldo. */
export function VerificarSegundoFactor({ desafio, alEntrar, volver }) {
  const [codigo, setCodigo] = useState("");
  const [error, setError] = useState("");
  async function enviarCodigo(e) {
    e.preventDefault();
    setError("");
    try {
      const r = await pasoSegundoFactor("verificar", { desafio, codigo });
      alEntrar(r.aviso);
    } catch (err) {
      setError(err.message);
    }
  }
  return (
    <form className="segundo-factor" onSubmit={enviarCodigo}>
      <h3>Código de verificación</h3>
      <p className="sub">Escriba el código de 6 dígitos de su app de autenticación, o un código de respaldo de 8 dígitos.</p>
      <input autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength="9" placeholder="000000" value={codigo}
        onChange={(e) => setCodigo(e.target.value.replace(/[^\d ]/g, ""))} required />
      {error && <p className="error">{error}</p>}
      <button disabled={codigo.replace(/\D/g, "").length < 6}>Entrar</button>
      <button type="button" className="secundario" onClick={volver}>Volver</button>
    </form>
  );
}

/** Pestaña Seguridad: estado del segundo factor y respaldo de la empresa (administradores). */
export default function Seguridad({ empresa, yo }) {
  const [estado, setEstado] = useState(null);
  const [activando, setActivando] = useState(false);
  const [codigo, setCodigo] = useState("");
  const [mensaje, setMensaje] = useState(null);
  const cargar = () => api("/api/auth/2fa/").then(setEstado).catch((e) => setMensaje({ error: e.message }));
  useEffect(() => { cargar(); }, []);
  const administra = empresa?.rol === "Administrador";

  async function desactivar(e) {
    e.preventDefault();
    try {
      await enviar("/api/auth/2fa/desactivar/", { codigo });
      setMensaje({ ok: "Segundo factor desactivado." });
      setCodigo("");
      cargar();
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }
  async function respaldo() {
    setMensaje(null);
    try {
      const datos = await api("/api/seguridad/respaldo/");
      const url = URL.createObjectURL(new Blob([JSON.stringify(datos)], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `respaldo-${empresa.nit || empresa.id}-${fechaLocal()}.json`;
      a.click();
      URL.revokeObjectURL(url);
      setMensaje({ ok: `Respaldo de ${empresa.razon_social} descargado: ${datos.objetos.length} registros.` });
    } catch (err) {
      setMensaje({ error: err.message });
    }
  }

  return (
    <section className="seguridad">
      <h2>Seguridad</h2>
      {mensaje?.error && <p className="error">{mensaje.error}</p>}
      {mensaje?.ok && <p className="aviso-ok">{mensaje.ok}</p>}
      <div className="tarjeta">
        <h3>Segundo factor de autenticación</h3>
        {!estado ? <p className="sub">Cargando…</p> : estado.activo ? (
          <>
            <p>✅ Activo desde {new Date(estado.activado).toLocaleDateString("es-CO")}. Le quedan <b>{estado.codigos_respaldo}</b> códigos de respaldo.</p>
            {estado.exigido ? <p className="sub">Su organización lo exige: no se puede desactivar.</p> : (
              <form className="fila" onSubmit={desactivar}>
                <input inputMode="numeric" maxLength="8" placeholder="Código actual" value={codigo} onChange={(e) => setCodigo(e.target.value.replace(/\D/g, ""))} />
                <button className="secundario" disabled={codigo.length < 6}>Desactivar</button>
              </form>
            )}
          </>
        ) : activando ? (
          <ActivarSegundoFactor alTerminar={() => (setActivando(false), cargar())} />
        ) : (
          <>
            <p>Protege su cuenta: además de la contraseña, al entrar se pide el código de su celular.{estado.exigido ? " Su organización lo exige." : ""}</p>
            <button onClick={() => setActivando(true)}>Activar segundo factor</button>
          </>
        )}
      </div>
      {administra && empresa && (
        <div className="tarjeta">
          <h3>Respaldo de {empresa.razon_social}</h3>
          <p className="sub">Descarga toda la información de la empresa (parametrización, documentos, ventas, inventario…) en un archivo. Guárdelo en un lugar seguro: contiene datos confidenciales.</p>
          <button className="secundario" onClick={respaldo}>Descargar respaldo</button>
          <RespaldosNocturnos empresa={empresa} setMensaje={setMensaje} />
        </div>
      )}
    </section>
  );
}

/** Respaldos que el servidor guarda solo cada noche (12:00 a. m.), cifrados: 30 días y el primero de cada mes por un año. */
function RespaldosNocturnos({ empresa, setMensaje }) {
  const [d, setD] = useState(null);
  useEffect(() => { api("/api/seguridad/respaldos/").then(setD).catch(() => setD({ respaldos: [] })); }, [empresa.id]);
  if (!d) return null;
  return (
    <div className="nocturnos">
      <h4>Respaldos automáticos</h4>
      <p className="sub">Cada noche a las 12:00 a. m. el servidor guarda un respaldo cifrado de la empresa. Se conservan los de los últimos
        30 días y el primero de cada mes durante un año.{d.configurado === false && " (Todavía no está programado en el servidor.)"}</p>
      {d.respaldos.length === 0 ? <p className="sub">Aún no hay respaldos automáticos.</p> : (
        <ul className="lista-respaldos">
          {d.respaldos.map((r) => (
            <li key={r.nombre}>
              {new Date(`${r.fecha}T00:00:00`).toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" })}
              <button className="enlace" onClick={() => descargar(`/api/seguridad/respaldos/${r.nombre}/`, `respaldo-${empresa.nit || empresa.id}-${r.fecha}.json`)
                .catch((e) => setMensaje({ error: e.message }))}>Descargar</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
