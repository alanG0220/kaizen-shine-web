# Tareas de Mateo: integraciones, llaves y DNS

Hazlas cuando el código esté casi listo, en este orden. Cada paso dice **dónde sacar el valor** y **dónde ponerlo**.

> **Regla de oro:** las llaves van en tu `.env` local y en los paneles de Render y Cloudflare.
> Nunca en GitHub, nunca en el chat, nunca en capturas. Si una llave se filtra, se rota (se crea una nueva y se borra la vieja).

---

## 0. Lo que ya quedó hecho (Claude, 2 dic 2026)

- [x] Repositorio reorganizado en `web/`, `app/` y `backend/`. Se quitó todo lo de Lovable.
- [x] **Supabase**: se creó el bucket privado `xml-dian` (para los XML de la DIAN) en el proyecto *kaizengbsas-cyber's Project*.
- [x] **Resend**: se agregó el dominio `kaizengbsas.com` (región us-east-1). Falta poner sus registros DNS (paso 4).
- [x] `render.yaml` listo para crear el backend en Render con un clic (paso 5).

---

## 1. Tu `.env` local (para trabajar en tu computador)

```bash
cp backend/.env.example backend/.env
cp app/.env.example app/.env
cp web/.env.example web/.env
```

Para empezar no hace falta llenar nada: el backend usa SQLite y los correos se muestran en la consola.
Cuando quieras probar contra Supabase y Resend, llena los valores de los pasos 2 y 3.

Genera tu `DJANGO_SECRET_KEY` local con:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

---

## 2. Supabase (base de datos y archivos)

Proyecto: **kaizengbsas-cyber's Project** (región us-east-1).

| Variable | Dónde se saca | Dónde va |
|---|---|---|
| `DATABASE_URL` | Supabase → botón **Connect** → pestaña *Connection string* → **Session pooler** (puerto 5432). Cambia `[YOUR-PASSWORD]` por la contraseña de la base. Si no la recuerdas: *Project Settings → Database → Reset database password*. | `backend/.env` y Render |
| `S3_ENDPOINT_URL` | Supabase → **Storage** → *S3 Configuration* → "Endpoint" (termina en `/storage/v1/s3`). | `backend/.env` y Render |
| `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` | Misma pantalla → **New access key** (nombre: `kaizen-backend`). El secreto se muestra **una sola vez**: cópialo de inmediato. | `backend/.env` y Render |

Usa el **Session pooler** y no la conexión directa: Render funciona con IPv4 y la directa de Supabase es IPv6.

**Antes de cargar datos reales de clientes:** pasar Supabase a plan **Pro (25 USD/mes)**. El plan gratis se pausa tras una semana sin uso y no tiene copias de respaldo.

---

## 3. Resend (correos)

| Variable | Dónde se saca | Dónde va |
|---|---|---|
| `RESEND_API_KEY` | Resend → **API Keys** → *Create API key* → nombre `kaizen-backend`, permiso **Sending access**, dominio `kaizengbsas.com`. Se muestra una sola vez. | `backend/.env` y Render |
| `CORREO_REMITENTE` | Ya viene: `Kaizen GB <notificaciones@kaizengbsas.com>` | — |
| `CONTACTO_DESTINO` | Correo que recibe las solicitudes de la página. Ya viene `administracion@kaizengbsas.com`. | — |

Los correos solo salen cuando el dominio esté **verificado** (paso 4).

---

## 4. DNS en Cloudflare (dominio kaizengbsas.com)

Cloudflare → kaizengbsas.com → **DNS → Records**. Todos los registros de Resend van con la **nube gris (DNS only)**.

### Resend (verificación del dominio de correo)

| Tipo | Nombre | Valor | Prioridad |
|---|---|---|---|
| TXT | `resend._domainkey` | `p=MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDSbNv/fbN9PSNekPKmJ6BmTB82CEY5GZDNln0cxEYZJDN03Exrmvc4KYb18+S0ngXhpbsM9qQNAgHNXrGALSldITwY4dnA0frd1Lb3fX+ucrzdGNcMGSiCR37gacktsuOKezDxHAhm1p4Ii75++2DhFREdQ0DREoCC1tnvLRGoEQIDAQAB` | — |
| MX | `send` | `feedback-smtp.us-east-1.amazonses.com` | 10 |
| TXT | `send` | `v=spf1 include:amazonses.com ~all` | — |
| CNAME | `rsend` | `send.forge.rmta.net` | — |

Estos registros **no tocan** el correo actual de `administracion@kaizengbsas.com`: van en subdominios (`send`, `rsend`, `resend._domainkey`).
Después: Resend → Domains → kaizengbsas.com → **Verify**. Avísale a Claude y él confirma la verificación.

### Backend

| Tipo | Nombre | Valor | Proxy |
|---|---|---|---|
| CNAME | `api` | `kaizen-api.onrender.com` (el nombre exacto sale en Render, paso 5) | Nube gris (DNS only) |

`app`, la raíz y `www` los crea Cloudflare Pages solo, al agregar los dominios personalizados (paso 6).

### Salir de Vercel

Cuando la página ya esté en Cloudflare Pages (paso 6): borra los registros viejos que apuntan a Vercel
(un `A` con `76.76.21.21` o un `CNAME` a `cname.vercel-dns.com`) y después elimina el proyecto en Vercel.

---

## 5. Render (backend)

Primero se aprueba y se une (*merge*) el pull request a `main`.

