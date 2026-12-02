/**
 * Datos de la empresa en un solo lugar. Cambiar aquí actualiza toda la página.
 * PENDIENTE confirmar con Carlos: teléfono (la página publicada muestra +57 304 486 3405),
 * cifras y redes sociales.
 */
export const EMPRESA = {
  nombre: "Kaizen GB S.A.S.",
  nit: "", // PENDIENTE: NIT de Kaizen GB S.A.S. para la política de datos
  telefono: "+57 318 274 4629",
  telefonoLink: "+573182744629",
  whatsapp: "573182744629",
  correo: "administracion@kaizengbsas.com",
  direccion: "Av. 68 #75a – 50, Bogotá, Colombia",
  mapa: "https://www.google.com/maps?q=Av.+68+%2375a-50,+Bogota,+Colombia",
  // Dejar vacío lo que no exista: el pie de página solo muestra las redes con enlace real.
  redes: { facebook: "", instagram: "", linkedin: "" },
};

export const API_URL = import.meta.env.VITE_API_URL ?? "https://api.kaizengbsas.com";
export const APP_URL = import.meta.env.VITE_APP_URL ?? "https://app.kaizengbsas.com";

export const whatsappLink = (texto = "Hola Kaizen GB, quisiera solicitar asesoría.") =>
  `https://wa.me/${EMPRESA.whatsapp}?text=${encodeURIComponent(texto)}`;
