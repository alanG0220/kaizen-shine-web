import { useState, type FormEvent } from "react";
import { ArrowRight, CheckCircle2, Mail, MapPin, MessageCircle, Phone } from "lucide-react";
import { API_URL, EMPRESA, whatsappLink } from "../config";

type Estado = "listo" | "enviando" | "enviado" | "error";

export function Contacto() {
  const [f, setF] = useState({ nombre: "", empresa: "", correo: "", telefono: "", mensaje: "", autoriza: false, web: "" });
  const [estado, setEstado] = useState<Estado>("listo");
  const [error, setError] = useState("");

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setEstado("enviando");
    setError("");
    try {
      const r = await fetch(`${API_URL}/api/publico/contacto/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(f),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "No se pudo enviar");
      setEstado("enviado");
    } catch (err) {
      // Un TypeError es falta de conexión con el servidor: mensaje claro en español
      setError(err instanceof TypeError || !(err instanceof Error) ? "No pudimos conectarnos en este momento" : err.message);
      setEstado("error");
    }
  }

  const textoWhatsApp = `Hola Kaizen BG, soy ${f.nombre || "…"}${f.empresa ? ` de ${f.empresa}` : ""}. ${f.mensaje}`;
  const campo = "mt-1 w-full rounded-md border border-linea bg-white px-3 py-2.5 text-sm focus:border-azul focus:outline-none";

  return (
    <section id="contacto" className="py-20 md:py-28">
      <div className="contenedor">
        <div className="mx-auto max-w-3xl text-center">
          <div className="barra mx-auto mb-4 h-1 w-20 rounded-full" aria-hidden="true" />
          <p className="etiqueta">Contacto</p>
          <h2 className="mt-3 text-3xl font-bold md:text-5xl">Hablemos de su empresa</h2>
          <p className="mt-4 text-gris md:text-lg">Asesoría inicial sin costo. Le respondemos en menos de 24 horas hábiles.</p>
        </div>
        <div className="mt-14 grid gap-10 lg:grid-cols-5">
          <div className="space-y-4 lg:col-span-2">
            {[
              { i: Phone, t: "Teléfono", v: EMPRESA.telefono, h: `tel:${EMPRESA.telefonoLink}` },
              { i: MessageCircle, t: "WhatsApp", v: "Escríbanos ahora", h: whatsappLink() },
              { i: Mail, t: "Correo", v: EMPRESA.correo, h: `mailto:${EMPRESA.correo}` },
              { i: MapPin, t: "Oficina", v: EMPRESA.direccion, h: EMPRESA.mapa },
            ].map((c) => (
              <a key={c.t} href={c.h} target={c.h.startsWith("http") ? "_blank" : undefined} rel="noopener noreferrer"
                className="flex items-start gap-4 rounded-xl border border-linea bg-white p-5 transition hover:border-azul">
                <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-azul/10 text-azul"><c.i className="h-5 w-5" /></div>
                <div><div className="text-xs uppercase tracking-wider text-gris">{c.t}</div><div className="mt-0.5 font-semibold break-all">{c.v}</div></div>
              </a>
            ))}
          </div>

          <div className="rounded-2xl border border-linea bg-white p-7 shadow-xl shadow-black/5 md:p-8 lg:col-span-3">
            {estado === "enviado" ? (
              <div className="flex h-full flex-col items-center justify-center py-12 text-center">
                <CheckCircle2 className="h-14 w-14 text-acento" />
                <h3 className="mt-4 text-2xl font-bold">¡Gracias, {f.nombre.split(" ")[0]}!</h3>
                <p className="mt-2 max-w-sm text-gris">Recibimos su solicitud y le escribiremos pronto. Le enviamos una copia a {f.correo}.</p>
              </div>
            ) : (
              <form onSubmit={enviar} noValidate={false}>
                <h3 className="text-2xl font-bold">Solicite su asesoría</h3>
                <div className="mt-6 grid gap-4 sm:grid-cols-2">
                  <label className="text-sm font-medium">Nombre completo
                    <input className={campo} required maxLength={100} value={f.nombre} onChange={(e) => setF({ ...f, nombre: e.target.value })} autoComplete="name" />
                  </label>
                  <label className="text-sm font-medium">Empresa
                    <input className={campo} maxLength={120} value={f.empresa} onChange={(e) => setF({ ...f, empresa: e.target.value })} autoComplete="organization" />
                  </label>
                  <label className="text-sm font-medium">Correo
                    <input className={campo} type="email" required maxLength={120} value={f.correo} onChange={(e) => setF({ ...f, correo: e.target.value })} autoComplete="email" />
                  </label>
                  <label className="text-sm font-medium">Teléfono
                    <input className={campo} type="tel" required maxLength={20} value={f.telefono} onChange={(e) => setF({ ...f, telefono: e.target.value })} autoComplete="tel" />
                  </label>
                </div>
                <label className="mt-4 block text-sm font-medium">¿En qué le podemos ayudar?
                  <textarea className={campo} required maxLength={1000} rows={4} value={f.mensaje} onChange={(e) => setF({ ...f, mensaje: e.target.value })}
                    placeholder="Cuéntenos sobre su empresa: sector, número de sedes, programa contable…" />
                </label>
                {/* Campo trampa contra robots: las personas no lo ven */}
                <input type="text" name="web" tabIndex={-1} autoComplete="off" value={f.web} onChange={(e) => setF({ ...f, web: e.target.value })}
                  className="absolute -left-[9999px] h-0 w-0 opacity-0" aria-hidden="true" />
                <label className="mt-5 flex items-start gap-3 text-sm text-gris">
                  <input type="checkbox" required checked={f.autoriza} onChange={(e) => setF({ ...f, autoriza: e.target.checked })} className="mt-1 h-4 w-4 accent-acento" />
                  <span>
                    Autorizo a Kaizen BG S.A.S. a tratar mis datos para responder esta solicitud, según su{" "}
                    <a href="/privacidad" target="_blank" className="font-medium text-acento underline">política de tratamiento de datos</a>.
                  </span>
                </label>
                <button type="submit" disabled={estado === "enviando"} className="boton-primario mt-6 w-full py-3.5 disabled:opacity-60">
                  {estado === "enviando" ? "Enviando…" : <>Enviar solicitud <ArrowRight className="h-4 w-4" /></>}
                </button>
                {estado === "error" && (
                  <p className="mt-4 text-sm text-acento">
                    {error}. Puede escribirnos directamente por{" "}
                    <a className="font-semibold underline" href={whatsappLink(textoWhatsApp)} target="_blank" rel="noopener noreferrer">WhatsApp</a>.
                  </p>
                )}
              </form>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
