/** Interface language: the last choice, else the language of the browser. Documents follow the project setting instead. */

const STORAGE_KEY = "panelcraft_lang";

function stored() {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null; // storage can be blocked by the browser
  }
}

let current = (stored() || navigator.language || "en").startsWith("ko") ? "ko" : "en";
document.documentElement.lang = current;

export const getLang = () => current;

/** The text in the interface language. */
export const tr = (en, ko) => (current === "ko" ? ko : en);

export function setLang(lang) {
  current = lang === "ko" ? "ko" : "en";
  document.documentElement.lang = current;
  try {
    localStorage.setItem(STORAGE_KEY, current);
  } catch {
    // The choice then only lasts until the page is closed.
  }
}

export const loadTypeName = (type) =>
  ({
    motor_inv: tr("VFD motor", "인버터 모터"),
    motor_dol: tr("DOL motor", "직입 모터"),
    servo: tr("Servo axis", "서보 축"),
    heater: tr("Heater", "히터"),
    solenoid_group: tr("Solenoid group", "솔레노이드 그룹"),
    sensor_group: tr("Sensor group", "센서 그룹"),
    safety_circuit: tr("Safety circuit", "안전 회로"),
  })[type] || type;

export const roleName = (role) =>
  ({
    admin: tr("Administrator", "관리자"),
    reviewer: tr("Reviewer", "검토자"),
    designer: tr("Designer", "설계자"),
    viewer: tr("Viewer", "열람자"),
  })[role] || role;

export const won = (amount) => `₩${Number(amount || 0).toLocaleString("en-US")}`;

export function dateTime(iso) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(tr("en-GB", "ko-KR"), { dateStyle: "medium", timeStyle: "short" });
}

/** For example "2.5 SQ", or "2×95 SQ" for two conductors in parallel. */
export const wireSize = (sq, parallel = 1) => `${parallel > 1 ? `${parallel}×` : ""}${sq} SQ`;
