# 암훼리카노 비서실

승우 님의 하루를 한 장에 모은 개인 대시보드입니다. GitHub Pages에서 바로 열 수 있는 정적 웹앱이에요.

- 주소: https://bswjys.github.io/pickle-office/
- 아이폰 사파리에서 열고 **공유 → 홈 화면에 추가** 하면 앱처럼 쓸 수 있어요.

## 현황은 `data.json` 하나만 고치면 됩니다 (로컬에서만)

`index.html`은 화면이 그리는 방식만 담고 있고, 내용은 전부 `data.json`에서 옵니다.
아침·오전·오후·밤 점검 때 **로컬의 `data.json`을 고친 뒤 `encrypt_data.py`로 암호화**하고, `data.enc.json`만 커밋·푸시하면 화면을 새로 열 때 자동으로 최신 내용이 보여요.

```bash
# 1) 평문 data.json 수정 (로컬에만 있음, git 추적 제외)
# 2) 암호화 → data.enc.json (이 파일만 배포)
python3 encrypt_data.py            # .vault_key 의 비밀번호 사용 (.gitignore 등록됨)
# 3) 검증(선택)과 배포
git add data.enc.json && git commit -m "비서실: 12/1 점검 반영" && git push origin main
```

- 서버(GitHub)에는 **암호문 `data.enc.json`만** 올라갑니다. 평문 `data.json`·비밀번호 `.vault_key`·점검 리포트는 `.gitignore`로 막혀 있고, 저장소 이력에도 남기지 않았어요.
- 암호화 사양: PKDF2-HMAC-SHA256 300,000회(16바이트 salt) → AES-256-GCM(12바이트 iv). 브라우저 WebCrypto와 같은 사양이라 `app.js`가 그 자리에서 풉니다.
- 비밀번호는 `--password` 인자, `PICKLE_OFFICE_PASS` 환경변수, 또는 `.vault_key` 파일에서 읽습니다.
- 앱을 열면 잠금 화면이 뜨고, 비밀번호를 넣으면 `이 기기에 기억하기`(기본 체크)에 따라 `localStorage`(`pickle_office_pass_v1`)에 보관됩니다. 상단 `🔒 잠금`을 누르면 저장된 비밀번호를 지우고 바로 잠깁니다.
- 화면은 `fetch('./data.enc.json?t=' + Date.now())`로 받아 브라우저·서비스워커 캐시에 걸리지 않습니다.

```jsonc
{
  "meta": {
    "updatedAt": "2026-11-30 16:40",          // 화면에 "마지막 업데이트"로 표시
    "greeting": "승우 님, 오늘도 제가 챙겨둘게요",
    "summary": "일정·시험 5건, ... 한 장에 모았어요."
  },
  "quickChips": [                              // 히어로 아래 바로가기 칩
    { "emoji": "🚌", "label": "내일 14:00 버스 필기시험", "itemId": "bus-exam", "sortAt": "2026-12-01T14:00" }
  ],
  "sections": [
    {
      "id": "schedules",                       // 탭 필터 키
      "tab": "일정·시험",                       // 탭에 보이는 이름
      "emoji": "🗓️",
      "title": "일정 · 시험",
      "subtitle": "다가오는 시험과 가족 일정",
      "layout": "list",                        // "list" | "tiles"
      "items": [
        {
          "id": "bus-exam",                    // quickChips.itemId가 가리키는 값
          "emoji": "🚌",
          "title": "버스운전자격 필기시험",
          "sortAt": "2026-12-01T14:00",        // 시간순 정렬 기준 (ISO 시각)
          "meta": "내일(12/1) 14:00 · 성산자동차검사소",
          "badge": "D-1",
          "chipLabel": "D-1 버스 필기시험",   // 자동으로 만드는 칩 문구 (없으면 badge + title)
          "tone": "tomorrow",                  // today | tomorrow | warn | wait | done | info
          "checkable": true,                   // 왼쪽 동그라미 체크 버튼
          "detail": "카드를 펼치면 보이는 설명",
          "bullets": ["한 줄 요약 1", "한 줄 요약 2"],
          "links": [{ "label": "링크 이름", "url": "https://..." }]
        }
      ]
    }
  ]
}
```

`layout: "tiles"`는 `내 웹앱`처럼 앱 바로가기 카드 그리드로 그립니다. 이때 각 항목은 `url`을 씁니다.

### `sortAt` — 시간순 자동 정렬

`quickChips`와 `layout: "list"` 섹션의 항목은 `sortAt`에 적은 시각이 **이른 순서**로 화면에 나옵니다.
`data.json`에 어느 순서로 적어 두든 상관없이 정렬되니, 새 일정은 그냥 아래에 덧붙이면 됩니다.

- 값은 `"YYYY-MM-DDTHH:MM"` 형식(예: `"2026-12-01T08:00"`). 날짜만 적어도(`"2027-01-01"`) 됩니다.
- `sortAt`이 없는 항목은 같은 묶음 안에서 맨 뒤로 갑니다.
- 같은 시각이면 `data.json`에 적힌 순서를 그대로 지킵니다.
- `layout: "tiles"`(내 웹앱)는 정렬하지 않고 적힌 순서를 그대로 씁니다.

### 빠른 칩 — 끝난 일은 사라지고 다음 일정이 이어 붙는다

히어로 아래 칩 줄은 **지금 챙길 것**만 보여 줍니다.

