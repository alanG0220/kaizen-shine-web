# Kaizen GB — SaaS multitenant

Página web de Kaizen GB S.A.S. y plataforma de contabilidad, causación DIAN y costos para sus clientes.
Todo el código es propio (sin Lovable ni Vercel).

| Carpeta | Qué es | Tecnología | Se publica en | Dirección |
|---|---|---|---|---|
| `web/` | Página de Kaizen | Vite + React + TypeScript + Tailwind | Cloudflare Pages | https://kaizengbsas.com |
| `app/` | Sistema (lo usan el equipo y los clientes) | Vite + React | Cloudflare Pages | https://app.kaizengbsas.com |
| `backend/` | API, lógica contable, DIAN, correos | Django 5 + Django REST Framework | Render | https://api.kaizengbsas.com |
| — | Base de datos y XML | PostgreSQL + Storage | Supabase | interna |
| — | Correos | Resend | — | notificaciones@kaizengbsas.com |
| `docs/` | Arquitectura y decisiones | | | |

**Tareas pendientes de configuración (llaves, DNS, cuentas): [TAREAS-MATEO.md](TAREAS-MATEO.md)**

## Correr en local

Requisitos: Python 3.12+ y Node 20+.

```bash
# 1. Backend  → http://localhost:8000  (admin en /admin)
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # sin DATABASE_URL usa SQLite local
python manage.py migrate
python manage.py createsuperuser
python manage.py test                                  # 75 pruebas
python manage.py runserver

# 2. Sistema  → http://localhost:5173
cd app && cp .env.example .env && npm install && npm run dev

# 3. Página   → http://localhost:4173 (npm run dev usa otro puerto)
cd web && cp .env.example .env && npm install && npm run dev
```

Para probar la sincronización DIAN sin conectarse a la DIAN: en `backend/.env` poner
`DIAN_CLIENTE=documentos.dian.falso.ClienteDIANFalso` y usar el token `token-de-prueba-123`.

## Principio Kaizen: mejora continua

Nada se copia "tal cual" de otro programa: cada estructura que se toma como referencia (SIIGO, World Office, Payana…)
debe mejorar algo que ese programa deja abierto, y el sistema queda preparado para cambiar siempre: tarifas por vigencia,
catálogos editables, importación y exportación en Excel, historial de cambios y pruebas automáticas que protegen cada mejora.
Ver [docs/siigo-referencia.md](docs/siigo-referencia.md).

## Reglas del repositorio

- **Ningún `.env` ni llave va a GitHub.** Solo los `.env.example`. El `.gitignore` ya lo bloquea.
- Los XML y Excel reales de clientes no se suben (`datos-clientes/` y `*.zip` están ignorados).
- Cada cambio entra por pull request.
- Impuestos y retenciones son código determinístico con tablas de tarifas; la IA nunca calcula impuestos.

## Documentación

- [docs/arquitectura.md](docs/arquitectura.md): multitenant, equivalencias con SIIGO, DIAN por token, aprendizaje, RADIAN, proveedor tecnológico, productividad, catálogo de productos.
- `backend/documentos/dian/cliente.py`: dónde va el conector real con la DIAN.
- `backend/facturacion_electronica/radian.py`: dónde va el envío firmado de eventos RADIAN.
