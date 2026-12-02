import { useEffect, useState, type ReactNode } from "react";
import { LogIn, Mail, MapPin, Menu, Phone, X } from "lucide-react";
import { APP_URL, EMPRESA, whatsappLink } from "../config";

/**
 * Logo provisional en texto. Cuando esté el archivo del logo, guardarlo en
 * web/public/logo-kaizen.svg (o .png) y poner USAR_IMAGEN = true.
 */
const USAR_IMAGEN = false;

export function Logo({ claro = true }: { claro?: boolean }) {
  if (USAR_IMAGEN) {
    return <img src="/logo-kaizen.svg" alt="Kaizen GB S.A.S." className="h-11 w-auto" width={180} height={44} />;
  }
  return (
    <span className="flex items-center gap-2.5" aria-label="Kaizen GB S.A.S.">
      <svg viewBox="0 0 32 32" className="h-8 w-8" aria-hidden="true">
        <rect x="6" y="6" width="20" height="20" transform="rotate(45 16 16)" fill="none" stroke="currentColor" strokeWidth="2.5" className="text-carmesi" />
        <rect x="11" y="11" width="10" height="10" transform="rotate(45 16 16)" className="fill-carmesi" />
      </svg>
      <span className={`font-display text-xl font-bold tracking-tight ${claro ? "text-hueso" : "text-tinta"}`}>
        Kaizen <span className="text-carmesi">GB</span>
      </span>
    </span>
  );
}

const ENLACES = [
  { href: "/#nosotros", label: "Nosotros" },
  { href: "/#servicios", label: "Servicios" },
  { href: "/#plataforma", label: "Plataforma" },
  { href: "/#sectores", label: "Sectores" },
  { href: "/#contacto", label: "Contacto" },
];

export function Encabezado() {
  const [abierto, setAbierto] = useState(false);
  const [desplazado, setDesplazado] = useState(false);
  useEffect(() => {
    const f = () => setDesplazado(window.scrollY > 8);
    f();
    window.addEventListener("scroll", f, { passive: true });
    return () => window.removeEventListener("scroll", f);
  }, []);

  return (
    <header className={`sticky top-0 z-40 border-b transition-colors ${desplazado ? "border-tinta-3 bg-tinta/95 backdrop-blur" : "border-transparent bg-tinta"}`}>
      <div className="contenedor flex h-16 items-center justify-between md:h-20">
        <a href="/" className="shrink-0"><Logo /></a>
        <nav className="hidden items-center gap-7 lg:flex" aria-label="Principal">
          {ENLACES.map((l) => (
            <a key={l.href} href={l.href} className="text-sm font-medium text-hueso/75 transition-colors hover:text-hueso">{l.label}</a>
          ))}
        </nav>
        <div className="hidden items-center gap-3 lg:flex">
          <a href={APP_URL} className="boton px-4 py-2 text-sm text-hueso/85 hover:text-hueso">
            <LogIn className="h-4 w-4" /> Ingresar
          </a>
          <a href="/#contacto" className="boton-primario px-5 py-2.5 text-sm">Solicitar asesoría</a>
        </div>
        <button aria-label={abierto ? "Cerrar menú" : "Abrir menú"} aria-expanded={abierto} onClick={() => setAbierto(!abierto)} className="text-hueso lg:hidden">
          {abierto ? <X /> : <Menu />}
        </button>
      </div>
      {abierto && (
        <nav className="border-t border-tinta-3 bg-tinta px-5 pb-5 lg:hidden" aria-label="Menú móvil">
          {ENLACES.map((l) => (
            <a key={l.href} href={l.href} onClick={() => setAbierto(false)} className="block py-3 text-hueso/90">{l.label}</a>
          ))}
          <div className="mt-3 grid grid-cols-2 gap-3">
            <a href={APP_URL} className="boton-borde py-2.5 text-sm"><LogIn className="h-4 w-4" /> Ingresar</a>
            <a href="/#contacto" onClick={() => setAbierto(false)} className="boton-primario py-2.5 text-sm">Asesoría</a>
          </div>
        </nav>
      )}
    </header>
  );
}

function Red({ href, label, children }: { href: string; label: string; children: ReactNode }) {
  if (!href) return null;
  return (
    <a href={href} aria-label={label} target="_blank" rel="noopener noreferrer"
      className="flex h-10 w-10 items-center justify-center rounded-full border border-tinta-3 text-hueso/80 transition hover:border-carmesi hover:bg-carmesi hover:text-white">
      {children}
    </a>
  );
}

