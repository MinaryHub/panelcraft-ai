# PanelCraft AI user guide

[한국어](#사용-설명서)

PanelCraft AI assists a qualified engineer and does not replace one. Check every calculation, part number, dimension and safety function before you build a panel. The [limits](../README.md#limits) are listed in the README.

## 1. Start a project

**+ New project** offers two ways:

- **From a specification**: type or paste the text, or choose a PDF or text file. You see the loads that were found before the project is created. Values that were not in the text are marked, and they stay marked until you confirm or change them.
- **Empty project**: enter the loads yourself, import an Excel or CSV file, or insert a standard circuit.

**Open** lists all projects. Search, open, duplicate or delete them there, save one as a file, or open such a file as a new project.

Every change is saved at once. **Save** (`Ctrl`+`S`) also takes the value you are still typing and confirms that everything is stored. If the server cannot be reached, the change waits on the screen and is saved when the connection is back.

## 2. The seven steps

| Step | What you do there |
| --- | --- |
| 1 Specification | Standard, supply and ambient temperature; the load list; import; company parts; circuit macros. **More conditions** holds the installation, I/O spare, supply transformer, incoming cable and a tested short-circuit rating |
| 2 Sizing and BOM | Results of the calculation, temperature, bill of materials with search, sorting and photos. Open the lines below for selectivity, branch circuits and the supply of the panel's own equipment |
| 3 PLC and I/O | Rack, addresses, I/O list, program frame, interlock and alarm code from plain language |
| 4 Schematics | Sheets with zoom. Select a symbol to see its data |
| 5 Panel layout | Drag components, move them with the arrow keys or enter coordinates. Collisions and clearances are checked at once |
| 6 Design checks | Errors, warnings and notes. **Show the place** opens the field that solves the finding |
| 7 Revisions | Save, compare, submit, release and restore revisions |

**Company parts** come first when their rating fits. Write the voltage, the number of poles and the coil voltage into the specification, for example `3P 32A 480V` or `coil DC24V`: a part that contradicts the circuit is not used. State the breaking capacity in the column `Icu`; without it the check reports that it is not known.

An **existing incoming cable** is entered under *More conditions*. The checks then report when the main breaker does not protect it (`ERC-015`) or its voltage drop is high (`ERC-016`).

Every change updates all steps. **Undo** and **Redo** work for all changes to a project.

## 3. Release a design

1. Solve the errors in **Design checks**.
2. Save a revision and submit it for review.
3. A reviewer releases it. If errors are still open, the reviewer has to write down why this is acceptable, and the documents show it.
4. **Documents** of a revision always returns the documents as they were when the revision was saved, also after later changes or updates of the program.

Documents carry their status, such as *draft* or *released*, and list the values that nobody has confirmed.

## 4. Photos of parts

Photos appear in the bill of materials and in the engineering report. Add them one at a time, many at once by file name (the part number), or load them from the web sites of the manufacturers. Those pictures belong to the manufacturers. Check their terms before you pass documents on.

## 5. Keyboard

| Keys | Action |
| --- | --- |
| `Alt`+`1` … `Alt`+`7` | Open a step |
| `Ctrl`+`S` | Save and confirm |
| `Ctrl`+`Z`, `Ctrl`+`Shift`+`Z` | Undo, redo |
| `Enter`, `Shift`+`Enter` | Next or previous row of a table |
| Arrow keys, with `Shift` | Move the selected component by 10 mm or 50 mm |
| `Ctrl` + mouse wheel | Zoom a drawing |
| `?` | Show this list |

## 6. Where the data is

| Installation | Place | Backup |
| --- | --- | --- |
| Desktop app | `panelcraft.db` in the user folder: **File › Open data folder** (press `Alt` to see the menu) | Close the app and copy the file |
| Started from the source | `panelcraft.db` in the project folder | Stop the program and copy the file |
| Server | PostgreSQL | `pg_dump`, see the [README](../README.md#as-a-server-for-a-team) |
| Android app | On your server. The phone keeps the address, the session and the appearance | – |

A project backup file contains the input of one project. It contains no revisions, company parts or photos.

The Android app saves exported files in *Documents/PanelCraft AI*.

## 7. Problems

| Problem | What helps |
| --- | --- |
| The desktop app could not continue | **Restart**. If that does not help, send the file `server.log` from the log folder |
| "The server cannot be reached" | Check the network and the address. Changes that were not saved are listed as such |
| "Someone else changed this project" | Your screen shows the newer version. Make your change again |
| The Android app does not connect | The server needs HTTPS and `PANELCRAFT_CORS_ORIGINS=https://localhost` |
| Something else | [Report it](https://github.com/MinaryHub/panelcraft-ai/issues/new/choose) with the version from **Settings › Version and support**. Reports are public, so leave out customer data |

---

# 사용 설명서

PanelCraft AI는 자격을 갖춘 엔지니어를 돕는 도구이며 대신하지 않습니다. 제작 전에 모든 계산, 품번, 치수, 안전 기능을 확인하세요. 알려진 한계는 [README](../README.md#limits)에 있습니다.

## 1. 프로젝트 시작

**+ 새 프로젝트**에는 두 가지 방법이 있습니다.

- **사양서로 시작**: 글을 입력하거나 붙여 넣고, PDF나 텍스트 파일을 선택합니다. 찾은 부하를 확인한 뒤 프로젝트를 만듭니다. 원문에 없던 값은 표시되며, 확인하거나 고칠 때까지 표시가 남습니다.
- **빈 프로젝트**: 부하를 직접 입력하거나 Excel·CSV 파일을 가져오거나 표준 회로를 넣습니다.

**열기**에는 모든 프로젝트가 나옵니다. 여기서 검색·열기·복제·삭제하고, 프로젝트를 파일로 저장하거나 그 파일을 새 프로젝트로 엽니다.

변경은 바로 저장됩니다. **저장**(`Ctrl`+`S`)을 누르면 입력 중인 값까지 저장하고 결과를 알려 줍니다. 서버에 연결할 수 없으면 변경을 화면에 두었다가 연결되면 저장합니다.

## 2. 일곱 단계

| 단계 | 하는 일 |
| --- | --- |
| 1 사양·부하 | 규격, 전원, 주위 온도, 부하 목록, 가져오기, 사내 표준 부품, 회로 매크로. 설치 형태, I/O 예비율, 수전 변압기, 인입 케이블, 시험받은 단락 정격은 **상세 조건**에 있습니다 |
| 2 계산·부품표 | 계산 결과, 온도, 부품표(검색·정렬·사진). 보호협조, 분기 회로, 내부 기기 전원 회로는 아래 줄을 눌러 펼칩니다 |
| 3 PLC·I/O | 랙, 주소, I/O 목록, 프로그램 뼈대, 자연어로 만드는 인터록·알람 코드 |
| 4 회로도 | 시트별 도면과 확대. 심볼을 선택하면 기기 정보가 보입니다 |
| 5 중판 배치 | 기기를 끌거나 화살표 키로 옮기거나 좌표를 입력합니다. 충돌과 이격거리를 바로 검사합니다 |
| 6 설계 검증 | 오류, 경고, 참고. **해당 위치로 이동**을 누르면 고칠 칸이 열립니다 |
| 7 리비전 | 저장, 비교, 검토 요청, 승인, 복원 |

**사내 부품**은 정격이 맞으면 먼저 선정됩니다. 사양 칸에 전압, 극수, 코일 전압을 적어 주세요(예: `3P 32A 480V`, `코일 DC24V`). 회로와 맞지 않는 부품은 쓰지 않습니다. 차단용량은 `Icu` 열에 적고, 비워 두면 알 수 없다고 표시합니다.

**이미 설치된 인입 케이블**은 *상세 조건*에 입력합니다. 주 차단기가 케이블을 보호하지 못하면 `ERC-015`, 전압강하가 크면 `ERC-016`으로 알려 줍니다.

변경은 모든 단계에 바로 반영됩니다. **실행 취소**와 **다시 실행**은 프로젝트의 모든 변경에 적용됩니다.

## 3. 설계 승인

1. **설계 검증**의 오류를 해결합니다.
2. 리비전을 저장하고 검토를 요청합니다.
3. 검토자가 승인합니다. 오류가 남아 있으면 승인 사유를 적어야 하고, 이 사유는 문서에도 표시됩니다.
4. 리비전의 **산출물**은 이후에 설계나 프로그램이 바뀌어도 저장 당시의 문서를 그대로 내려받습니다.

문서에는 초안·승인 같은 상태와 아직 확인되지 않은 값이 표시됩니다.

## 4. 부품 사진

사진은 부품표와 설계 계산서에 나옵니다. 한 장씩 넣거나, 파일 이름(품번)으로 여러 장을 한 번에 넣거나, 제조사 사이트에서 가져올 수 있습니다. 제조사 사진의 권리는 제조사에 있으므로 문서를 외부에 전달하기 전에 이용 조건을 확인하세요.

## 5. 단축키

| 키 | 동작 |
| --- | --- |
| `Alt`+`1` … `Alt`+`7` | 단계 열기 |
| `Ctrl`+`S` | 저장하고 결과 표시 |
| `Ctrl`+`Z`, `Ctrl`+`Shift`+`Z` | 실행 취소, 다시 실행 |
| `Enter`, `Shift`+`Enter` | 표의 다음 행, 이전 행 |
| 화살표 키, `Shift`와 함께 | 선택한 기기를 10 mm, 50 mm 이동 |
| `Ctrl` + 마우스 휠 | 도면 확대·축소 |
| `?` | 단축키 목록 |

## 6. 데이터 위치

| 설치 방식 | 위치 | 백업 |
| --- | --- | --- |
| 데스크톱 앱 | 사용자 폴더의 `panelcraft.db`: **파일 › 데이터 폴더 열기** (`Alt`를 누르면 메뉴가 보입니다) | 앱을 닫고 파일을 복사 |
| 소스에서 실행 | 프로젝트 폴더의 `panelcraft.db` | 프로그램을 멈추고 파일을 복사 |
| 서버 | PostgreSQL | `pg_dump`, [README](../README.md#as-a-server-for-a-team) 참고 |
| Android 앱 | 접속한 서버. 휴대폰에는 주소, 로그인 상태, 화면 설정만 저장 | – |

프로젝트 파일(`.panelcraft.json`)에는 프로젝트 하나의 입력값이 들어 있습니다. 리비전, 사내 부품, 사진은 들어 있지 않습니다.

Android 앱은 내보낸 파일을 *Documents/PanelCraft AI*에 저장합니다.

## 7. 문제 해결

| 증상 | 해결 방법 |
| --- | --- |
| 데스크톱 앱을 계속 실행할 수 없다고 나옴 | **다시 시작**을 누릅니다. 계속되면 로그 폴더의 `server.log`를 보내 주세요 |
| 서버에 연결할 수 없다고 나옴 | 네트워크와 주소를 확인합니다. 저장되지 않은 변경은 화면에 표시됩니다 |
| 다른 사람이 프로젝트를 변경했다고 나옴 | 화면에 최신 내용이 보입니다. 변경을 다시 입력하세요 |
| Android 앱이 연결되지 않음 | 서버에 HTTPS와 `PANELCRAFT_CORS_ORIGINS=https://localhost` 설정이 필요합니다 |
| 그 밖의 문제 | **설정 › 버전 및 지원**의 버전과 함께 [알려 주세요](https://github.com/MinaryHub/panelcraft-ai/issues/new/choose). 공개 게시판이므로 고객 정보는 빼 주세요 |
