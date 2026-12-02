import {
  ArrowRight, Award, BarChart3, Building2, Calculator, CheckCircle2, ChefHat, ClipboardCheck, Coffee,
  FileCheck2, Gauge, HeartHandshake, Hotel, Layers, MessageCircle, Package, Receipt, RefreshCw,
  Sparkles, Target, TrendingUp, Users, UtensilsCrossed, Wallet, Wine,
} from "lucide-react";
import fondo from "../assets/hero-bg.webp";
import { APP_URL, whatsappLink } from "../config";

function Titulo({ etiqueta, titulo, texto, oscuro = false }: { etiqueta: string; titulo: string; texto?: string; oscuro?: boolean }) {
  return (
    <div className="mx-auto max-w-3xl text-center">
      <p className={`etiqueta ${oscuro ? "!text-azul-brillo" : ""}`}>{etiqueta}</p>
      <h2 className={`mt-3 text-3xl font-bold md:text-5xl ${oscuro ? "text-hueso" : ""}`}>{titulo}</h2>
      {texto && <p className={`mt-4 md:text-lg ${oscuro ? "text-hueso/80" : "text-gris"}`}>{texto}</p>}
    </div>
  );
}

export function Portada() {
  return (
    <section id="inicio" className="relative overflow-hidden bg-tinta text-hueso">
      <img src={fondo} alt="" aria-hidden="true" className="absolute inset-0 h-full w-full object-cover opacity-50" fetchPriority="high" />
      <div className="absolute inset-0 bg-gradient-to-r from-tinta via-tinta/90 to-tinta/30" aria-hidden="true" />
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_bottom_left,rgba(36,108,180,0.35),transparent_60%)]" aria-hidden="true" />
      <div className="contenedor relative py-24 md:py-36">
        <div className="max-w-3xl">
          <p className="mb-6 inline-flex items-center gap-2 rounded-full border border-carmesi/40 bg-carmesi/10 px-4 py-1.5 text-xs font-medium uppercase tracking-wider text-hueso/90">
            <span className="h-1.5 w-1.5 rounded-full bg-carmesi" /> Consultoría contable y financiera · Bogotá
          </p>
          <h1 className="text-4xl leading-[1.08] font-bold sm:text-5xl md:text-6xl lg:text-7xl">
            Más de <span className="text-carmesi">20 años</span> impulsando la eficiencia financiera de las empresas.
          </h1>
          <p className="mt-6 max-w-2xl text-lg text-hueso/75 md:text-xl">
            Contabilidad, auditoría y control de costos, ahora con plataforma propia: sus facturas de la DIAN causadas y sus costos al día.
          </p>
          <div className="mt-10 flex flex-col gap-3 sm:flex-row">
            <a href="#contacto" className="boton-primario px-7 py-3.5">Solicitar asesoría <ArrowRight className="h-4 w-4" /></a>
            <a href={whatsappLink()} target="_blank" rel="noopener noreferrer" className="boton-borde px-7 py-3.5">
              <MessageCircle className="h-4 w-4" /> Escribir por WhatsApp
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}

export function Cifras() {
  // PENDIENTE confirmar con Carlos: la página publicada dice "+30 empresas"; la versión del repositorio decía "+150".
  const items = [
    { valor: "+20", texto: "años de experiencia" },
    { valor: "100%", texto: "cumplimiento normativo" },
    { valor: "+30", texto: "empresas que confían en nosotros" },
    { valor: "2", texto: "programas contables: SIIGO y World Office" },
  ];
  return (
    <section className="border-b border-linea bg-white" aria-label="Cifras">
      <div className="contenedor grid grid-cols-2 gap-8 py-12 md:grid-cols-4">
        {items.map((s) => (
          <div key={s.texto} className="text-center">
            <div className="metal-texto font-display text-4xl font-bold md:text-5xl">{s.valor}</div>
            <div className="mt-1 text-xs uppercase tracking-wider text-gris md:text-sm">{s.texto}</div>
          </div>
        ))}
      </div>
    </section>
  );
}

