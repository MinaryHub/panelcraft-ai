<p align="center">
  <img src="assets/icons/icon-256.png" alt="PanelCraft AI Icon" width="110" />
</p>

<h1 align="center">PanelCraft AI</h1>

<p align="center">
  <strong>B2B Cloud SaaS Control Panel SSOT Design Automation Platform (v0.10.0)</strong><br />
  MCP Server (Stdio &amp; HTTP) · IEC 60909 Short-Circuit &amp; Selectivity · IEC 60890 Thermal · EPLAN .ema Editor · Multi-Tenant RBAC · 2D Drag-and-Drop
</p>

---

## 실무 적용 전 확인 (Before using it on a real project)

이 도구는 설계 **초안과 검토 자료**를 만듭니다. 아래 항목은 사람이 확인해야 합니다.

1. **사내 부품 DB를 먼저 등록하세요.** 내장 카탈로그의 형번과 정격은 제조사·판매사 자료와 대조했지만, 모든 품목의 단종 여부와 최신판까지 확인한 것은 아닙니다. 단가·납기·발열은 추정값입니다. 배치도의 차단기와 인버터 크기는 제조사 자료의 값이고, 서보 드라이브 일부와 나머지 기기는 정격별 대표 크기입니다. 사내 부품의 Icu는 사용 전압 기준 값으로 넣으세요. BOM에 `참고품목`으로 표시되고, `BOM-001` 경고는 확인된 부품으로 바뀔 때까지 남습니다.
2. **`검증` 화면의 ERROR를 모두 해결하세요.** `미선정`은 카탈로그에 충분한 용량의 부품이 없다는 뜻입니다. 오류가 남은 채 발행하려면 사유를 적어야 하고, 그 사유가 모든 도서에 인쇄됩니다.
3. **`[가정]` 표시 값을 확인하세요.** 가져온 파일이나 사양서에 없어서 가정한 값입니다.
4. **전원 조건은 실측·협의 값을 넣으세요.** 변압기 용량, %Z, 간선 길이와 굵기에 따라 단락전류와 차단용량 판정이 달라집니다.
5. **안전회로는 별도로 검증하세요.** 이 도구는 달성 PL/SIL을 계산하지 않습니다. ISO 13849-1/-2에 따른 위험성 평가, PL 계산, 유효성 확인이 필요합니다.
6. **PLC 코드와 EPLAN 파일은 해당 툴에서 열어 확인하세요.** GX Works3·XG5000·TIA Portal 등에서의 컴파일과 EPLAN 가져오기는 시험하지 않았습니다. 생성한 ST는 안전 기능이 아닌 일반 제어용입니다.
7. **따로 정해야 하는 것**: 부품표에서 제조사가 `-`인 품목(강압 변압기, 서킷 프로텍터, 소형 차단기, 서지 억제기, 전선)의 형번과 `단가 없음` 품목의 단가. 소형 차단기는 설치점 단락전류 이상의 차단용량으로 고르세요.
8. **자격 있는 전기 기술자의 검토와 승인** 없이 제작·시공에 쓰지 마세요.

---

## 사용 순서

위쪽 `새로 만들기`로 프로젝트를 만들고 왼쪽 메뉴의 번호 순서대로 진행합니다. 값을 바꾸면 자동으로 저장되고 모든 결과가 다시 계산됩니다. 범위를 벗어난 값은 빨간 테두리로 표시되고, 그 값만 고칠 때까지 저장되지 않습니다.

1. **부하 입력**: 사양서 읽기, 엑셀 가져오기, 직접 입력 중 하나로 시작합니다. 전원·규격·제조사는 `설계 조건`에서 바꿉니다.
2. **용량 · 부품표**: 부품표를 확인하고 `제조사 사진 채우기`로 실제 제품 사진을 넣습니다. 단락전류, 발열, 보호협조, 회로별 계산식은 아래 접힌 항목에 있습니다.
3. **PLC**, 4. **회로도**, 5. **배치도**: 결과를 확인하고, 배치도에서는 부품을 끌어서 옮깁니다. PLC 베이스·커넥터·전원, 접촉기 구동용 중간 릴레이, 냉각기 전원 회로도 자동으로 들어갑니다.
6. **검증**: 오류마다 있는 버튼을 누르면 고칠 화면이 열립니다.
7. **발행**: 리비전으로 저장하고 발행합니다.

