# Texts for app stores

Pictures: `node scripts/screenshots.js store` (see the script) writes them to `dist/store/`. The [privacy page](PRIVACY.md) has to be completed and published first.

The stores need signed files, see `.github/workflows/release.yml`. Google Play takes the `.aab` file.

| | English | 한국어 |
| --- | --- | --- |
| Name | PanelCraft AI | PanelCraft AI |
| Short text (up to 80) | Control panel design: sizing, BOM, PLC I/O, schematics and panel layout | 제어반 설계 자동화: 용량 계산, 부품표, PLC I/O, 회로도, 중판 배치 |
| Subtitle (up to 30) | Control panel design | 제어반 설계 자동화 |
| Keywords (up to 100) | control panel,electrical,EPLAN,PLC,BOM,schematic,IEC 60204,UL 508A,panel layout | 제어반,전기설계,EPLAN,PLC,부품표,회로도,IEC 60204,UL 508A,중판 배치 |
| Category | Productivity | 생산성 |

## Description

PanelCraft AI turns one load list into a complete draft for an industrial control panel. Every change updates sizing, bill of materials, PLC I/O, schematics and panel layout together.

- Read a specification as text or PDF, or import an Excel list
- Currents, wires with voltage drop, breakers, contactors, drives, transformer and 24 V supply
- Short circuit (IEC 60909), selectivity, temperature and cooling (IEC 60890)
- Bill of materials with 7 vendors. Your company parts come first
- Rack, addresses and I/O list for 6 PLC families, Structured Text and PLCopen XML
- Power, safety and I/O schematics as SVG and DXF, AutomationML and parts list for EPLAN
- Mounting plate to scale with drag and drop, collision and clearance checks
- Design checks for IEC 60204-1, UL 508A and KS C IEC 60364
- Revisions with review, release and documents that stay as they were saved
- English and Korean, light and dark, usable with the keyboard

The calculation works without a network and always gives the same result for the same input. A language model is optional.

PanelCraft AI assists a qualified engineer and does not replace one. Check every calculation, part number, dimension and safety function before you build a panel.

*Android:* the app connects to a PanelCraft AI server of your company. It does not work without one.

## 설명

PanelCraft AI는 부하 목록 하나로 산업용 제어반의 설계 초안 전체를 만듭니다. 값을 고치면 용량 계산, 부품표, PLC I/O, 회로도, 중판 배치가 함께 바뀝니다.

- 글이나 PDF 사양서를 읽고 Excel 목록을 가져옵니다
- 전류, 전압강하를 고려한 전선, 차단기, 접촉기, 드라이브, 변압기, 24 V 전원 선정
- 단락전류(IEC 60909), 보호협조, 온도와 냉각(IEC 60890)
- 전장 제조사 7곳의 부품표. 사내 표준 부품을 먼저 적용합니다
- PLC 6개 기종의 랙·주소·I/O 목록, Structured Text, PLCopen XML
- 동력·안전·I/O 회로도 SVG와 DXF, EPLAN용 AutomationML과 부품 목록
- 실제 치수의 중판 배치, 끌어서 이동, 충돌과 이격거리 검사
- IEC 60204-1, UL 508A, KS C IEC 60364 기준 설계 검증
- 검토와 승인을 거치는 리비전, 저장 당시 그대로 보관되는 산출물
- 한국어와 영어, 밝은 화면과 어두운 화면, 키보드 조작

계산은 네트워크 없이 동작하며 같은 입력에는 항상 같은 결과가 나옵니다. 언어 모델은 선택 사항입니다.

PanelCraft AI는 자격을 갖춘 엔지니어를 돕는 도구이며 대신하지 않습니다. 제작 전에 모든 계산, 품번, 치수, 안전 기능을 확인하세요.

*Android:* 회사의 PanelCraft AI 서버에 접속하는 앱입니다. 서버 없이는 동작하지 않습니다.

## Answers for the data forms of the stores

- The developer collects and shares no data.
- The Android app sends projects and the sign-in over HTTPS to the server that the user enters.
- A user deletes projects in the app. The administrator of the server disables accounts.
