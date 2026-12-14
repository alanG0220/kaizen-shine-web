/**
 * Fecha AAAA-MM-DD en la hora del equipo (Colombia), no en hora universal.
 * `toISOString()` usa UTC: después de las 7 p. m. en Colombia ya devuelve el día siguiente.
 */
export const fechaLocal = (d = new Date()) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
