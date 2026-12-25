/** Korean wording of the messages that the server writes in English. tests/test_frontend.py checks that none is missing. */

import { getLang } from "./i18n.js";

const KOREAN = [
  // Sign-in and access
  [/^Invalid email or password\.$/, "이메일 또는 비밀번호가 올바르지 않습니다."],
  [/^Please sign in to continue\.$/, "로그인이 필요합니다."],
  [/^Please sign in again: .*$/, "세션이 유효하지 않습니다. 다시 로그인하세요."],
  [/^Too many failed attempts\. Try again in (\S+) minutes\.$/, "로그인 실패가 너무 많습니다. $1분 후 다시 시도하세요."],
  [/^Demo accounts have public passwords.*$/, "데모 계정은 비밀번호가 공개되어 있어 로컬 PC에서만 사용할 수 있습니다."],
  [/^Sign-up is disabled on this server\..*$/, "이 서버에서는 회원가입을 사용할 수 없습니다. 관리자에게 계정을 요청하세요."],
  [/^Sign in with an account first\.$/, "먼저 계정으로 로그인하세요."],
  [/^The current password is not correct\.$/, "현재 비밀번호가 올바르지 않습니다."],
  [/^Permission denied: .*$/, "이 작업을 할 권한이 없습니다."],
  [/^Only a platform administrator can change this\.$/, "플랫폼 관리자만 변경할 수 있습니다."],
  [/^You do not have access to this organization\.$/, "이 조직에 접근할 권한이 없습니다."],
  [/^This email address is already registered\.$/, "이미 등록된 이메일입니다."],
  [/^An organization needs at least one active administrator\.$/, "조직에는 활성 관리자가 한 명 이상 있어야 합니다."],
  [/^Member not found\.$/, "구성원을 찾을 수 없습니다."],
  // Projects
  [/^Organization not found\.$/, "조직을 찾을 수 없습니다."],
  [/^Project not found\.$/, "프로젝트를 찾을 수 없습니다."],
  [/^Revision not found\.$/, "리비전을 찾을 수 없습니다."],
  [/^Macro not found\.$|^Custom EPLAN macro not found\.$/, "매크로를 찾을 수 없습니다."],
  [/^Catalog item not found\.$/, "부품을 찾을 수 없습니다."],
  [/^Photo not found\.$/, "사진을 찾을 수 없습니다."],
  [/^Only JPG, PNG and WebP photos can be used\.$/, "JPG, PNG, WebP 사진만 사용할 수 있습니다."],
  [/^Unknown template\.$/, "알 수 없는 양식입니다."],
  [/^Project id '(.*)' is already in use\.$/, "프로젝트 ID '$1'은(는) 이미 사용 중입니다."],
  [/^Macro id '(.*)' is already in use\.$/, "매크로 ID '$1'은(는) 이미 사용 중입니다."],
  [/^Catalog item id '(.*)' is already in use\.$/, "부품 ID '$1'은(는) 이미 사용 중입니다."],
  [/^Revision '(.*)' already exists for this project\.$/, "리비전 '$1'이(가) 이미 있습니다."],
  [/^This revision has (\S+) verification errors\. Enter a reason of at least (\S+) characters.*$/, "검증 오류가 $1건 있습니다. 그대로 승인하려면 사유를 $2자 이상 입력하세요."],
  [/^The documents of this revision were not stored\..*$/, "이 리비전에는 보관된 산출물이 없습니다. 복원한 뒤 새 리비전을 만드세요."],
  [/^Not on the mounting plate: (.*)$/, "중판에 없는 부품입니다: $1"],
  [/^No circuit of this project uses the macro file '(.*)'\.$/, "이 프로젝트에는 매크로 파일 '$1'을(를) 사용하는 회로가 없습니다."],
  [/^Sheet (\S+) does not exist\..*$/, "시트 $1이(가) 없습니다."],
  [/^Unknown export format '(.*)'\..*$/, "지원하지 않는 내보내기 형식입니다: $1"],
  // Files
  [/^The file is empty\.$/, "빈 파일입니다."],
  [/^The file is larger than (.*)\.$/, "파일이 $1보다 큽니다."],
  [/^The workbook is too large when unpacked\.$/, "엑셀 파일의 압축을 푼 크기가 너무 큽니다."],
  [/^This is not a readable Excel workbook \(\.xlsx\)\.$/, "읽을 수 있는 엑셀 파일(.xlsx)이 아닙니다."],
  [/^This is not a readable CSV file\.$/, "읽을 수 있는 CSV 파일이 아닙니다."],
  [/^The text encoding is not supported\..*$/, "지원하지 않는 문자 인코딩입니다. UTF-8로 저장한 후 다시 시도하세요."],
  [/^The old \.xls format is not supported\..*$/, "구형 .xls 형식은 지원하지 않습니다. .xlsx 또는 .csv로 저장하세요."],
  [/^The table has more than (\S+) rows\.$/, "표가 $1행을 넘습니다."],
  [/^The table needs a header row and at least one data row\.$/, "표에는 제목 행과 데이터 행이 하나 이상 있어야 합니다."],
  [/^No column for the load type or name was found\..*$/, "부하 유형 또는 이름 열이 없습니다. 양식 파일을 참고하세요."],
  [/^Missing columns: (.*)\. Use the template.*$/, "필수 열이 없습니다: $1. 양식 파일을 참고하세요."],
  [/^No valid load rows found\. ?/, "가져올 수 있는 부하가 없습니다. "],
  [/^No valid catalog rows found\. ?/, "가져올 수 있는 부품이 없습니다. "],
  [/^No text found in this document\..*$/, "문서에서 텍스트를 찾지 못했습니다. 스캔한 PDF는 먼저 OCR로 변환하세요."],
  [/^This is not a PDF or text file\.$/, "PDF 또는 텍스트 파일이 아닙니다."],
  [/^The PDF is protected with a password\.$/, "암호로 보호된 PDF입니다."],
  [/^The PDF is damaged or uses an unsupported feature\.$/, "PDF가 손상되었거나 지원하지 않는 기능을 사용합니다."],
  [/^No loads were found.*$/, "사양서에서 부하를 찾지 못했습니다. 모터 용량과 수량을 적어 주세요. 예: 1.5kW 인버터 컨베이어 4대"],
  // Remarks of an import
  [/Row (\d+) skipped: unknown load type '(.*?)'/g, "$1행 건너뜀: 인식할 수 없는 부하 유형 '$2'"],
  [/Row (\d+): no power given, 1\.5 kW assumed\. Please check it\./g, "$1행: 용량이 없어 1.5 kW로 가정했습니다. 확인이 필요합니다."],
  [/Row (\d+) skipped: category \((.*?)\) or part number \((.*?)\) is missing/g, "$1행 건너뜀: 분류($2) 또는 파트넘버($3) 누락"],
  [/Row (\d+) skipped: no rated value \(A or kW\) above 0 \((.*?)\)/g, "$1행 건너뜀: 정격값(A 또는 kW)이 없거나 0 이하입니다 ($2)"],
  [/Row (\d+): the part appears twice, the last row is used \((.*?)\)/g, "$1행: 같은 부품이 두 번 있어 마지막 값을 사용합니다 ($2)"],
  [/Row (\d+): no price given, 0 is used \((.*?)\)/g, "$1행: 단가가 없어 0원으로 등록했습니다 ($2)"],
  [/Row (\d+) skipped: /g, "$1행 건너뜀: "],
  // AI engine
  [/^The server address must start with http:\/\/ or https:\/\/\.$/, "서버 주소는 http:// 또는 https://로 시작해야 합니다."],
  [/^Link-local addresses are not allowed\.$/, "링크 로컬 주소는 사용할 수 없습니다."],
  [/^This server does not allow private network addresses\..*$/, "이 서버에서는 사설 네트워크 주소를 사용할 수 없습니다. 운영자가 PANELCRAFT_LLM_ALLOW_PRIVATE_HOSTS=true로 허용할 수 있습니다."],
  [/^The host name '(.*)' could not be resolved\.$/, "호스트 이름 '$1'을(를) 찾을 수 없습니다."],
  [/^The server address changed\. Enter the API key again\.$/, "서버 주소가 바뀌었습니다. API 키를 다시 입력하세요."],
  [/^The shared key of this server cannot be reused\..*$/, "이 서버의 공용 키는 다시 사용할 수 없습니다. 자체 API 키를 입력하세요."],
  [/^The server answered with HTTP (\S+)\.$/, "서버가 HTTP $1 오류로 응답했습니다."],
  [/^No usable answer from the server \((.*)\)\.$/, "서버에서 사용할 수 있는 응답을 받지 못했습니다 ($1)."],
  [/^The response was too large\.$/, "응답이 너무 큽니다."],
  [/^The answer did not have the expected format\.$|^The model did not return a JSON object\.$/, "응답 형식이 올바르지 않습니다."],
  // Connection
  [/^The server cannot be reached\..*$/, "서버에 연결할 수 없습니다. 연결 상태를 확인하고 다시 시도하세요."],
  [/^Request failed \((.*)\)\.$/, "요청이 실패했습니다 ($1)."],
  // Invalid fields (pydantic)
  [/Input should be greater than or equal to (\S+)/g, "$1 이상이어야 합니다"],
  [/Input should be less than or equal to (\S+)/g, "$1 이하여야 합니다"],
  [/Input should be greater than (\S+)/g, "$1보다 커야 합니다"],
  [/Input should be less than (\S+)/g, "$1보다 작아야 합니다"],
  [/Input should be a valid (?:number|integer|decimal).*/g, "올바른 숫자가 아닙니다"],
  [/Input should be ('.*)/g, "다음 중 하나여야 합니다: $1"],
  [/String should have at least (\d+) characters?/g, "$1자 이상이어야 합니다"],
  [/String should have at most (\d+) characters?/g, "$1자 이하여야 합니다"],
  [/String should match pattern .*/g, "형식이 올바르지 않습니다"],
  [/List should have at most (\d+) items.*/g, "$1개 이하여야 합니다"],
  [/Field required/g, "필수 항목입니다"],
];

/** A server message in the interface language. */
export function serverMessage(text) {
  if (getLang() !== "ko") return text;
  return KOREAN.reduce((message, [pattern, korean]) => message.replace(pattern, korean), text);
}