- 칩이 가리키는 항목이 끝났으면(`tone: "done"` 또는 승우 님이 체크) 칩이 애니메이션과 함께 사라집니다. 체크를 풀면 제자리로 돌아와요.
- 후보 = `quickChips`에 적어 둔 칩 + `layout: "list"` 섹션에서 `sortAt`이 있는 미완료 항목(중복 `itemId`는 한 번만).
- 후보를 `sortAt` 이른 순서로 세워 **앞에서부터 최대 4개**만 보여 줍니다. 그래서 하나를 완료하면 다음 일정·배송이 뒤에서 이어 나옵니다. (예: `오늘 쿠팡` 완료 → `내일 08:00 엄마 동행` → `내일 14:00 버스 필기시험` → `내일 도착 · 우유·나시`)
- 칩 문구는 `quickChips.label`을 먼저 쓰고, 섹션 항목에서 자동으로 만든 칩은 `chipLabel` → `badge + ' ' + title` 순서로 짧게 잡습니다.
- `sortAt`이 없는 칩은 시각이 있는 칩 뒤로 갑니다.

### 끝난 일·지난 일은 접어 둔다 (`지난 일정` / `지난·완료 내역`)

`layout: "list"` 섹션은 아래 둘 중 하나에 걸린 항목을 기본 목록에서 빼서, 그 섹션 **맨 아래 접이식 영역**에 모아 둡니다(기본은 접힘).

1. **날짜가 지난 항목** — `sortAt`의 날짜가 오늘(한국 시간 `YYYY-MM-DD`)보다 이전이면 지난 일. 날짜만 보고 판단하므로 오늘 08:00 일정은 오늘 하루는 그대로 남고, 내일이 되면 자동으로 접힙니다. 브라우저가 매번 오늘 날짜를 다시 계산하고, 화면을 켜 둔 채 자정이 지나도 1분마다 확인해 다시 그립니다 — `data.json`을 매일 고쳐 주지 않아도 됩니다.
2. **끝난 항목** — `tone: "done"`이거나 승우 님이 동그라미를 눌러 체크한 항목.

- 접힌 영역 이름은 `schedules`면 `🕒 지난 일정`, 그 밖은 `🗂️ 지난·완료 내역`이고, `section.archiveLabel`·`section.archiveEmoji`로 바꿀 수 있습니다.
- 정렬은 **최신이 위, 과거가 밑으로**(`sortAt` 내림차순). `sortAt`이 없으면 체크한 시각(`pickle-office.doneat.v1`) 순서를 씁니다.
- `sortAt`이 없는 상시 항목(공고 대기·감시·진행 중)은 미완료면 계속 기본 목록에 남습니다.
- 기본 목록에서 체크하면 카드가 접히며 `지난·완료`로 들어가고, 그 안에서 체크를 풀면(지난 날짜가 아닐 때) 원래 자리로 돌아옵니다. 지난 날짜 항목은 체크를 풀어도 `지난 일정`에 남습니다.
- 검색은 접힌 영역까지 찾고, 맞는 항목이 있으면 그 영역을 잠시 펼쳐 보여 줍니다(안내에 `지난·완료 N건 포함`).
- 섹션 제목·탭의 숫자는 **기본 목록 개수**입니다.

> **아침·밤 자동 최신화 때**: 지난 일정·끝난 일을 `data.json`에서 지우지 말고 `sortAt`과 함께 그대로 남겨 주세요. 화면이 알아서 접어 두고, 쌓인 기록은 `지난 일정`에서 언제든 볼 수 있습니다.

### 새로고침

히어로의 `마지막 업데이트 …` 배지와 오른쪽 위 `↻` 버튼은 같은 일을 합니다.
`data.enc.json`을 캐시 없이 다시 받아 지금 비밀번호로 다시 풀고, 서비스워커 새 판도 확인해요.

## 파일

| 파일 | 역할 |
| --- | --- |
| `index.html` | 화면 뼈대 + 잠금 화면 |
| `styles.css` | 토스 스타일 카드 UI, 아이폰 화면 고정, 잠금 화면 |
| `app.js` | 복호화(AES-256-GCM)·잠금·검색·탭 필터·아코디언·완료 체크 |
| `data.json` | 모든 현황 데이터 (**로컬 전용**, git 추적 제외) |
| `data.enc.json` | 위 파일의 암호문 (**배포되는 유일한 데이터**) |
| `encrypt_data.py` | `data.json` → `data.enc.json` (PBKDF2 300,000회 · AES-256-GCM) |
| `.vault_key` | 비밀번호 한 줄 (로컬 전용, git 추적 제외) |
| `manifest.json` · `sw.js` | PWA 설치·오프라인 캐시 (`pickle-office-v6`, 설치 즉시 `skipWaiting` + `clients.claim`) |
| `assets/` | 히어로 일러스트(`hero.png`)와 앱 아이콘 |
| `test_office.py` | Playwright 점검 (모바일 390×844 · 데스크톱) |
| `test_live.py` | 배포된 GitHub Pages 점검 |

## 점검

```bash
# 평문 data.json 은 배포본에 없으므로, 로컬 점검 서버가 404로 막아 준다
python3 /workspace/work/_pickle_office_private/serve_test.py 8899 &
python3 test_office.py
python3 test_live.py
```

점검 스크립트는 비밀번호를 파일 안에 적지 않습니다. `PICKLE_OFFICE_PASS` 환경변수 → 같은 폴더의 `.vault_key` 순서로 읽으니까, 저장소에는 비밀번호가 올라가지 않아요. 옛 비밀번호를 막았는지까지 보려면 `PICKLE_OFFICE_OLD_PASS='옛비밀번호'`를 함께 넣어 실행하면 됩니다.

완료 체크는 브라우저 `localStorage`(`pickle-office.done.v1`)에 기기별로 저장됩니다. 기기끼리 동기화하지 않아요.
CSS·JS를 고칠 때는 `index.html`의 `?v=`와 `sw.js`의 `VERSION`·`CACHE`를 함께 올려 주세요(지금은 6).