파일은 위쪽 `내려받기`에서 받습니다. 조직, 언어, AI 엔진, 업데이트는 `메뉴`에 있습니다.

**프로젝트 만들기·불러오기·저장** (위쪽 단추)

- **새로 만들기**: 빈 프로젝트로 시작하거나 사양서에서 초안을 만듭니다.
- **불러오기**: 저장된 프로젝트를 이름·번호·고객사로 찾아 엽니다. `파일에서 열기`로 파일로 저장해 둔 프로젝트도 엽니다. 다시 실행하면 마지막에 열었던 프로젝트가 나옵니다.
- **저장** (`Ctrl+S`): 바꾼 값은 자동으로 저장되므로 꼭 누를 필요는 없습니다. 서버에 연결되지 않으면 `저장 안 됨`이 나오고, 입력한 값을 화면에 남겨 두었다가 연결되면 저장합니다. 그동안 창을 닫으면 없어집니다.
- 저장 옆 `▾`: `다른 이름으로 저장`은 새 번호로 복사합니다. `파일로 저장`은 `번호.panelcraft.json` 파일을 만듭니다. 다른 컴퓨터나 다른 조직에서 열 수 있습니다.
- 파일에는 설계 조건, 부하, 옮긴 기기 위치만 들어 있습니다. **리비전, 제품 사진, 사내 부품 DB와 단가는 들어 있지 않습니다.** 여는 쪽 DB에 없는 사내 부품은 이름을 알려 주고 다른 부품으로 계산합니다. 전체 백업은 데이터베이스를 백업하세요.

**제품 사진**: 부품표의 `제조사 사진 채우기`를 누르면 사진이 없는 품목의 사진을 제조사 홈페이지에서 받아 저장합니다 (LS일렉트릭, 미쓰비시, 오므론, 슈나이더, 후지, 벡호프, 리탈). 해당 형번이 아니라 같은 시리즈 다른 제품의 사진이면 `시리즈`로 표시하고 사진 속 제품 이름과 출처를 보여 줍니다. 직접 넣은 사진은 바꾸지 않습니다.

- 나머지 품목은 `+ 사진`에서 파일 선택, 휴대폰 촬영, 붙여넣기(Ctrl+V), 끌어 놓기로 넣거나, 파일 이름을 형번으로 해서 `사진 여러 장 넣기`로 한 번에 넣습니다. ABB, 지멘스, 로크웰, 피닉스컨택트, 필츠, 샤프너, 오토닉스, IDEC는 사이트가 자동 접속을 거절하거나 응답하지 않아 직접 넣어야 합니다.
- 한 번 등록하면 조직의 모든 프로젝트와 인쇄용 계산서에 나옵니다.
- 사진의 저작권은 제조사에 있고 프로그램에는 들어 있지 않습니다. 계산서를 외부에 내보내기 전에 제조사의 사용 조건을 확인하세요.
- 서버가 인터넷에 접속할 수 있어야 합니다. 접속하는 주소는 `backend/maker_photos.py`에 모두 적혀 있습니다.

---

## Key Capabilities

