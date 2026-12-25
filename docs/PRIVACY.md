# Privacy

[한국어](#개인정보-처리)

> This page describes what the software does. Before you publish it as the privacy policy of an app store entry or a service, add your company, a contact and the date, and have it reviewed by the person who is responsible for data protection.

PanelCraft AI contains no advertising, no analytics and no tracking. The developers receive no data from your installation.

## What is stored

| Data | Where |
| --- | --- |
| Projects, revisions with their documents, company parts, macros and photos | The database of your installation: a file on your computer, or PostgreSQL on your server |
| On a server: name, email address, role and password of each user. The password is stored as a salted hash | The database of the server |
| Change history: who changed what and when | The same database |
| Settings of the AI engine, including its key without encryption | The same database |
| Language, theme, last project and, on a server, the session | The browser or app |

## What leaves the installation

| When | What is sent | To |
| --- | --- | --- |
| Update check at the start. You can turn it off in **Settings › Version and support**; the desktop app also looks for updates by itself | The version of the program | GitHub |
| You choose an AI engine other than the built-in one and use it | The specification or the interlock requirement, and the related I/O list | The address that you entered |
| You load photos from manufacturers | The request for the picture of a part | The web site of the manufacturer |
| You use the Android app or a browser | Your projects | Your own server |
| You connect an assistant through MCP | The answers of the tools that it calls | The assistant |

Each of these services applies its own terms. The built-in engine works without a network.

## Delete data

Deleting a project also deletes its revisions and their documents. To delete everything, remove the database: **File › Open data folder** in the desktop app, or the volume of the server. Uninstalling the desktop app keeps the data folder.

---

# 개인정보 처리

> 이 문서는 소프트웨어의 동작을 설명합니다. 앱 스토어나 서비스의 개인정보 처리방침으로 게시하기 전에 회사명, 연락처, 날짜를 넣고 개인정보 책임자의 검토를 받으세요.

PanelCraft AI에는 광고, 분석, 추적 기능이 없습니다. 개발자는 설치된 프로그램에서 어떤 데이터도 받지 않습니다.

## 저장하는 정보

| 정보 | 위치 |
| --- | --- |
| 프로젝트, 리비전과 산출물, 사내 부품, 매크로, 사진 | 설치한 곳의 데이터베이스: 내 컴퓨터의 파일 또는 서버의 PostgreSQL |
| 서버: 사용자 이름, 이메일, 역할, 비밀번호. 비밀번호는 솔트를 더한 해시로 저장 | 서버의 데이터베이스 |
| 변경 이력: 누가 언제 무엇을 바꿨는지 | 같은 데이터베이스 |
| AI 엔진 설정. 키는 암호화하지 않고 저장 | 같은 데이터베이스 |
| 언어, 화면 색상, 마지막 프로젝트, 서버의 로그인 상태 | 브라우저 또는 앱 |

## 외부로 보내는 정보

| 경우 | 보내는 내용 | 받는 곳 |
| --- | --- | --- |
| 시작할 때 업데이트 확인. **설정 › 버전 및 지원**에서 끌 수 있으며, 데스크톱 앱은 별도로 업데이트를 확인합니다 | 프로그램 버전 | GitHub |
| 내장 엔진이 아닌 AI 엔진을 선택해 사용할 때 | 사양서 또는 인터록 요구사항과 관련 I/O 목록 | 직접 입력한 주소 |
| 제조사 사진을 가져올 때 | 부품 사진 요청 | 제조사 웹사이트 |
| Android 앱이나 브라우저를 사용할 때 | 프로젝트 | 직접 운영하는 서버 |
| MCP로 AI 도구를 연결할 때 | 도구가 호출한 결과 | 연결한 AI 도구 |

각 서비스에는 해당 서비스의 약관이 적용됩니다. 내장 엔진은 네트워크 없이 동작합니다.

## 삭제

프로젝트를 삭제하면 리비전과 산출물도 함께 삭제됩니다. 전부 지우려면 데이터베이스를 삭제하세요. 데스크톱 앱은 **파일 › 데이터 폴더 열기**, 서버는 해당 볼륨입니다. 데스크톱 앱을 제거해도 데이터 폴더는 남습니다.
