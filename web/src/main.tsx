import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import { BotonWhatsApp, Encabezado, Pie } from "./components/Marco";
import { Cifras, Nosotros, Plataforma, PorQue, Portada, Sectores, Servicios } from "./secciones/Inicio";
import { Contacto } from "./secciones/Contacto";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Encabezado />
    <main>
      <Portada />
      <Cifras />
      <Nosotros />
      <Servicios />
      <Plataforma />
      <Sectores />
      <PorQue />
      <Contacto />
    </main>
    <Pie />
    <BotonWhatsApp />
  </StrictMode>,
);
