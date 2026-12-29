<p align="center"><img src="assets/icons/icon-256.png" alt="" width="96" /></p>
<h1 align="center">PanelCraft AI</h1>
<p align="center">Design automation for industrial control panels.<br />One load list becomes sizing, bill of materials, PLC I/O, schematics and panel layout.</p>

![Sizing and bill of materials](screenshots/02_sizing_and_bom_en.png)

> **Engineering responsibility.** PanelCraft AI assists a qualified engineer and does not replace one. Check every calculation, part number, dimension and safety function before you build a panel. See [Limits](#limits).

## What it does

| Step | Result |
| --- | --- |
| **Specification** | Load list by hand, from Excel or CSV, from a text or PDF specification, or from circuit macros |
| **Sizing** | Currents, wires with voltage drop, breakers, contactors, drives, transformer, 24 V supply and the supply circuits of PLC and cooling; short circuit (IEC 60909) and selectivity; enclosure temperature and cooling (IEC 60890) |
| **Bill of materials** | Parts of 7 vendors with reference prices and photos; your company parts come first |
| **PLC** | Rack with base units and connectors, native addresses and I/O list for 6 PLC families; IEC 61131-3 Structured Text, PLCopen XML, interlock and alarm code |
| **Schematics** | Power, safety and I/O sheets as SVG and DXF; AutomationML and parts list for EPLAN |
| **Panel layout** | Mounting plate to scale with drag and drop, collision and clearance checks, heat view, wire lengths, DXF 1:1 |
| **Checks** | Electrical, PLC and layout rules for IEC 60204-1, UL 508A and KS C IEC 60364; FAT/SAT checklist |
| **Revisions** | Comparison, release approval and restore. The documents of each revision stay as they were |

The interface is in English and Korean, light and dark, with undo and keyboard shortcuts. Each project sets the language of its documents. The [user guide](docs/USER_GUIDE.md) ([한국어](docs/USER_GUIDE.md#사용-설명서)) explains every step.

The calculations are deterministic and work offline. A language model is optional: it only reads specifications and drafts interlock code.

## Start

### On your computer

Python 3.11 or later:

```bash
pip install -r requirements.txt
uvicorn backend.main:app
```

Open <http://127.0.0.1:8000>. This is a **local workspace**: example projects, an SQLite file, and no sign-in. Requests from other computers must sign in.

### As a server for a team

```bash
cp .env.example .env      # set POSTGRES_PASSWORD and the first administrator
docker compose up -d --build
```

This starts PostgreSQL, the application and nginx on port 80. Everyone must sign in, and no example data is created.

- **HTTPS**: put `fullchain.pem` and `privkey.pem` into `deploy/certs/` and run
  `docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build`. Use HTTPS on every network you do not fully control.
- **Backup**: `docker compose exec postgres pg_dump -U panelcraft panelcraft > backup.sql`. The backup contains the AI keys of the organizations and the signing key of the sessions, so store it safely.
- **Settings**: [.env.example](.env.example) explains all of them.

Each organization sees only its own projects, parts and macros. The roles are:

| Role | May |
| --- | --- |
| Viewer | read and export |
| Designer | also edit projects, parts and macros |
| Reviewer | also release and restore revisions |
| Administrator | also manage members, the organization and the AI engine |

### Desktop app

Windows, macOS and Linux installers are on the [releases page](https://github.com/MinaryHub/panelcraft-ai/releases). They contain everything and keep the projects in your user folder. The installers are not signed with a certificate, so Windows and macOS show a warning. On macOS allow the app in **System Settings › Privacy & Security** after the first attempt.

To build one for the system you are on (Node.js 22 or later):

```bash
pip install -r requirements.txt -r packaging/requirements.txt
pyinstaller --clean --noconfirm --distpath dist/backend packaging/panelcraft-backend.spec
cd desktop && npm ci && npm run dist:linux   # or dist:win, dist:mac
```

### Android

Open your server in Chrome and choose **Install app**. For a native app (Node.js 24, JDK 21 and the Android SDK):

```bash
cd mobile && npm ci && npm run android:add && npm run android:debug
```

The app asks for the address of your server. The server needs HTTPS and `PANELCRAFT_CORS_ORIGINS=https://localhost`. The test APK on the releases page is signed with a temporary key, so uninstall the old one before you install a new one.

## Connect an AI assistant (MCP)

The MCP server gives assistants 12 tools, for example to create a project from a specification, change loads, run the checks and export files. For the projects on this computer:

```json
{
  "mcpServers": {
    "panelcraft-ai": {
      "command": "python3",
      "args": ["-m", "backend.mcp_server"],
      "cwd": "/path/to/panelcraft-ai"
    }
  }
}
```

A server offers the same tools at `POST /mcp` with the header `Authorization: Bearer <token>`. They have the rights of the signed-in user. **Settings › MCP server** shows the configuration and lets you try each tool.

## Limits

- **Part numbers** and ratings of breakers, contactors, overload relays, drives, PLC, enclosures and cooling were taken from the catalogues of the manufacturers. Products without a known type, such as control transformers and circuit protectors, are marked *Confirm part number*. Check every number with your supplier before you order.
- **Dimensions** follow the data sheets of the manufacturers. LS, Mitsubishi, Fuji and Omron servo drives, 200 V inverters of Mitsubishi, Schneider, Omron and Fuji, and Mitsubishi breakers from 300 A use typical sizes.
- **Prices, lead times and heat losses** are estimates. A part without a price is marked and not part of the total.
- **Missing parts**: when no part of the catalog is large enough, the design says so instead of choosing a smaller one. Such a project can only be released with a written reason.
- **UL 508A**: the panel SCCR needs a separate evaluation. Without a tested rating the design uses the default values of supplement SB for unmarked components.
- **Input currents of drives** come from the data sheets where the manufacturer states them without a reactor. For Siemens G120C and V20 and most servo drives the design uses the highest value that other manufacturers state for the same power, and the formula of the circuit says so.
- **Existing incoming cable**: the check assumes one conductor per phase in a duct. Compare other cables and installation methods with their data.
- **Safety functions** are drawn for the chosen performance level but not validated according to ISO 13849-2. The safety contactors disconnect the supply of all motors and drives. The STO inputs of the drives are not drawn (`SAF-004`).
- **EPLAN**: import the AutomationML file and the parts list. The `.ema` export is an XML description of the placeholders, not a native EPLAN macro.
- **LS Electric analog modules**: compare the addresses with the module manual.
- **AI keys** are stored in the database without encryption. Protect the database and its backups.

## Development

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -t .
ruff check . && mypy
node --test tests/browser/app.test.js    # needs Playwright with Chromium
```

The tests use SQLite. Set `TEST_DATABASE_URL` to run the API tests on PostgreSQL. They **erase** that database, so its name has to end with `_test`.

| Path | Content |
| --- | --- |
| `backend/engine/` | Calculations, PLC, schematics, layout, rules |
| `backend/pipeline.py` | Runs the engines in order for one project |
| `backend/api/`, `backend/auth.py` | REST API and access rules |
| `backend/mcp_server.py` | MCP tools |
| `frontend/js/views/` | One module for each step; no build step and no dependencies |
| `desktop/`, `mobile/`, `packaging/`, `deploy/` | Installers and server setup |
| `scripts/` | Version, icons and screenshots |
| `docs/` | User guide, privacy page and texts for app stores |

**Release**: run `python3 scripts/bump_version.py <version>`, add the changes to [CHANGELOG.md](CHANGELOG.md), commit, and push the tag `v<version>`. The workflow tests, builds all installers and creates a draft release. It signs them when the repository has the secrets listed in `.github/workflows/release.yml`.

Questions and problems: [discussions](https://github.com/MinaryHub/panelcraft-ai/discussions) and [issues](https://github.com/MinaryHub/panelcraft-ai/issues). Security problems: [SECURITY.md](SECURITY.md).
