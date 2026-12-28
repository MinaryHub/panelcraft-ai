/** Texts in English and Korean. Fixed page parts use data-i18n / data-i18n-ph; views use t() or tr(). */

const STORAGE_KEY = "panelcraft_lang";

export const DICT = {
  en: {
    pageTitle: "PanelCraft AI — Control Panel Design",

    // Top bar and menus
    btnNew: "New ▾",
    btnOpen: "Open",
    saveAs: "Save as another project",
    saveAsSub: "A copy with its own number; this one stays as it is",
    saveFile: "Save to a file",
    saveFileSub: "To keep it, or to open it on another computer (.json)",
    openFile: "Open a file",
    openFileSub: "A project saved to a file (.panelcraft.json)",
    newFromSpec: "From a specification",
    newFromSpecSub: "Reads the loads from a PDF or text and makes a draft",
    newEmpty: "Empty project",
    newEmptySub: "Enter the loads yourself or import an Excel file",
    project: "Project",
    saved: "All changes saved",
    unsaved: "Not saved",
    saving: "Saving…",
    exportBtn: "Download ▾",
    expAll: "Everything (.zip)",
    expReport: "Calculation report, printable (.html)",
    expBom: "Parts list (.csv)",
    expDxf: "Schematics (.dxf)",
    expLayoutDxf: "Panel layout 1:1 (.dxf)",
    expPlcSt: "PLC code (.st)",
    expMore: "Other formats",
    expIo: "PLC I/O list (.csv)",
    expTerm: "Terminals and wires (.csv)",
    expLabels: "Wire labels (.csv)",
    expFat: "FAT / SAT checklist (.md)",
    expPlcopen: "PLCopen XML (.xml)",
    expAml: "EPLAN AML (.aml)",
    expEma: "EPLAN macro (.ema)",
    expEplanParts: "EPLAN parts (.csv)",
    menu: "Menu",
    mnAccount: "Account and users",
    org: "Organization",
    mnNewOrg: "+ Add organization",
    language: "Language",
    mnLlm: "AI engine",
    mnMcp: "Connect other AI tools (MCP)",
    mnUpdate: "Version and updates",
    mnHelp: "Report a problem",
    mnDelete: "Delete this project",

    // Steps
    navLoads: "Loads",
    navBom: "Sizing · Parts",
    navIo: "PLC",
    navSchematic: "Schematics",
    navLayout: "Panel layout",
    navVerify: "Checks",
    navRevisions: "Release",
    navLibrary: "Company parts",

    // Load types
    lt_motor_inv: "Inverter motor",
    lt_motor_dol: "Direct motor",
    lt_servo: "Servo",
    lt_heater: "Heater",
    lt_solenoid_group: "Solenoids (24V)",
    lt_sensor_group: "Sensors (24V)",
    lt_safety_circuit: "Safety circuit",

    // Draft from a specification
    specTitle: "Create a draft from a specification",
    specFile: "Specification file (PDF, TXT, MD)",
    specText: "or paste the text",
    specTextPh: "e.g. 3P 380V, conveyor inverter 1.5kW 4 units, servo 750W 2 axes, solenoids 12 ea, sensors 16 ea, 2 emergency stops PLd",
    specExamples: "Examples:",
    specEx1: "Conveyor line",
    specEx2: "Chemical process",
    specEx3: "Gantry cell",
    specName: "Project name (optional)",
    btnMakeDraft: "Create draft",
    btnCancel: "Cancel",

    // AI engine
    llmTitle: "AI engine",
    llmSub: "Used only for reading specifications and writing interlock code. Electrical calculations never use AI.",
    llmProvider: "Engine",
    llmOptBuiltin: "Built-in (nothing leaves this server)",
    llmOptOllama: "Ollama on your own server",
    llmOptOpenai: "OpenAI-compatible service (texts are sent there)",
    llmUrl: "Server address",
    llmModel: "Model",
    llmKey: "API key",
    btnTestLlm: "Test connection",
    btnSave: "Save",

    // Version
    updateTitle: "Version and updates",
    updRepo: "GitHub repository",
    updChannel: "Channel",
    updStable: "Stable (recommended)",
    updBeta: "Beta",
    updAuto: "Check for updates at start",
    updLinks: "Help and downloads",
    updHistory: "What changed",
    btnCheckNow: "Check now",
    btnViewUpdate: "View",

    // Account
    authTitle: "Account and users",
    authTry: "Sign in with an account to try the roles",
    authDemo: "Sample accounts:",
    btnRegister: "Create account",
    btnHaveAccount: "I have an account",
    btnSignIn: "Sign in",
    btnSignOut: "Sign out",
    btnChangePassword: "Change password",
    lblServer: "Server address",
    lblEmail: "Email",
    lblPassword: "Password",
    lblFullName: "Name",
    lblRole: "Role",
    roleAdmin: "Administrator",
    roleReviewer: "Reviewer",
    roleDesigner: "Designer",
    roleViewer: "Viewer",

    mcpTitle: "Connect other AI tools (MCP)",
    mcpSub: "Copy this setting into Claude Desktop, Cursor, VS Code and similar tools.",
    mcpTry: "Try a tool (for developers)",

    btnDelete: "Delete",
  },

  ko: {
    pageTitle: "PanelCraft AI — 제어반 설계",

    btnNew: "새로 만들기 ▾",
    btnOpen: "불러오기",
    saveAs: "다른 이름으로 저장",
    saveAsSub: "새 번호로 복사합니다. 지금 것은 그대로 남습니다",
    saveFile: "파일로 저장",
    saveFileSub: "보관하거나 다른 컴퓨터에서 열 때 (.json)",
    openFile: "파일에서 열기",
    openFileSub: "파일로 저장해 둔 프로젝트 (.panelcraft.json)",
    newFromSpec: "사양서로 만들기",
    newFromSpecSub: "PDF나 글에서 부하를 읽어 초안을 만듭니다",
    newEmpty: "빈 프로젝트",
    newEmptySub: "부하를 직접 입력하거나 엑셀로 가져옵니다",
    project: "프로젝트",
    saved: "모두 저장됨",
    unsaved: "저장 안 됨",
    saving: "저장 중…",
    exportBtn: "내려받기 ▾",
    expAll: "전체 묶음 (.zip)",
    expReport: "인쇄용 계산서 (.html)",
    expBom: "부품표 (.csv)",
    expDxf: "회로도 (.dxf)",
    expLayoutDxf: "배치도 1:1 (.dxf)",
    expPlcSt: "PLC 코드 (.st)",
    expMore: "다른 형식",
    expIo: "PLC 입출력 목록 (.csv)",
    expTerm: "단자대 · 배선 목록 (.csv)",
    expLabels: "전선 라벨 (.csv)",
    expFat: "시운전 점검표 FAT/SAT (.md)",
    expPlcopen: "PLCopen XML (.xml)",
    expAml: "EPLAN AML (.aml)",
    expEma: "EPLAN 매크로 (.ema)",
    expEplanParts: "EPLAN 부품 목록 (.csv)",
    menu: "메뉴",
    mnAccount: "계정 · 사용자",
    org: "조직",
    mnNewOrg: "+ 조직 추가",
    language: "언어",
    mnLlm: "AI 엔진",
    mnMcp: "다른 AI 도구 연결 (MCP)",
    mnUpdate: "버전 · 업데이트",
    mnHelp: "문제 알리기",
    mnDelete: "이 프로젝트 삭제",

    navLoads: "부하 입력",
    navBom: "용량 · 부품표",
    navIo: "PLC",
    navSchematic: "회로도",
    navLayout: "배치도",
    navVerify: "검증",
    navRevisions: "발행",
    navLibrary: "사내 부품 DB",

    lt_motor_inv: "인버터 모터",
    lt_motor_dol: "직입 모터",
    lt_servo: "서보",
    lt_heater: "히터",
    lt_solenoid_group: "솔레노이드 (24V)",
    lt_sensor_group: "센서 (24V)",
    lt_safety_circuit: "비상정지 · 안전",

    specTitle: "사양서로 초안 만들기",
    specFile: "사양서 파일 (PDF, TXT, MD)",
    specText: "또는 내용 붙여넣기",
    specTextPh: "예: 3상 380V, 컨베이어 인버터 1.5kW 4대, 서보 750W 2축, 솔레노이드 12개, 센서 16개, 비상정지 2개소 PLd",
    specExamples: "예시:",
    specEx1: "컨베이어 라인",
    specEx2: "화학 공정",
    specEx3: "갠트리 설비",
    specName: "프로젝트 이름 (선택)",
    btnMakeDraft: "초안 만들기",
    btnCancel: "취소",

    llmTitle: "AI 엔진",
    llmSub: "사양서를 읽고 인터록 코드를 쓸 때만 사용합니다. 전기 계산에는 AI를 쓰지 않습니다.",
    llmProvider: "엔진",
    llmOptBuiltin: "내장 (서버 밖으로 보내지 않음)",
    llmOptOllama: "사내 서버의 Ollama",
    llmOptOpenai: "OpenAI 호환 서비스 (사양서 내용을 전송)",
    llmUrl: "서버 주소",
    llmModel: "모델",
    llmKey: "API 키",
    btnTestLlm: "연결 시험",
    btnSave: "저장",

    updateTitle: "버전 · 업데이트",
    updRepo: "GitHub 저장소",
    updChannel: "배포 채널",
    updStable: "안정 버전 (권장)",
    updBeta: "베타",
    updAuto: "시작할 때 업데이트 확인",
    updLinks: "도움말 · 내려받기",
    updHistory: "변경 내용",
    btnCheckNow: "지금 확인",
    btnViewUpdate: "보기",

    authTitle: "계정 · 사용자",
    authTry: "계정으로 로그인해 권한별 화면 보기",
    authDemo: "예제 계정:",
    btnRegister: "계정 만들기",
    btnHaveAccount: "계정이 있습니다",
    btnSignIn: "로그인",
    btnSignOut: "로그아웃",
    btnChangePassword: "비밀번호 변경",
    lblServer: "서버 주소",
    lblEmail: "이메일",
    lblPassword: "비밀번호",
    lblFullName: "이름",
    lblRole: "권한",
    roleAdmin: "관리자",
    roleReviewer: "검토자",
    roleDesigner: "설계자",
    roleViewer: "열람자",

    mcpTitle: "다른 AI 도구 연결 (MCP)",
    mcpSub: "아래 설정을 Claude Desktop, Cursor, VS Code 등에 붙여넣으세요.",
    mcpTry: "도구 시험 (개발자용)",

    btnDelete: "삭제",
  },
};

let currentLang = (() => {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "ko" || saved === "en") return saved;
  } catch {
    // ignore storage errors
  }
  return navigator.language?.toLowerCase().startsWith("ko") ? "ko" : "en";
})();

export function getLang() {
  return currentLang;
}

export function setLang(lang) {
  currentLang = lang === "ko" ? "ko" : "en";
  try {
    localStorage.setItem(STORAGE_KEY, currentLang);
  } catch {
    // ignore
  }
}

export function t(key) {
  return DICT[currentLang]?.[key] ?? DICT.en[key] ?? key;
}

/** One-off text next to where it is used. */
export const tr = (en, ko) => (currentLang === "ko" ? ko : en);

export function applyStaticTranslations() {
  document.documentElement.lang = currentLang;
  document.title = t("pageTitle");
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-ph]").forEach((el) => {
    el.placeholder = t(el.dataset.i18nPh);
  });
}