- **Model Context Protocol (MCP) Server — Stdio & Streamable HTTP (`v0.8.0`)**: Connect Claude Desktop, Cursor, Windsurf, VS Code, or Antigravity directly to PanelCraft AI via `python3 -m backend.mcp_server` (Stdio) or `POST /mcp` (Streamable HTTP) with **12 engineering tools**, **7 `panelcraft://` resources**, **3 engineering prompts**, RBAC token enforcement, and an in-app **MCP Tool Playground**.
- **IEC 60909 Short-Circuit, Breaker Selectivity & IEC 60890 Precision Thermal (`v0.7.0`)**: Prospective 3-phase fault current ($I''_{k3}$), peak $i_p$, main/branch $I_{cu}$ breaking check (`ERC-005`), upstream/downstream selectivity matrix (`TOTAL`/`PARTIAL`/`NON-SEL`, `ERC-006`), and IEC 60890 effective enclosure dissipation ($A_e$, $P_{\text{nat}}$, uncooled vs cooled temperature, automatic Rittal TopTherm Fan / Blue e+ Panel AC BOM sizing).
- **Company EPLAN Electric P8 `.ema` Macro Library Editor & XML Exporter (`v0.7.0`)**: Manage tenant-scoped `.ema` macro paths, Variants (`A–P`), and Placeholder Object variables; auto-applied across EPLAN AML, schematics, standalone `.ema` XML export (`<EplanPxfRoot>` / `<O117>` / `<ValueSet>`), and Full Engineering ZIP (`EPLAN/macros/*.ema`).
- **Multi-Tenant B2B Cloud SaaS, JWT Auth & 4-Role RBAC (`v0.6.0`)**: Organization workspaces (`Org`), PBKDF2-SHA256 + HS256 JWT authentication, 4-role RBAC (`admin`, `reviewer`, `designer`, `viewer`) enforced on mutations and `Released` revision approvals, audit trail, and unified **SQLite / PostgreSQL (`DATABASE_URL`)** database adapter with Docker Compose.
- **Interactive 2D Mounting Plate Drag-and-Drop, Collision & Wire BOM (`v0.6.0`)**: 10mm grid-snapped SVG Drag-and-Drop placement with persisted coordinates, real-time collision (`LAY-001`), plate boundary (`LAY-002`), and drive thermal clearance (`LAY-003`) alerts synced to Rule Checks, Thermal Heatmap overlay, 1:1 mm DXF, and **Manhattan duct-routed Panel Internal Wire length estimation** automatically injected into the Unified BOM (`M`).
- **Deterministic Electrical Sizing, 7 Electrical Vendors, 6 PLC Vendors & Multi-Sheet Schematics**: UL 508A / IEC 60204-1 / KS C IEC 60364, step-down transformer sizing, PLCopen TC6 XML, auto-paginated schematics & multi-sheet DXF, Excel/CSV & PDF RFP LLM Gateway, and GitHub Auto-Update + Issues/Discussions.

---

## MCP (Model Context Protocol) Integration

PanelCraft AI exposes its full electrical control-panel SSOT engine via **MCP (`2025-03-26` / `2024-11-05`)**:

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

Or connect remotely via **Streamable HTTP** (`POST https://<host>/mcp` with `Authorization: Bearer <JWT>`). On a shared server the stdio process needs the token in `PANELCRAFT_MCP_TOKEN`; tools see only the organization of that user.

---

## Screenshots

| Step 1: Loads | Step 5: Panel layout |
| :---: | :---: |
| ![Specs & Import](screenshots/01_specs_and_import_en.png) | ![2D Mounting Plate](screenshots/05_mounting_plate_2d_layout_en.png) |

| Step 2: Sizing and parts list | 한국어 화면 |
| :---: | :---: |
| ![Sizing & BOM](screenshots/02_sizing_and_bom_en.png) | ![한국어 화면](screenshots/07_korean_ui_ko.png) |

---

## Cross-Platform & Cloud SaaS Deployment

### 1-A. 한 사람이 쓰는 PC (SQLite, 로그인 없음)
```bash
pip install -r requirements.txt
uvicorn backend.main:app --port 8000      # http://127.0.0.1:8000
```
이 방식은 **같은 컴퓨터에서만** 접속됩니다. 처음 실행하면 예제 프로젝트가 들어 있습니다. 데이터는 `panelcraft.db`(`PANELCRAFT_DB_PATH`로 변경)에 저장됩니다.

