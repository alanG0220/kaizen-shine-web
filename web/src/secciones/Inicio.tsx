import {
  ArrowRight, Award, BarChart3, Building2, Calculator, CheckCircle2, ChefHat, ClipboardCheck, Coffee,
  FileCheck2, Gauge, HeartHandshake, Hotel, Layers, MessageCircle, Package, Receipt, RefreshCw,
  Sparkles, Target, TrendingUp, Users, UtensilsCrossed, Wallet, Wine,
} from "lucide-react";
import logo3d from "../assets/logo-kaizen-3d.webp";
import { APP_URL, whatsappLink } from "../config";

function Titulo({ etiqueta, titulo, texto, oscuro = false }: { etiqueta: string; titulo: string; texto?: string; oscuro?: boolean }) {
  return (
    <div className="mx-auto max-w-3xl text-center">
      <div className="barra mx-auto mb-4 h-1 w-20 rounded-full" aria-hidden="true" />
      <p className={`etiqueta ${oscuro ? "!text-azul-claro" : ""}`}>{etiqueta}</p>
      <h2 className={`mt-3 text-3xl font-bold md:text-5xl ${oscuro ? "text-hueso" : ""}`}>{titulo}</h2>
      {texto && <p className={`mt-4 md:text-lg ${oscuro ? "text-hueso/80" : "text-gris"}`}>{texto}</p>}
    </div>
  );
}

export function Portada() {
  return (
    <section id="inicio" className="relative overflow-hidden bg-tinta text-hueso">
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_72%_45%,#121820_0%,#080b10_55%,#05080b_100%)]" aria-hidden="true" />
      <div className="contenedor relative grid items-center gap-10 py-16 md:py-24 lg:grid-cols-[1fr_1.15fr]">
        <div>
          <p className="mb-6 inline-flex items-center gap-2 rounded-full border border-plata/30 bg-white/5 px-4 py-1.5 text-xs font-medium uppercase tracking-wider text-hueso/90">
            <span className="h-1.5 w-1.5 rounded-full bg-rojo" /> Consultoría contable y financiera · Bogotá
          </p>
          <h1 className="text-4xl leading-[1.06] font-bold sm:text-5xl md:text-6xl">
            Más de <span className="cromo">20 años</span> impulsando la eficiencia financiera de las empresas.
          </h1>
          <div className="barra mt-7 h-[5px] w-44 rounded-full" aria-hidden="true" />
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
        <img src={logo3d} alt="Kaizen BG S.A.S." width={1122} height={679} fetchPriority="high" className="mx-auto w-full max-w-[640px]" />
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
    { t: "Misión", d: "Unimos lo que casi nadie une: la operación y la contabilidad. Acompañamos a restaurantes y empresas de servicios con costos, recetas, inventarios, nómina, contabilidad e impuestos en un solo lugar, con la experiencia de quienes empezaron en el salón y en la caja, y con una plataforma propia que convierte esos datos en decisiones. Cada cierre debe dejar a nuestros clientes mejor que el anterior." },
    { t: "Visión", d: "Para 2030, ser en Colombia la firma y la plataforma de referencia para negocios que necesitan saber cuánto les cuesta lo que venden y cumplir sin sorpresas ante la DIAN: la primera que audita de forma continua y estricta cada cierre, y una empresa familiar que crece con sus clientes bajo el método Kaizen de mejora continua." },
    { t: "Valores", d: "Integridad, compromiso, excelencia técnica y orientación a resultados." },
    { t: "Método", d: "Mejora continua, tecnología propia y atención cercana al cliente." },
  ];
  return (
    <section id="nosotros" className="py-20 md:py-28">
      <div className="contenedor grid items-center gap-12 lg:grid-cols-2">
        <div>
          <div className="barra mb-4 h-1 w-20 rounded-full" aria-hidden="true" />
          <p className="etiqueta">Quiénes somos</p>
          <h2 className="mt-3 text-3xl font-bold md:text-5xl">Filosofía <span className="text-acento">Kaizen</span>: mejora continua aplicada a cada cifra.</h2>
          <p className="mt-6 text-gris md:text-lg">
            En <strong className="text-tinta">Kaizen BG S.A.S.</strong> creemos que la excelencia financiera nace de pequeños cambios sostenidos.
            Inspirados en la filosofía japonesa <em>kaizen</em>, aplicamos mejora continua a cada proceso contable, cada auditoría y cada decisión que acompañamos.
          </p>
          <ul className="mt-8 grid gap-3 sm:grid-cols-2">
            {["Profesionalismo certificado", "Confianza y transparencia", "Eficiencia operativa", "Calidad garantizada"].map((v) => (
              <li key={v} className="flex items-center gap-3"><CheckCircle2 className="h-5 w-5 text-acento" /><span className="font-medium">{v}</span></li>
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
    <section id="plataforma" className="relative overflow-hidden bg-tinta py-20 text-hueso md:py-28">
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top_right,rgba(3,104,168,0.35),transparent_60%)]" aria-hidden="true" />
      <div className="contenedor relative">
        <Titulo oscuro etiqueta="Plataforma Kaizen" titulo="Tecnología propia al servicio de su contabilidad"
          texto="Nuestro equipo trabaja con una plataforma desarrollada por Kaizen. Usted recibe su información más rápido y con menos errores." />
        <div className="mt-14 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {FUNCIONES.map((f) => (
            <article key={f.t} className="rounded-xl border border-plata/20 bg-tinta-2/80 p-6 backdrop-blur">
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
        <Titulo etiqueta="¿Por qué elegirnos?" titulo="La diferencia Kaizen BG" />
        <div className="mt-14 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {r.map((x) => (
            <div key={x.t} className={`flex gap-4 rounded-xl border bg-white p-6 ${x.t === "Mejora continua" ? "border-linea border-t-2 border-t-rojo" : "border-linea"}`}>
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-tinta text-azul-claro"><x.i className="h-5 w-5" /></div>
              <div><h3 className="text-lg font-bold">{x.t}</h3><p className="mt-1 text-sm text-gris">{x.d}</p></div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
