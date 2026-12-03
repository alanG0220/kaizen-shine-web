/**
 * Datos de la empresa en un solo lugar. Cambiar aquí actualiza toda la página.
 * Teléfono confirmado (2 dic 2026): +57 318 274 4629, mientras llega la línea corporativa.
 * Al cambiarlo, actualizar también el teléfono del JSON-LD en web/index.html.
 * PENDIENTE: cifras y redes sociales.
 */
export const EMPRESA = {
  nombre: "Kaizen GB S.A.S.",
  nit: "901.382.749-4",
  telefono: "+57 318 274 4629",
  telefonoLink: "+573182744629",
  whatsapp: "573182744629",
  correo: "administracion@kaizengbsas.com",
  direccion: "Av. 68 #75a – 50, Bogotá, Colombia",
  mapa: "https://www.google.com/maps?q=Av.+68+%2375a-50,+Bogota,+Colombia",
  // Pegar aquí la dirección completa de cada perfil (https://...).
  // Las que queden vacías NO se muestran en la página: nunca hay enlaces sin destino.
  redes: {
    instagram: "https://www.instagram.com/kayzensas/",
    facebook: "https://www.facebook.com/profile.php?id=100063617646846",
    linkedin: "",
    tiktok: "",
    youtube: "",
  },
};

export const API_URL = import.meta.env.VITE_API_URL ?? "https://api.kaizengbsas.com";
export const APP_URL = import.meta.env.VITE_APP_URL ?? "https://app.kaizengbsas.com";

export const whatsappLink = (texto = "Hola Kaizen GB, quisiera solicitar asesoría.") =>
  `https://wa.me/${EMPRESA.whatsapp}?text=${encodeURIComponent(texto)}`;
