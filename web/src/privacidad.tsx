import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import { Encabezado, Pie } from "./components/Marco";
import { EMPRESA } from "./config";

/*
 * Política base conforme a la Ley 1581 de 2012 y el Decreto 1377 de 2013 (compilado en el Decreto 1074 de 2015).
 * Debe revisarla un abogado antes de publicarla y completarse el NIT en config.ts.
 */
const ACTUALIZADA = "2 de diciembre de 2026";

function S({ t, children }: { t: string; children: ReactNode }) {
  return (
    <section className="mt-10">
      <h2 className="text-2xl font-bold">{t}</h2>
      <div className="mt-3 space-y-3 leading-relaxed text-tinta/85">{children}</div>
    </section>
  );
}

function Politica() {
  return (
    <article className="contenedor max-w-3xl py-16 md:py-24">
      <p className="etiqueta">Ley 1581 de 2012</p>
      <h1 className="mt-3 text-4xl font-bold md:text-5xl">Política de tratamiento de datos personales</h1>
      <p className="mt-4 text-sm text-gris">Última actualización: {ACTUALIZADA}</p>

      <S t="1. Responsable del tratamiento">
        <p>
          {EMPRESA.nombre}{EMPRESA.nit && `, NIT ${EMPRESA.nit}`}, con domicilio en {EMPRESA.direccion}, correo{" "}
          <a className="text-carmesi underline" href={`mailto:${EMPRESA.correo}`}>{EMPRESA.correo}</a> y teléfono {EMPRESA.telefono}.
        </p>
      </S>
      <S t="2. Datos que tratamos">
        <p>Datos de contacto (nombre, correo, teléfono y empresa) de quienes nos escriben; datos de identificación y contacto de clientes,
          proveedores y empleados; e información contable, tributaria y laboral que nuestros clientes nos entregan para prestarles el servicio.</p>
      </S>
      <S t="3. Finalidades">
        <ul className="list-disc space-y-1 pl-6">
          <li>Responder solicitudes de asesoría y comunicarnos con usted.</li>
          <li>Prestar los servicios contratados de contabilidad, auditoría, nómina, impuestos y control de costos.</li>
          <li>Operar nuestra plataforma tecnológica, incluido el registro de actividad de los usuarios para seguridad y control de calidad.</li>
          <li>Cumplir obligaciones legales, contables y tributarias.</li>
          <li>Enviar información sobre nuestros servicios, solo si usted lo autoriza.</li>
        </ul>
      </S>
      <S t="4. Derechos del titular">
        <p>Como titular de los datos usted puede:</p>
        <ul className="list-disc space-y-1 pl-6">
          <li>Conocer, actualizar y rectificar sus datos.</li>
          <li>Solicitar prueba de la autorización otorgada.</li>
          <li>Ser informado sobre el uso que se ha dado a sus datos.</li>
          <li>Presentar quejas ante la Superintendencia de Industria y Comercio.</li>
          <li>Revocar la autorización o pedir la supresión de sus datos, cuando no exista un deber legal o contractual de conservarlos.</li>
          <li>Acceder gratuitamente a sus datos.</li>
        </ul>
      </S>
      <S t="5. Consultas y reclamos">
        <p>Escriba a <a className="text-carmesi underline" href={`mailto:${EMPRESA.correo}`}>{EMPRESA.correo}</a> indicando su nombre,
          identificación, la petición y un medio de respuesta.</p>
        <p>Las consultas se atienden en un máximo de diez (10) días hábiles y los reclamos en un máximo de quince (15) días hábiles,
          prorrogables en los términos de la Ley 1581 de 2012.</p>
      </S>
      <S t="6. Seguridad y transferencias">
        <p>Aplicamos medidas técnicas y administrativas para proteger la información: acceso por usuario y rol, cifrado en tránsito,
          registro de auditoría y copias de respaldo. Algunos proveedores de infraestructura en la nube pueden estar ubicados fuera de Colombia;
          en esos casos exigimos niveles adecuados de protección.</p>
      </S>
      <S t="7. Vigencia">
        <p>Esta política rige desde su publicación. Los datos se conservarán mientras sean necesarios para las finalidades descritas
          y para cumplir obligaciones legales. Cualquier cambio sustancial se informará por este medio.</p>
      </S>
    </article>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Encabezado />
    <main><Politica /></main>
    <Pie />
  </StrictMode>,
);
