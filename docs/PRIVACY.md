# PanelCraft AI — Privacy Policy (draft)

> **Draft for review.** This text describes how the software behaves as of v0.10.0. Before publishing it in an app store, fill in the bracketed fields and have it reviewed by whoever is legally responsible for the release.

_Last updated: [YYYY-MM-DD] · Publisher: [Company / developer name] · Contact: [privacy contact e-mail]_

## Summary

PanelCraft AI is a local-first engineering tool. It has **no accounts, no sign-in, no advertising and no analytics or tracking**. Your projects stay on your device (or on the server you deploy it to) unless you choose to use an online feature listed below.

## Data the app stores

| Data | Where it is stored | Purpose |
| --- | --- | --- |
| Projects (loads, settings, layout positions), organization workspaces, company component catalog, EPLAN macro mappings, revisions, audit log | A local database file (`panelcraft.db`) on your device, or the PostgreSQL database of a server you operate | Core functionality |
| UI preferences (language, theme, last opened project, panel states) | Your browser / app local storage | Remember your preferences |
| Optional LLM settings (endpoint URL, model name, API key) | The local database | Connect to an AI service you choose |

The audit log records the display name configured in `PANELCRAFT_USER_NAME` (default "Local Engineer"); it does not collect personal identifiers on its own.

## Data that can leave your device

Only in these cases, and only to the destination shown:

1. **Update check (optional, on by default).** The app asks GitHub (`api.github.com`) for the latest release of the configured repository. The request contains the app version in the user-agent and no project data. You can turn this off under *Tools → Version & Auto-Update*.
2. **External / local LLM (optional, off by default).** If you configure an Ollama or OpenAI-compatible endpoint, the text you submit for AI drafting (RFP/spec text, interlock requirements) and the related project I/O list are sent to **that endpoint**. Its operator's privacy terms apply. The default "Built-in" engine runs fully offline.
3. **Links you open** (GitHub Issues, Discussions, Releases) open in your browser.
4. **Desktop auto-update** downloads installers from GitHub Releases.
5. **Android app.** The mobile app stores only the server address and UI preferences on the phone. Project data is exchanged over HTTPS with **the PanelCraft AI server whose address you enter** (your own or your organization's server); it is not sent anywhere else.

The app does not sell or share data with third parties and does not use your data to train AI models.

## Your control

- Export a project as JSON (*Projects → Export .json*) or the full engineering package at any time.
- Delete projects in *Projects*, or delete the database file to remove all data.
- Uninstalling the app removes the app; on desktop the data folder in your user profile can be deleted manually.

## Children

The app is a professional engineering tool and is not directed at children.

## Changes

We will update this page when the app's data handling changes and note the date above.

## Contact

[privacy contact e-mail / postal address]

---

# PanelCraft AI — 개인정보 처리방침 (초안)

> **검토용 초안입니다.** v0.10.0 기준 소프트웨어 동작을 설명합니다. 스토어에 게시하기 전에 [ ] 항목을 채우고 법적 책임자의 검토를 받으세요.

_최종 수정: [YYYY-MM-DD] · 배포자: [회사/개발자명] · 문의: [개인정보 문의 이메일]_

## 요약

PanelCraft AI는 로컬 우선 엔지니어링 도구입니다. **계정·로그인·광고·분석/추적 기능이 없습니다.** 아래의 온라인 기능을 직접 사용하지 않는 한 프로젝트 데이터는 사용자의 기기(또는 직접 운영하는 서버)에만 저장됩니다.

## 저장하는 정보

| 정보 | 저장 위치 | 목적 |
| --- | --- | --- |
| 프로젝트(부하·설정·배치 좌표), 조직 워크스페이스, 사내 부품 DB, EPLAN 매크로 매핑, 리비전, 작업 이력 | 기기의 로컬 DB 파일(`panelcraft.db`) 또는 직접 운영하는 PostgreSQL | 핵심 기능 |
| 화면 설정(언어, 테마, 마지막 프로젝트, 패널 접힘 상태) | 브라우저/앱 로컬 저장소 | 사용자 설정 기억 |
| 선택 사항인 LLM 설정(엔드포인트 URL, 모델명, API 키) | 로컬 DB | 사용자가 선택한 AI 서비스 연결 |

작업 이력에는 `PANELCRAFT_USER_NAME`에 설정한 표시 이름(기본값 "Local Engineer")이 기록되며, 그 외 개인 식별 정보는 수집하지 않습니다.

## 외부로 전송될 수 있는 정보

아래 경우에만, 표시된 대상으로만 전송됩니다.

1. **업데이트 확인(선택, 기본 켜짐).** GitHub(`api.github.com`)에 최신 릴리즈를 조회합니다. 요청에는 앱 버전만 포함되며 프로젝트 데이터는 포함되지 않습니다. *도구 → 버전 관리 · 자동 업데이트*에서 끌 수 있습니다.
2. **외부/로컬 LLM(선택, 기본 꺼짐).** Ollama 또는 OpenAI 호환 엔드포인트를 설정하면, AI 초안 작성을 위해 입력한 텍스트(RFP·사양, 인터록 요구사항)와 관련 I/O 목록이 **해당 엔드포인트**로 전송됩니다. 해당 운영자의 개인정보 정책이 적용됩니다. 기본값인 "내장" 엔진은 완전히 오프라인으로 동작합니다.
3. **사용자가 여는 링크**(GitHub Issues, Discussions, Releases)는 브라우저에서 열립니다.
4. **데스크톱 자동 업데이트**는 GitHub Releases에서 설치 파일을 내려받습니다.
5. **안드로이드 앱.** 모바일 앱은 서버 주소와 화면 설정만 휴대폰에 저장합니다. 프로젝트 데이터는 **사용자가 입력한 PanelCraft AI 서버**(본인 또는 소속 조직의 서버)와 HTTPS로만 주고받으며 다른 곳으로 전송되지 않습니다.

데이터를 제3자에게 판매·제공하지 않으며 AI 모델 학습에 사용하지 않습니다.

## 사용자 권리

- 언제든 프로젝트를 JSON(*프로젝트 → .json 내보내기*) 또는 전체 엔지니어링 패키지로 내보낼 수 있습니다.
- *프로젝트* 화면에서 삭제하거나, DB 파일을 지워 모든 데이터를 삭제할 수 있습니다.
- 앱을 삭제해도 데스크톱의 사용자 데이터 폴더는 남을 수 있으며 직접 삭제할 수 있습니다.

## 아동

전문 엔지니어링 도구로서 아동을 대상으로 하지 않습니다.

## 변경

데이터 처리 방식이 바뀌면 이 문서를 갱신하고 위 날짜를 수정합니다.

## 문의

[개인정보 문의 이메일 / 주소]
