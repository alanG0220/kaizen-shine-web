import { useEffect, useState } from "react";
import { api } from "./api";

const ICONO = { alta: "🔴", media: "🟠", info: "🔵" };

/** Aviso arriba de cada pantalla, para administradores y contadores: tablas tributarias sin validar o por vencer,
 *  y reformas o decretos que todavía no se reflejan en las tarifas. */
export default function AlarmasTributarias({ visible }) {
  const [d, setD] = useState(null);
  const [abierto, setAbierto] = useState(false);
  useEffect(() => {
    if (visible) api("/api/tributario/alarmas/", { sinEmpresa: true }).then(setD).catch(() => setD(null));
  }, [visible]);
  if (!visible || !d || d.alarmas.length === 0) return null;
  const altas = d.alarmas.filter((a) => a.nivel === "alta").length;
  return (
    <div className={`alarmas-trib ${altas ? "hay-altas" : ""}`}>
      <button className="enlace" onClick={() => setAbierto(!abierto)}>
        ⚠ {d.alarmas.length} alarmas tributarias{altas ? ` (${altas} urgentes)` : ""} · {abierto ? "ocultar" : "ver"}
      </button>
      {abierto && (
        <ul>
          {d.alarmas.map((a, i) => (
            <li key={i}>
              <b>{ICONO[a.nivel]} {a.titulo}</b>
              {a.detalle && <p>{a.detalle}</p>}
              <p className="sub">{a.accion}{a.enlace && <> · <a href={a.enlace} target="_blank" rel="noreferrer">Ver fuente</a></>}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
