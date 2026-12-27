# Local HTTPS for embedded Microsoft Bookings

The normal frontend development address is `https://localhost:3001` when
`frontend/.cert/localhost.pem` and `frontend/.cert/localhost.key` exist. Vite
uses the same port and Django API/WebSocket proxies as the HTTP server. The
certificate and key are ignored by Git and must stay local to each developer.

Create a locally trusted certificate with `mkcert`:

```powershell
mkcert -install
New-Item -ItemType Directory -Force frontend/.cert
mkcert -cert-file frontend/.cert/localhost.pem -key-file frontend/.cert/localhost.key localhost 127.0.0.1 ::1
```

Run those commands from the repository root. Start the frontend normally from
`frontend` with `npm run dev`. Point the local backend `FRONTEND_URL`, CSRF
trusted origins and any registered Microsoft SSO callback at the HTTPS URL.
For secure local cookies, set `SESSION_COOKIE_SECURE=true` and
`CSRF_COOKIE_SECURE=true` in the ignored `backend/.env`. The provided
`backend/.env.example` shows these settings.

Vite falls back to HTTP on port 3001 if no local certificate exists, so a
developer can start the app before creating one. Set `VITE_DEV_HTTPS=1` to
require HTTPS and fail clearly when the certificate files are missing. Set
`VITE_DEV_HTTPS=0` only for workflows that explicitly need HTTP; Microsoft
Bookings cannot be embedded there.
