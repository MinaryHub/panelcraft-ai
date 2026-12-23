# Security Policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private reporting instead: *Security → Report a vulnerability* on the [MinaryHub/panelcraft-ai](https://github.com/MinaryHub/panelcraft-ai/security) repository. Include the app version, platform, steps to reproduce and the impact you observed. We aim to acknowledge reports within 5 working days.

## Supported versions

Security fixes are released for the latest minor version only (currently 0.10.x).

## Security model

PanelCraft AI is a **local-first, single-user tool with no login**. Anyone who can reach its HTTP port can read and change all projects, so the server is designed to be reachable only by you:

| Protection | Default | Configure |
| --- | --- | --- |
| Bind address | Desktop app and docs use `127.0.0.1`; Docker publishes nginx on `127.0.0.1:80` only | Change only on a trusted network or behind a reverse proxy that adds authentication |
| Host-header allowlist (DNS-rebinding defence) | `localhost`, `127.0.0.1`, `[::1]` | `PANELCRAFT_ALLOWED_HOSTS` (comma list; `.example.com` matches subdomains) |
| Cross-site request blocking (CSRF defence) | Browser requests that change data must come from the app's own origin | `PANELCRAFT_ALLOWED_ORIGINS` (comma list of extra origins) |
| CORS | Same-origin only | `PANELCRAFT_ALLOWED_ORIGINS` |
| Security headers | CSP (`script-src 'self'`), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin`, `Permissions-Policy`, COOP/CORP; every response carries an `X-Request-ID` that also appears in server logs | — |
| Upload & input limits | 15 MB per file, 16 MB per request; spreadsheets (rows/columns, no DTD/entities), PDFs (200 pages) and project size (2000 loads) bounded | `PANELCRAFT_MAX_UPLOAD_MB`, `PANELCRAFT_MAX_REQUEST_MB`, `PANELCRAFT_IMPORT_MAX_ROWS`, `PANELCRAFT_PDF_MAX_PAGES`, `PANELCRAFT_MAX_PROJECT_LOADS` |
| Secrets | The LLM API key is never returned to the browser (masked), is kept only for the same endpoint origin, and is not forwarded on HTTP redirects | — |
| Desktop app | Sandboxed renderer, context isolation, no Node in the page, navigation locked to the app origin, external links open in the OS browser | — |

Requests without an `Origin` header (scripts, `curl`, the MCP stdio server) are accepted, because only software already running on your machine — or on your network, if you opened the port — can send them.

### Exposing the server on a network

If you run the Docker stack for a team, put it behind a reverse proxy or VPN that authenticates users, add the public host name to `PANELCRAFT_ALLOWED_HOSTS`, and serve it over HTTPS. The app itself has no user accounts.

### Data at rest

Projects are stored unencrypted in `panelcraft.db` (SQLite) or your PostgreSQL database. Protect the file/volume with OS-level permissions or disk encryption; the optional LLM API key is stored in the same database.
