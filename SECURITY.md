# Security

## Report a problem

Please do not open a public issue. Use **Security › Report a vulnerability** in the [repository](https://github.com/MinaryHub/panelcraft-ai/security) and describe the version, the steps and the effect. If that button is not available, open an issue that only asks for a private contact.

Only the latest release gets security fixes.

## How access works

| Installation | Who has access |
| --- | --- |
| **Local workspace** (desktop app, or started from the source with SQLite) | Requests from this computer, without a sign-in. The address, the origin and the sender of each request are checked, so other web pages cannot use it. Requests from other computers must sign in |
| **Server** (PostgreSQL, `PANELCRAFT_ENV=production` or `PANELCRAFT_AUTH_REQUIRED=true`) | Only signed-in users. Every request is checked against the organization and the role of the user |

Everybody who can use this computer's account can open the local workspace. Protect the computer accordingly.

## Protection in the program

- Passwords are stored as salted PBKDF2 hashes. Failed sign-ins are limited. A new password and a disabled account end the sessions at once.
- Texts from users and files are escaped in the interface, drawings and documents. The content security policy only allows scripts of the program itself.
- Uploads are limited in size, rows, pages and unpacked size.
- AI keys are never sent to the browser. Servers refuse AI addresses in their private network unless the operator allows them.
- The container runs without root rights and with a read-only file system.
- The desktop app opens only its own local server. Pages have no access to the system, and links open in the browser.

## What the operator has to do

- Use HTTPS on every network that you do not fully control.
- Protect the database and its backups. They contain the projects, and the AI keys and the signing key of the sessions **without encryption**.
- Keep `PANELCRAFT_ALLOW_SIGNUP=false` unless strangers may create organizations.
- Install updates.