export function Nosotros() {
  const bloques = [
    { t: "Misión", d: "Brindar servicios contables y financieros de alto nivel que impulsen el crecimiento sostenible de nuestros clientes." },
    { t: "Visión", d: "Ser la firma de referencia en Colombia en auditoría, control de costos y asesoría financiera." },
    { t: "Valores", d: "Integridad, compromiso, excelencia técnica y orientación a resultados." },
    { t: "Método", d: "Mejora continua, tecnología propia y atención cercana al cliente." },
  ];
  return (
    <section id="nosotros" className="py-20 md:py-28">
      <div className="contenedor grid items-center gap-12 lg:grid-cols-2">
        <div>
          <p className="etiqueta">Quiénes somos</p>
          <h2 className="mt-3 text-3xl font-bold md:text-5xl">Filosofía <span className="text-carmesi">Kaizen</span>: mejora continua aplicada a cada cifra.</h2>
          <p className="mt-6 text-gris md:text-lg">
            En <strong className="text-tinta">Kaizen GB S.A.S.</strong> creemos que la excelencia financiera nace de pequeños cambios sostenidos.
            Inspirados en la filosofía japonesa <em>kaizen</em>, aplicamos mejora continua a cada proceso contable, cada auditoría y cada decisión que acompañamos.
          </p>
          <ul className="mt-8 grid gap-3 sm:grid-cols-2">
            {["Profesionalismo certificado", "Confianza y transparencia", "Eficiencia operativa", "Calidad garantizada"].map((v) => (
              <li key={v} className="flex items-center gap-3"><CheckCircle2 className="h-5 w-5 text-carmesi" /><span className="font-medium">{v}</span></li>
            ))}
          </ul>
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {bloques.map((b) => (
            <div key={b.t} className="rounded-xl border border-linea bg-white p-6">
              <h3 className="text-xl font-bold text-azul">{b.t}</h3>
              <p className="mt-2 text-sm text-gris">{b.d}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

const SERVICIOS = [
  { i: ClipboardCheck, t: "Auditoría contable", d: "Revisión integral de estados financieros con rigor técnico y cumplimiento NIIF." },
  { i: Calculator, t: "Auditoría y control de costos", d: "Análisis de la estructura de costos para encontrar desviaciones y oportunidades." },
  { i: Receipt, t: "Administración contable", d: "Contabilidad completa y ordenada bajo estándares colombianos." },
  { i: Wallet, t: "Gestión tributaria", d: "Cumplimiento, planeación y optimización fiscal ante la DIAN." },
  { i: Users, t: "Nómina", d: "Liquidación de nómina, prestaciones sociales y aportes, con nómina electrónica." },
  { i: TrendingUp, t: "Presupuestos y análisis", d: "Presupuestos, proyecciones y análisis para decidir con información." },
  { i: Package, t: "Control de inventarios", d: "Control para reducir mermas y optimizar el capital de trabajo." },
  { i: BarChart3, t: "Informes financieros", d: "Reportes claros y oportunos del desempeño real de su negocio." },
];

export function Servicios() {
  return (
    <section id="servicios" className="bg-hueso-2 py-20 md:py-28">
      <div className="contenedor">
        <Titulo etiqueta="Servicios" titulo="Soluciones financieras integrales" texto="Todo lo que su empresa necesita para tener la contabilidad, los impuestos y los costos bajo control." />
        <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {SERVICIOS.map((s) => (
            <article key={s.t} className="group rounded-xl border border-linea bg-white p-6 transition hover:-translate-y-0.5 hover:border-azul/40 hover:shadow-lg hover:shadow-black/5">
              <div className="mb-4 inline-flex h-11 w-11 items-center justify-center rounded-lg bg-azul/10 text-azul transition group-hover:bg-azul group-hover:text-white">
                <s.i className="h-5 w-5" />
              </div>
              <h3 className="text-lg font-bold">{s.t}</h3>
              <p className="mt-2 text-sm text-gris">{s.d}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}

const FUNCIONES = [
  { i: RefreshCw, t: "Facturas directo de la DIAN", d: "Sus facturas de compra llegan solas, sin descargar ni subir archivos." },
  { i: Sparkles, t: "Causación que aprende", d: "Cada aprobación enseña al sistema; los proveedores frecuentes se causan solos." },
  { i: UtensilsCrossed, t: "Costos de restaurante", d: "Costo de venta por punto, inventarios y cruce con su punto de venta." },
  { i: FileCheck2, t: "Eventos RADIAN", d: "Acuse, recibo y aceptación de facturas a crédito en lote, sin entrar al portal." },
  { i: Layers, t: "SIIGO y World Office", d: "Trabajamos sobre el programa contable que usted ya tiene." },
  { i: Gauge, t: "Información al día", d: "Lo que está causado, lo pendiente y los informes, en un solo lugar." },
];

export function Plataforma() {
  return (
    <section id="plataforma" className="relative overflow-hidden bg-azul-profundo py-20 text-hueso md:py-28">
      <div className="metal absolute inset-0 opacity-35" aria-hidden="true" />
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top_right,rgba(180,228,252,0.25),transparent_55%)]" aria-hidden="true" />
      <div className="contenedor relative">
        <Titulo oscuro etiqueta="Plataforma Kaizen" titulo="Tecnología propia al servicio de su contabilidad"
          texto="Nuestro equipo trabaja con una plataforma desarrollada por Kaizen. Usted recibe su información más rápido y con menos errores." />
        <div className="mt-14 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {FUNCIONES.map((f) => (
            <article key={f.t} className="rounded-xl border border-white/15 bg-white/8 p-6 backdrop-blur">
              <div className="metal mb-4 inline-flex h-11 w-11 items-center justify-center rounded-lg text-white shadow-md shadow-black/20"><f.i className="h-5 w-5" /></div>
              <h3 className="text-xl font-bold">{f.t}</h3>
              <p className="mt-2 text-sm text-hueso/80">{f.d}</p>
            </article>
          ))}
        </div>
        <div className="mt-12 text-center">
          <a href={APP_URL} className="boton-borde">¿Ya es cliente? Ingrese a la plataforma <ArrowRight className="h-4 w-4" /></a>
        </div>
      </div>
    </section>
  );
}

export function Sectores() {
  const s = [
    { i: UtensilsCrossed, t: "Restaurantes" }, { i: Coffee, t: "Cafeterías" }, { i: Wine, t: "Bares" },
    { i: Hotel, t: "Hoteles" }, { i: ChefHat, t: "Cadenas y franquicias" }, { i: Building2, t: "Otros sectores" },
  ];
  return (
    <section id="sectores" className="py-20 md:py-28">
      <div className="contenedor">
        <Titulo etiqueta="Sectores" titulo="Expertos donde el costo marca la diferencia" texto="Nos especializamos en negocios de alta rotación, en especial el sector gastronómico." />
        <div className="mt-14 grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-6">
          {s.map((x) => (
            <div key={x.t} className="flex flex-col items-center gap-3 rounded-xl border border-linea bg-white p-6 text-center">
              <div className="flex h-14 w-14 items-center justify-center rounded-full bg-azul/10 text-azul"><x.i className="h-7 w-7" /></div>
              <div className="text-sm font-semibold">{x.t}</div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

export function PorQue() {
  const r = [
    { i: Award, t: "Más de 20 años", d: "Trayectoria atendiendo empresas de diversos sectores en Colombia." },
    { i: HeartHandshake, t: "Atención personalizada", d: "Soluciones a la medida de cada operación." },
    { i: Target, t: "Especialistas en costos", d: "Estructuras de costos para sectores de alta rotación." },
    { i: TrendingUp, t: "Optimización financiera", d: "Procesos enfocados en rentabilidad y eficiencia." },
    { i: BarChart3, t: "Apoyo en decisiones", d: "Información clara y oportuna para la gerencia." },
    { i: Sparkles, t: "Mejora continua", d: "La filosofía Kaizen en cada proceso y cada reporte." },
  ];
  return (
    <section id="porque" className="bg-hueso-2 py-20 md:py-28">
      <div className="contenedor">
        <Titulo etiqueta="¿Por qué elegirnos?" titulo="La diferencia Kaizen GB" />
        <div className="mt-14 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {r.map((x) => (
            <div key={x.t} className="flex gap-4 rounded-xl border border-linea bg-white p-6">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-tinta text-azul-claro"><x.i className="h-5 w-5" /></div>
              <div><h3 className="text-lg font-bold">{x.t}</h3><p className="mt-1 text-sm text-gris">{x.d}</p></div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
