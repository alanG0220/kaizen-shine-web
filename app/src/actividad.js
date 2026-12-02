import { useEffect } from "react";
import { enviar } from "./api";

const LATIDO_MS = 60 * 1000;
const ACTIVO_SI_INTERACCION_MS = 2 * 60 * 1000;

let ultimaInteraccion = Date.now();
const marcar = () => (ultimaInteraccion = Date.now());

/**
 * Mientras haya sesión, envía un latido cada minuto.
 * "activo" = pestaña visible y mouse/teclado/scroll en los últimos 2 minutos.
 */
export function useLatido(conSesion) {
  useEffect(() => {
    if (!conSesion) return;
    const eventos = ["mousemove", "keydown", "click", "scroll", "touchstart"];
    eventos.forEach((e) => window.addEventListener(e, marcar, { passive: true }));
    const latir = () =>
      enviar("/api/actividad/latido/", {
        activo: document.visibilityState === "visible" && Date.now() - ultimaInteraccion < ACTIVO_SI_INTERACCION_MS,
      }).catch(() => {});
    latir();
    const id = setInterval(latir, LATIDO_MS);
    return () => {
      clearInterval(id);
      eventos.forEach((e) => window.removeEventListener(e, marcar));
    };
  }, [conSesion]);
}

/** Registra cuánto tiempo estuvo abierto un documento. */
export function registrarVista(documentoId, desdeMs) {
  const duracion = Math.round((Date.now() - desdeMs) / 1000);
  if (duracion < 2) return; // clics accidentales
  enviar("/api/actividad/evento/", { accion: "ver", documento: documentoId, duracion_seg: duracion }).catch(() => {});
}
