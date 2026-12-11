import { useEffect, useState } from "react";
import { BookOpen, DollarSign, ExternalLink, Landmark, Scale } from "lucide-react";
import { API_URL } from "../config";

type Fila = {
  anio: number; salario_minimo: number; auxilio_transporte: number; uvt: number; sancion_minima: number;
  minimo_mas_auxilio: number; salario_integral: number; aumento_salario: number | null; aumento_auxilio: number | null;
};
type Datos = { vigente: Fila; historico: Fila[]; trm: { valor: number; fecha: string; fuente: string } | null };

const pesos = (n: number, dec = 0) => `$ ${n.toLocaleString("es-CO", { minimumFractionDigits: dec, maximumFractionDigits: dec })}`;
const fechaLarga = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("es-CO", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

// Fuentes oficiales (verificadas el 10/12/2026)
const NORMAS = [
  { t: "Estatuto Tributario", d: "Secretaría del Senado", url: "https://www.secretariasenado.gov.co/senado/basedoc/estatuto_tributario.html" },
  { t: "DUR Tributario 1625 de 2016", d: "Normograma DIAN", url: "https://normograma.dian.gov.co/dian/compilacion/docs/decreto_1625_2016.htm" },
  { t: "DUR Contable 2420 de 2015", d: "Función Pública", url: "https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=76745" },
  { t: "Normograma DIAN", d: "Decretos, resoluciones y conceptos", url: "https://normograma.dian.gov.co/" },
  { t: "Supersociedades", d: "Conceptos jurídicos y contables", url: "https://www.supersociedades.gov.co/" },
  { t: "CTCP", d: "Consejo Técnico de la Contaduría Pública", url: "https://www.ctcp.gov.co/" },
];

function Tarjeta({ titulo, filas }: { titulo: string; filas: [string, string][] }) {
  return (
    <div className="rounded-xl border border-linea bg-white p-5">
      <h3 className="mb-3 text-sm font-bold uppercase tracking-wider text-azul">{titulo}</h3>
      <dl className="divide-y divide-linea">
        {filas.map(([k, v]) => (
          <div key={k} className="flex items-baseline justify-between gap-4 py-2 text-sm">
            <dt className="text-gris">{k}</dt><dd className="font-semibold tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** Indicadores del año y normatividad: la consulta rápida que todo contador y empresario necesita. */
export function Indicadores() {
  const [d, setD] = useState<Datos | null>(null);
  const [verHistorico, setVerHistorico] = useState(false);
  useEffect(() => {
    fetch(`${API_URL}/api/publico/indicadores/`).then((r) => (r.ok ? r.json() : null)).then(setD).catch(() => setD(null));
  }, []);
  if (!d) return null; // si la API no responde, la página sigue sin la sección
  const v = d.vigente;
  return (
    <section id="indicadores" className="border-b border-linea bg-hueso-2 py-14 md:py-20" aria-label="Indicadores">
      <div className="contenedor">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="etiqueta">Indicadores {v.anio}</p>
            <h2 className="mt-2 text-2xl font-bold md:text-4xl">Los valores que usa todos los días</h2>
          </div>
          {d.trm && (
            <div className="rounded-xl border border-linea bg-white px-5 py-3">
              <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-gris"><DollarSign className="h-4 w-4" /> TRM · dólar hoy</div>
              <div className="text-2xl font-bold tabular-nums">{pesos(d.trm.valor, 2)}</div>
              <div className="text-xs text-gris">{fechaLarga(d.trm.fecha)} · {d.trm.fuente}</div>
            </div>
          )}
        </div>
        <div className="mt-8 grid gap-5 md:grid-cols-3">
          <Tarjeta titulo="Tributarios" filas={[["UVT", pesos(v.uvt)], ["Sanción mínima (10 UVT)", pesos(v.sancion_minima)],
            ["Tarifa renta personas jurídicas", "35 %"]]} />
          <Tarjeta titulo="Laborales" filas={[["Salario mínimo", pesos(v.salario_minimo)], ["Auxilio de transporte", pesos(v.auxilio_transporte)],
            ["Mínimo más auxilio", pesos(v.minimo_mas_auxilio)], ["Salario integral (13 SMMLV)", pesos(v.salario_integral)],
            ...(v.aumento_salario != null ? [["Aumento salario mínimo", `${v.aumento_salario.toLocaleString("es-CO")} %`] as [string, string]] : []),
            ...(v.aumento_auxilio != null ? [["Aumento auxilio de transporte", `${v.aumento_auxilio.toLocaleString("es-CO")} %`] as [string, string]] : [])]} />
          <div className="rounded-xl border border-linea bg-white p-5">
            <h3 className="mb-3 flex items-center gap-2 text-sm font-bold uppercase tracking-wider text-azul"><Scale className="h-4 w-4" /> Normatividad</h3>
            <ul className="space-y-2">
              {NORMAS.map((n) => (
                <li key={n.t}>
                  <a href={n.url} target="_blank" rel="noopener noreferrer" className="group flex items-start justify-between gap-3 text-sm">
                    <span><span className="font-semibold group-hover:text-azul">{n.t}</span><br /><span className="text-xs text-gris">{n.d}</span></span>
                    <ExternalLink className="mt-1 h-3.5 w-3.5 shrink-0 text-gris group-hover:text-azul" />
                  </a>
                </li>
              ))}
            </ul>
          </div>
        </div>
        <button type="button" onClick={() => setVerHistorico(!verHistorico)} className="mt-6 inline-flex items-center gap-2 text-sm font-semibold text-azul">
          <BookOpen className="h-4 w-4" /> {verHistorico ? "Ocultar histórico" : "Ver histórico desde 2018"}
        </button>
        {verHistorico && (
          <div className="mt-4 overflow-x-auto rounded-xl border border-linea bg-white">
            <table className="w-full text-sm">
              <thead className="bg-tinta text-hueso"><tr>
                {["Año", "Salario mínimo", "Auxilio transporte", "UVT", "Sanción mínima", "Aumento salario"].map((h) => <th key={h} className="px-4 py-2 text-right first:text-left">{h}</th>)}
              </tr></thead>
              <tbody className="divide-y divide-linea">
                {d.historico.map((f) => (
                  <tr key={f.anio} className="tabular-nums">
                    <td className="px-4 py-2 font-semibold">{f.anio}</td><td className="px-4 py-2 text-right">{pesos(f.salario_minimo)}</td>
                    <td className="px-4 py-2 text-right">{pesos(f.auxilio_transporte)}</td><td className="px-4 py-2 text-right">{pesos(f.uvt)}</td>
                    <td className="px-4 py-2 text-right">{pesos(f.sancion_minima)}</td>
                    <td className="px-4 py-2 text-right">{f.aumento_salario != null ? `${f.aumento_salario.toLocaleString("es-CO")} %` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="mt-4 flex items-center gap-2 text-xs text-gris"><Landmark className="h-3.5 w-3.5" />
          Salario mínimo y auxilio por decreto del Gobierno; UVT por resolución DIAN; TRM de la Superintendencia Financiera.</p>
      </div>
    </section>
  );
}
