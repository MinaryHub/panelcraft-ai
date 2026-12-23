# PanelCraft AI — User Guide

PanelCraft AI keeps one source of truth for a control panel (the load schedule and project settings) and derives every deliverable from it. Edit once; sizing, BOM, PLC I/O, schematics, layout and verification follow.

## 1. Start a project

- **AI draft** (`✦ AI Spec · RFP Draft`): describe the machine in English or Korean, pick a preset, or upload an RFP (PDF/TXT/MD). `Ctrl+Enter` generates. The built-in engine works offline; *Tools → AI / LLM Gateway* connects Ollama or an OpenAI-compatible endpoint.
- **Projects** (`☰` next to the project selector): search, open, duplicate, delete, **export a project as `.json`** (backup / hand-over) and **import** one.
- **Organizations** (`+` next to Org): separate workspaces with their own projects, company catalog and EPLAN macros.

## 2. The seven steps (`Alt+1` … `Alt+7`)

| Step | What you do |
| --- | --- |
| 01 Specs · Excel Import | Project profile (standard, power system, vendor, PLC, ambient, I/O spare, supply transformer, enclosure). Edit loads inline — `Enter` saves and moves down. Import an Excel/CSV load schedule or a company catalog (drag & drop). Insert standard EPLAN macros. Large lists are paged with search. |
| 02 Sizing · BOM | Power/SMPS sizing, IEC 60909 short-circuit & selectivity, IEC 60890 thermal & cooling, unified BOM (search + sortable columns), calculation audit trail. |
| 03 PLC · I/O · Interlock | Rack layout, I/O table (filter/search), natural-language interlock generator (kept per project), ST scaffold. |
| 04 Schematics · Terminals | Multi-sheet IEC 61082 schematics (click a symbol to inspect, `Ctrl+scroll` to zoom), terminal & wire list. |
| 05 2D Panel Layout | Drag parts, or Tab to a part and use arrow keys (10 mm, `Shift` 50 mm). Collision/clearance checks and wire lengths update the BOM. |
| 06 Verify · AI Review | ERC/DRC findings by severity; click a target to jump to the load, PLC slot, device or enclosure. FAT/SAT checklist export. |
| 07 Versions · ECN | Save revisions (Draft → In Review → Released), compare two revisions, roll back; organization audit log. |

## 3. Everyday tools

- **Undo / Redo**: `↶ ↷` or `Ctrl+Z` / `Ctrl+Shift+Z` — covers edits, adds/removes, vendor/PLC switches, macro inserts, imports, layout moves and restores.
- **Export** menu: full engineering package (.zip), printable dossier, EPLAN AML/.ema/parts list, PLCopen XML, ST, DXF (schematic & plate), BOM / I/O / terminal / wire-label CSV, FAT/SAT checklist. Browser print (`Ctrl+P`) prints the current step without the app chrome.
- **Language** `EN | 한` (`Alt+L`) also switches server-generated text and exports.
- **Theme** (*Tools → Theme*): System / Light / Dark.
- **Shortcuts**: press `?`.

## 4. Android app

The Android app is a companion to a PanelCraft AI server you run. On first launch enter the server address (`https://…`); change it later under *Tools → Server connection*. The server needs `PANELCRAFT_ALLOWED_ORIGINS=https://localhost` and its name in `PANELCRAFT_ALLOWED_HOSTS` (see [mobile/README.md](../mobile/README.md)). Exports, templates and project backups are saved to *Documents/PanelCraft AI* on the phone; tap **Share** in the message to send them to Files, Drive, mail or another app (on older phones the share sheet opens directly).

## 5. Data & backup

- Desktop/local: everything is stored in a local database file (`panelcraft.db`; the desktop app keeps it in your user profile). Back up that file, or export projects as `.json`.
- Server/Docker: data lives in the `panelcraft_data` / `panelcraft_pgdata` volumes.
- See [PRIVACY.md](PRIVACY.md) for what can leave the device (update check, optional LLM).

## 6. Troubleshooting

| Symptom | Fix |
| --- | --- |
| "Network error — check that the backend is running" | Start the server (`uvicorn backend.main:app`) or restart the desktop app. |
| A cell turns red | The value is out of range (e.g. quantity 1–1000); the message says the limit. |
| `403 Cross-site request blocked` from another web page or tool | The local server only accepts same-origin browser requests; call it without an `Origin` header or add the origin to `PANELCRAFT_ALLOWED_ORIGINS`. |
| Reach the server under another host name | Add it to `PANELCRAFT_ALLOWED_HOSTS`. |
| Report a bug | *Tools → Report Bug* (GitHub Issues). Include the app version (top-left) and the request ID from the error if shown. |

---

# PanelCraft AI — 사용 설명서 (요약)

- **시작:** `✦ AI 사양 · RFP 초안`으로 사양을 입력하거나 RFP를 올립니다(Ctrl+Enter로 생성). `☰` 프로젝트 관리에서 검색·열기·복제·삭제·**.json 내보내기/가져오기**를 합니다.
- **7단계(`Alt+1`~`Alt+7`):** 사양·임포트 → 용량·BOM → PLC·I/O·인터록 → 회로도·단자대 → 2D 배치 → 검증 → 버전관리. 부하 표에서 고친 값은 모든 산출물에 즉시 반영됩니다.
- **편의 기능:** 실행 취소/다시 실행(`Ctrl+Z`/`Ctrl+Shift+Z`), BOM 검색·정렬, 검증 항목 클릭 시 해당 위치로 이동, 배치 부품 키보드 이동(방향키 10mm, Shift 50mm), 언어 전환(`Alt+L`), 테마(도구 → 테마), 단축키 목록(`?`), 현재 화면 인쇄(`Ctrl+P`).
- **안드로이드:** 직접 운영하는 PanelCraft AI 서버에 연결해 사용합니다. 처음 실행할 때 서버 주소(https://…)를 입력하고, 나중에 도구 → 서버 연결에서 바꿀 수 있습니다.
- **데이터:** 로컬 DB 파일(`panelcraft.db`)에 저장됩니다. 파일을 백업하거나 프로젝트를 .json으로 내보내세요. 외부 전송 범위는 [PRIVACY.md](PRIVACY.md)를 참고하세요.
- **문제 해결:** 빨간 칸은 허용 범위를 벗어난 값입니다. 오류가 계속되면 도구 → 버그 제보로 앱 버전과 오류의 요청 ID를 알려 주세요.