export function Pie() {
  const { redes } = EMPRESA;
  const hayRedes = redes.facebook || redes.instagram || redes.linkedin;
  return (
    <footer className="bg-tinta text-hueso">
      <div className="contenedor grid gap-10 py-14 md:grid-cols-4">
        <div className="md:col-span-2">
          <Logo />
          <p className="mt-4 max-w-sm text-sm text-hueso/65">
            Firma de consultoría contable y financiera con más de 20 años impulsando la eficiencia de las empresas en Colombia.
          </p>
          {hayRedes && (
            <div className="mt-5 flex gap-3">
              <Red href={redes.facebook} label="Facebook">f</Red>
              <Red href={redes.instagram} label="Instagram">ig</Red>
              <Red href={redes.linkedin} label="LinkedIn">in</Red>
            </div>
          )}
        </div>
        <div>
          <h2 className="mb-4 font-sans text-sm font-semibold uppercase tracking-wider text-hueso/50">Enlaces</h2>
          <ul className="space-y-2 text-sm text-hueso/75">
            {ENLACES.map((l) => <li key={l.href}><a href={l.href} className="hover:text-hueso">{l.label}</a></li>)}
            <li><a href={APP_URL} className="hover:text-hueso">Ingresar a la plataforma</a></li>
            <li><a href="/privacidad" className="hover:text-hueso">Política de tratamiento de datos</a></li>
          </ul>
        </div>
        <div>
          <h2 className="mb-4 font-sans text-sm font-semibold uppercase tracking-wider text-hueso/50">Contacto</h2>
          <ul className="space-y-3 text-sm text-hueso/75">
            <li className="flex gap-2"><Phone className="mt-0.5 h-4 w-4 shrink-0 text-carmesi" /><a href={`tel:${EMPRESA.telefonoLink}`} className="hover:text-hueso">{EMPRESA.telefono}</a></li>
            <li className="flex gap-2"><Mail className="mt-0.5 h-4 w-4 shrink-0 text-carmesi" /><a href={`mailto:${EMPRESA.correo}`} className="break-all hover:text-hueso">{EMPRESA.correo}</a></li>
            <li className="flex gap-2"><MapPin className="mt-0.5 h-4 w-4 shrink-0 text-carmesi" />{EMPRESA.direccion}</li>
          </ul>
        </div>
      </div>
      <div className="border-t border-tinta-3">
        <div className="contenedor flex flex-col gap-2 py-6 text-xs text-hueso/45 md:flex-row md:justify-between">
          <span>© {new Date().getFullYear()} {EMPRESA.nombre} Todos los derechos reservados.</span>
          <a href="/privacidad" className="hover:text-hueso">Tratamiento de datos personales (Ley 1581 de 2012)</a>
        </div>
      </div>
    </footer>
  );
}

export function BotonWhatsApp() {
  return (
    <a href={whatsappLink()} target="_blank" rel="noopener noreferrer" aria-label="Escribir por WhatsApp"
      className="fixed bottom-5 right-5 z-50 flex h-14 w-14 items-center justify-center rounded-full bg-[#25D366] text-white shadow-lg shadow-black/25 transition hover:scale-105">
      <svg viewBox="0 0 24 24" className="h-7 w-7" fill="currentColor" aria-hidden="true">
        <path d="M.057 24l1.687-6.163a11.867 11.867 0 01-1.587-5.946C.16 5.335 5.495 0 12.05 0a11.817 11.817 0 018.413 3.488 11.824 11.824 0 013.48 8.414c-.003 6.557-5.338 11.892-11.893 11.892a11.9 11.9 0 01-5.688-1.448L.057 24zm6.597-3.807c1.676.995 3.276 1.591 5.392 1.592 5.448 0 9.886-4.434 9.889-9.885.002-5.462-4.415-9.89-9.881-9.892-5.452 0-9.887 4.434-9.889 9.884a9.86 9.86 0 001.51 5.26l-.999 3.648 3.978-1.607zm11.387-5.464c-.074-.124-.272-.198-.57-.347-.297-.149-1.758-.868-2.031-.967-.272-.099-.47-.149-.669.149-.198.297-.768.967-.941 1.165-.173.198-.347.223-.644.074-.297-.149-1.255-.462-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.297-.347.446-.521.151-.172.2-.296.3-.495.099-.198.05-.372-.025-.521-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.501-.669-.51l-.57-.01c-.198 0-.52.074-.792.372s-1.04 1.016-1.04 2.479 1.065 2.876 1.213 3.074c.149.198 2.095 3.2 5.076 4.487.709.306 1.263.489 1.694.626.712.227 1.36.195 1.872.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413z" />
      </svg>
    </a>
  );
}
