import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import { Encabezado, Pie } from "./components/Marco";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Encabezado />
    <main className="contenedor flex min-h-[60vh] flex-col items-center justify-center py-24 text-center">
      <p className="etiqueta">Error 404</p>
      <h1 className="mt-3 text-4xl font-bold md:text-5xl">Esta página no existe</h1>
      <p className="mt-4 text-gris">Puede que el enlace esté mal escrito o que la página se haya movido.</p>
      <a href="/" className="boton-primario mt-8">Volver al inicio</a>
    </main>
    <Pie />
  </StrictMode>,
);