1. Render → **New → Blueprint** → repositorio `SAAS-MULTINTENANT-KAIZEN`, rama `main`. Render lee `render.yaml`.
2. Llena las variables que pide (las marcadas `sync: false`): `DATABASE_URL`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `RESEND_API_KEY`. `DJANGO_SECRET_KEY` la genera Render sola.
3. Cuando termine el despliegue: servicio `kaizen-api` → **Settings → Custom Domains** → `api.kaizengbsas.com`. Crea el CNAME del paso 4 con el nombre exacto que muestra.
4. Crea el primer administrador de la plataforma (el plan Free no tiene Shell):
   1. En **Environment** agrega `ADMIN_INICIAL_USUARIO`, `ADMIN_INICIAL_CORREO` y `ADMIN_INICIAL_CLAVE` (larga, mínimo 12 caracteres; la escribe quien será el administrador, nunca en el chat).
   2. Guarda: Render despliega y el build crea el usuario (en el log sale «Administrador inicial … creado»).
   3. **Borra `ADMIN_INICIAL_CLAVE`** del panel. Si el usuario ya existe, el comando no lo toca ni cambia su clave.
   4. Al entrar por primera vez, el sistema pide activar el segundo factor (obligatorio para el administrador de la plataforma).
   - Con plan Starter también se puede usar **Shell** → `python manage.py createsuperuser`.
5. Prueba: `https://api.kaizengbsas.com/salud/` debe responder `{"ok": true}`.

El plan **Free** se duerme sin uso (la primera carga tarda unos 30 segundos). Para el piloto, cambia a **Starter (7 USD/mes)** en `render.yaml` (`plan: starter`).

---

## 6. Cloudflare Pages (página y sistema)

Cloudflare → **Workers & Pages → Create → Pages → Connect to Git** → repositorio `SAAS-MULTINTENANT-KAIZEN`. Se crean **dos proyectos** del mismo repositorio:

| Proyecto | Root directory | Build command | Output | Variables | Dominios |
|---|---|---|---|---|---|
| `kaizen-web` | `web` | `npm run build` | `dist` | `VITE_API_URL=https://api.kaizengbsas.com`<br>`VITE_APP_URL=https://app.kaizengbsas.com`<br>`NODE_VERSION=22` | `kaizengbsas.com` y `www.kaizengbsas.com` |
| `kaizen-app` | `app` | `npm run build` | `dist` | `VITE_API_URL=https://api.kaizengbsas.com`<br>`NODE_VERSION=22` | `app.kaizengbsas.com` |

Rama de producción: `main`. Cada push a `main` publica solo. Los pull requests generan una vista previa.

---

## 7. Datos que hay que confirmar (Carlos)

Todos están en `web/src/config.ts` y `web/src/secciones/Inicio.tsx`:

- [x] **Teléfono y WhatsApp:** confirmado `+57 318 274 4629` mientras llega la línea corporativa. Cuando llegue, cambiarlo en `web/src/config.ts` y en el JSON-LD de `web/index.html`.
- [ ] **Cifras:** "+30 empresas" (la página publicada) o "+150" (la versión de Lovable). Se dejó +30.
- [ ] **NIT** de Kaizen GB S.A.S. para la política de datos.
- [ ] **Redes sociales:** pegar las direcciones completas en `EMPRESA.redes` de `web/src/config.ts` (Instagram, Facebook, LinkedIn, TikTok, YouTube). Las vacías no se muestran: nunca quedan enlaces sin destino.
- [ ] **Logo:** el logo estaba guardado en los servidores de Lovable, no en el repositorio. Sube el archivo original (ideal SVG, o PNG con fondo transparente) a `web/public/logo-kaizen.svg` y cambia `USAR_IMAGEN = true` en `web/src/components/Marco.tsx`. Mientras tanto se muestra un logo en texto.
- [ ] **Logos de clientes:** la página publicada mostraba unos 25. Si se quieren de nuevo, confirmar que cada cliente lo autorizó.
- [ ] **Política de datos** (`web/src/privacidad.tsx`): que la revise un abogado antes de publicar.

---

## 7b. Tarifas tributarias (Carlos)

- [ ] Administrador → **Tablas de tarifas**: revisar las 3 tablas nacionales de 2026 y la de ICA Bogotá (cargadas en borrador desde fuentes públicas), corregir lo necesario y usar la acción **Validar y poner en uso**.
- [ ] Cargar las tarifas ICA por actividad de los municipios donde hay clientes (Bogotá con el Acuerdo 1084 de 2026 como **nueva versión** desde su fecha de vigencia).
- [ ] En cada empresa: marcar si es agente de retención de IVA y los municipios donde es agente de ReteICA.

## 8. Después (desarrollo)

- [ ] Conector real con la DIAN por token: `backend/documentos/dian/cliente.py` → `ClienteDIANPortal`.
- [ ] Envío firmado de eventos RADIAN: `backend/facturacion_electronica/radian.py` → `Enviador`.
- [ ] Proveedor de IA (hito 4) y su llave, que también va solo en `.env` y Render.
- [ ] GitHub → Settings → Branches: proteger `main` (exigir pull request).
- [ ] Antes del piloto: Row Level Security en Supabase, segundo factor de autenticación, y exportar o restaurar una empresa completa.

---

## Resumen de todas las llaves

| Llave | Local (`backend/.env`) | Render | Cloudflare Pages |
|---|:-:|:-:|:-:|
| `DJANGO_SECRET_KEY` | la generas tú | la genera Render | — |
| `DATABASE_URL` | opcional | ✔ | — |
| `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | opcional | ✔ | — |
| `RESEND_API_KEY` | opcional | ✔ | — |
| `VITE_API_URL`, `VITE_APP_URL` | en `app/.env` y `web/.env` | — | ✔ (no son secretas) |