### 1-B. 회사 공용 서버 (Docker Compose: nginx HTTPS + FastAPI + PostgreSQL 16)
```bash
cp .env.example .env             # 필수 값 4개를 채웁니다 (파일 안의 openssl 명령 참고)
mkdir -p deploy/certs            # fullchain.pem, privkey.pem 을 넣습니다 (사내 CA 또는 공인 인증서)
docker compose up -d --build
```
- 첫 관리자는 `.env`의 `PANELCRAFT_ADMIN_EMAIL`/`PANELCRAFT_ADMIN_PASSWORD`로 만들어집니다. 로그인한 뒤 오른쪽 위 `메뉴 > 계정 · 사용자`에서 비밀번호를 바꾸고 사용자를 추가하세요.
- 권한 (권한이 없는 단추는 화면에 나오지 않습니다): `viewer` 열람 · `designer` 편집과 초안 리비전 · `reviewer` 발행 승인 · `admin` 사용자와 조직 관리. 조직(Org)끼리는 서로의 데이터를 볼 수 없습니다.
- 8000 포트를 외부에 열지 마세요. 로그인 시도 제한은 nginx가 넘겨주는 접속 주소를 사용합니다.
- 사내 인증서를 쓰면 `docker compose restart nginx`로 갱신한 인증서를 적용합니다.

**백업과 복원** (리비전에 발행 도면이 들어 있으므로 매일 백업하세요)
```bash
docker compose exec -T postgres pg_dump -U panelcraft -Fc panelcraft > panelcraft_$(date +%F).dump
docker compose exec -T postgres pg_restore -U panelcraft -d panelcraft --clean --if-exists < panelcraft_2026-01-31.dump
sqlite3 panelcraft.db ".backup panelcraft_backup.db"     # 1-A 방식
```

### 2. Desktop Installers — Windows (`.exe`), macOS (`.dmg`, Apple Silicon), Linux (`.AppImage`/`.deb`)
```bash
# Bundle embedded Python backend binary
pip install pyinstaller
pyinstaller --clean --distpath dist/backend packaging/panelcraft-backend.spec

# Build platform installer with Electron + Auto-Updater
cd desktop
npm install
npm run dist:win    # Windows installer and portable .exe
npm run dist:mac    # macOS (.dmg arm64)
npm run dist:linux  # Linux (.AppImage + .deb)
```

### 3. Android Installer (`.apk` / `.aab`) & PWA
- **PWA**: Open PanelCraft AI in Chrome on Android and tap **Install App** (`manifest.json` + `sw.js`).
- **Native Android APK/AAB (Capacitor)**: 회사 공용 서버(1-B)의 `https://` 주소를 로그인 화면에 입력해 사용합니다. 서명 키는 직접 설정해야 합니다.
```bash
cd mobile
npm install
npm run cap:add:android
npm run android:apk   # or npm run android:aab
```

### 4. Automated GitHub Releases & Version Bumping
```bash
python3 scripts/bump_version.py 0.4.0
git tag v0.4.0 && git push origin v0.4.0
```
Pushing a `v*.*.*` tag automatically triggers [`.github/workflows/release.yml`](.github/workflows/release.yml) to build and attach Windows, macOS, Linux, and Android installers to GitHub Releases.

---

## Community (Issues & Discussions)
- **Bug Reports & Feature Requests**: Use the **Community ▾** menu inside the app or open an issue via `.github/ISSUE_TEMPLATE/`.
- **Questions, Standards & Ideas**: Join **GitHub Discussions** directly from the app header.

## Running Tests
```bash
python3 -m unittest discover -s tests -v

# HTTP tests on PostgreSQL (each server uses its own schema)
TEST_DATABASE_URL=postgresql://user:password@127.0.0.1:5432/testdb python3 -m unittest tests.test_http_api -v
```
