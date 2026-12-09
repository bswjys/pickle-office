"""암훼리카노 비서실 자체 점검 (Playwright, 모바일 390x844)

- 잠금 화면: 평문 미노출 · 오답 안내 · 정답 복호화 · 기기에 기억하기 · 🔒 잠금
- 열린 뒤 대시보드: 탭·검색·아코디언·체크·빠른 칩·정렬·오프라인
"""
import asyncio, base64, json, os, pathlib, re, sys
from datetime import datetime, timedelta, timezone

BASE = "http://127.0.0.1:8899/"
ROOT = pathlib.Path(__file__).parent
SHOTS = pathlib.Path("/workspace/downloads/pickle_office")
SHOTS.mkdir(parents=True, exist_ok=True)

def _password():
    """비밀번호는 저장소에 적지 않는다. 환경변수 → 로컬 .vault_key 순서로 읽는다."""
    if os.environ.get("PICKLE_OFFICE_PASS"):
        return os.environ["PICKLE_OFFICE_PASS"]
    key = ROOT / ".vault_key"
    if key.exists():
        value = key.read_text(encoding="utf-8").strip()
        if value:
            return value
    return ""

PASSWORD = _password()
WRONG = "wrong-password-1234"

if not PASSWORD:
    sys.exit("비밀번호가 없어요: .vault_key(로컬 전용) 또는 PICKLE_OFFICE_PASS 환경변수로 넣어 주세요.")

# ---------- data.json(로컬)에서 기대값 계산 ----------
DATA = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
TODAY_KST = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")

def item_day(item):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(item.get("sortAt") or ""))
    return m.group(0) if m else ""

def is_archived_item(item):
    day = item_day(item)
    return item.get("tone") == "done" or bool(day and day < TODAY_KST)

def sec_items(sid):
    for s in DATA["sections"]:
        if s["id"] == sid:
            return s.get("items") or []
    return []

def active_ids(sid):
    return [i["id"] for i in sec_items(sid) if not is_archived_item(i)]

def archived_ids(sid):
    return [i["id"] for i in sec_items(sid) if is_archived_item(i)]

def order_active(sid):
    def key(pair):
        idx, item = pair
        raw = item.get("sortAt")
        try:
            t = datetime.fromisoformat(raw).timestamp() if raw else float("inf")
        except Exception:
            t = float("inf")
        return (t, idx)
    picked = [(i, it) for i, it in enumerate(sec_items(sid)) if not is_archived_item(it)]
    return [it["id"] for _, it in sorted(picked, key=key)]

def expected_total():
    n = 0
    for s in DATA["sections"]:
        n += len(s.get("items") or []) if s.get("layout") == "tiles" else len(active_ids(s["id"]))
    return n

TOTAL_ACTIVE = expected_total()

def expected_chips(limit=4):
    """앱과 같은 규칙: quickChips 먼저, 이어서 sortAt 있는 항목, 시간순 상위 limit개."""
    by_id = {}
    for s in DATA["sections"]:
        for it in s.get("items") or []:
            by_id.setdefault(it["id"], it)
    out, seen = [], set()
    def push(item_id, sort_at=None):
        if not item_id or item_id in seen:
            return
        item = by_id.get(item_id)
        if item and is_archived_item(item):
            return
        seen.add(item_id)
        out.append((sort_at or (item or {}).get("sortAt") or "", item_id))
    for chip in DATA.get("quickChips") or []:
        if chip and chip.get("itemId"):
            push(chip["itemId"], chip.get("sortAt"))
    for s in DATA["sections"]:
        if s.get("layout") == "tiles":
            continue
        for it in s.get("items") or []:
            if it.get("sortAt"):
                push(it["id"])
    out.sort(key=lambda t: t[0])
    return [i for _, i in out[:limit]]

SCHED_FIRST = order_active("schedules")[0]

results = []
def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ((" — " + str(detail)) if detail else ""))

async def visible_items(page):
    """기본 목록에 보이는 항목 수 — 접힌 지난·완료는 세지 않는다."""
    return await page.evaluate("""() => Array.from(document.querySelectorAll('.section [data-item-id]'))
        .filter(n => !n.classList.contains('hidden') && !n.closest('.section.hidden')
                     && !n.closest('.archive-body')).length""")

async def list_ids(page, section):
    return await page.eval_on_selector_all(
        f'.section[data-section="{section}"] .list:not(.archive-list) [data-item-id]',
        "els => els.map(e => e.dataset.itemId)")

async def archive_ids(page, section):
    return await page.eval_on_selector_all(
        f'.section[data-section="{section}"] [data-archive] [data-item-id]',
        "els => els.map(e => e.dataset.itemId)")

async def chip_ids(page):
    return await page.eval_on_selector_all(
        "#chips .chip:not(.leaving)", "els => els.map(e => e.dataset.jump)")

async def locked(page):
    return await page.is_visible("#lockScreen")

async def unlock(page, password=PASSWORD, remember=True):
    if not await locked(page):
        return True
    if await page.is_checked("#lockRemember") != remember:
        await page.click("#lockRemember")
    await page.fill("#lockPass", password)
    await page.click("#lockSubmit")
    try:
        await page.wait_for_selector("#lockScreen", state="hidden", timeout=15000)
        return True
    except Exception:
        return False

async def main():
    from playwright.async_api import async_playwright
    errors, failed = [], []
    reqs = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                        is_mobile=True, has_touch=True,
                                        user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
        page = await ctx.new_page()
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("requestfailed", lambda r: failed.append(f"{r.url} :: {r.failure}"))
        page.on("request", lambda r: reqs.append(r.url))

        # ---------- 0) 암호문 파일 자체 ----------
        enc_raw = await (await ctx.request.get(BASE + "data.enc.json")).text()
        enc = json.loads(enc_raw)
        check("data.enc.json 형식 (v/alg/kdf/iter)",
              enc.get("v") == 1 and enc.get("alg") == "AES-256-GCM"
              and enc.get("kdf") == "PBKDF2-SHA256" and enc.get("iter") == 300000, list(enc))
        check("salt 16바이트 · iv 12바이트",
              len(base64.b64decode(enc["salt"])) == 16 and len(base64.b64decode(enc["iv"])) == 12,
              f"{len(base64.b64decode(enc['salt']))}/{len(base64.b64decode(enc['iv']))}")
        plain_local = (ROOT / "data.json").read_text(encoding="utf-8").strip()
        check("암호문에 평문 조각이 없음",
              "버스" not in enc_raw and "쿠팡" not in enc_raw and enc["ct"] not in plain_local, enc_raw[:40])
        r = await ctx.request.get(BASE + "data.json")
        check("로컬 서버에도 data.json 은 없다 (404)", r.status == 404, r.status)

        # ---------- 1) 잠금 화면 ----------
        resp = await page.goto(BASE + "index.html", wait_until="networkidle")
        check("index.html 200", resp.status == 200, resp.status)
        await page.wait_for_selector("#lockScreen", state="visible", timeout=8000)
        check("처음 열면 잠금 화면", await locked(page))
        check("앱 본문은 숨김", await page.is_hidden("#appRoot"))
        check("제목 '암훼리카노 비서실'", (await page.inner_text(".lock-title")).strip() == "암훼리카노 비서실")
        check("안내 문구", "비밀번호를 입력하면 오늘 일정과 할 일을 열어요" in await page.inner_text(".lock-sub"))
        art = await page.evaluate("""() => { const i = document.querySelector('.lock-art img');
            return i ? [i.naturalWidth, i.complete] : null }""")
        check("연보라 캐릭터 이미지 표시", bool(art) and art[0] > 100 and art[1], art)
        check("이 기기에 기억하기 기본 체크", await page.is_checked("#lockRemember"))
        fs = await page.eval_on_selector("#lockPass", "e => getComputedStyle(e).fontSize")
        check("비밀번호 입력 16px (아이폰 확대 방지)", fs == "16px", fs)
        ptype = await page.eval_on_selector("#lockPass", "e => e.type")
        check("입력은 password 타입", ptype == "password", ptype)

        # 평문 미노출
        items_dom = await page.evaluate("() => document.querySelectorAll('[data-item-id]').length")
        check("잠금 상태에 일정 카드 0개", items_dom == 0, items_dom)
        body_text = await page.inner_text("body")
        html = await page.content()
        leaks = [w for w in ["버스운전", "왁싱", "쿠팡", "엄마 동행", "bus-exam", "bukit"] if w in body_text]
        leaks_html = [w for w in ["bus-exam", "mom", "coupang-pickup", "보드라움슈가링왁싱"] if w in html]
        check("화면 글자에 평문 일정 없음", leaks == [], leaks)
        check("HTML에 평문 데이터 없음", leaks_html == [], leaks_html)
        check("localStorage에 평문 캐시 없음",
              await page.evaluate("() => localStorage.getItem('pickle-office.data.v1')") is None)
        check("처음에는 비밀번호도 저장 안 됨",
              await page.evaluate("() => localStorage.getItem('pickle_office_pass_v1')") is None)
        enc_reqs = [u for u in reqs if "data.enc.json" in u]
        plain_reqs = [u for u in reqs if "/data.json" in u]
        check("data.enc.json 을 받아 옴", len(enc_reqs) >= 1, enc_reqs[-1:])
        check("data.json 은 요청하지 않음", plain_reqs == [], plain_reqs)

        await page.evaluate("window.scrollTo(0,0)")
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(SHOTS / "locked_390.png"))

        # ---------- 2) 틀린 비밀번호 ----------
        await page.fill("#lockPass", WRONG)
        await page.click("#lockSubmit")
        await page.wait_for_selector("#lockError", state="visible", timeout=15000)
        err_text = (await page.inner_text("#lockError")).strip()
        check("오답이면 안내 문구", err_text == "비밀번호가 맞지 않아요. 다시 확인해 주세요.", err_text)
        check("오답 뒤에도 잠금 유지", await locked(page) and await page.is_hidden("#appRoot"))
        check("오답 뒤에도 일정 카드 0개",
              (await page.evaluate("() => document.querySelectorAll('[data-item-id]').length")) == 0)
        check("오답 뒤에도 비밀번호 저장 안 됨",
              await page.evaluate("() => localStorage.getItem('pickle_office_pass_v1')") is None)
        check("오답이면 입력칸을 비움", (await page.input_value("#lockPass")) == "")
        await page.screenshot(path=str(SHOTS / "locked_error_390.png"))

        # ---------- 3) 정답 · 기억하기 체크 ----------
        ok = await unlock(page, PASSWORD, remember=True)
        check("정답이면 복호화·열림", ok)
        await page.wait_for_selector(".item", timeout=8000)
        check("앱 본문 표시", await page.is_visible("#appRoot") and await page.is_hidden("#lockScreen"))
        total = await visible_items(page)
        check("기본 목록 항목 수", total == TOTAL_ACTIVE, f"{total} != {TOTAL_ACTIVE}")
        tabs = await page.eval_on_selector_all(".tab", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
        check("탭 6개 (전체 " + str(TOTAL_ACTIVE) + ")", len(tabs) == 6 and str(TOTAL_ACTIVE) in tabs[0], tabs)
        chips = await page.eval_on_selector_all(
            "#chips .chip", "els => els.map(e => e.innerText.replace(/\\s+/g,' ').trim())")
        check("빠른 칩 시간순 · 지난 일 제외",
              (await chip_ids(page)) == expected_chips(), (await chip_ids(page), expected_chips()))
        greeting = await page.inner_text("#heroGreeting")
        check("인사말 복호화 반영", greeting.startswith("승우 님"), greeting)
        summary = await page.inner_text("#heroSummary")
        check("요약 문구 복호화 반영", summary.strip() == DATA["meta"]["summary"].strip(), summary)
        updated = await page.inner_text("#heroUpdated")
        check("마지막 업데이트 표시", "2026-" in updated, updated)
        stored = await page.evaluate("() => localStorage.getItem('pickle_office_pass_v1')")
        check("'이 기기에 기억하기' → 비밀번호 저장", stored == PASSWORD, stored)
        check("저장된 평문 데이터는 여전히 없음",
              await page.evaluate("() => localStorage.getItem('pickle-office.data.v1')") is None)
        await page.evaluate("window.scrollTo(0,0)")
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(SHOTS / "unlocked_390.png"))

        # ---------- 4) 새로고침 자동 잠금해제 ----------
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector(".item", timeout=10000)
        check("새로고침하면 입력 없이 자동 해제", await page.is_hidden("#lockScreen"))
        check("자동 해제 뒤 항목 수 유지", (await visible_items(page)) == TOTAL_ACTIVE)

        # ---------- 5) 🔒 잠금 버튼 ----------
        tag = await page.eval_on_selector("#lockBtnTop", "e => e.tagName")
        check("헤더에 🔒 잠금 버튼", tag == "BUTTON", tag)
        check("잠금 버튼 문구", "잠금" in (await page.inner_text("#lockBtnTop")))
        await page.click("#lockBtnTop")
        await page.wait_for_selector("#lockScreen", state="visible", timeout=8000)
        check("잠금 버튼 → 잠금 화면 복귀", await locked(page) and await page.is_hidden("#appRoot"))
        check("잠그면 저장된 비밀번호 삭제",
              await page.evaluate("() => localStorage.getItem('pickle_office_pass_v1')") is None)
        left = await page.evaluate("() => document.querySelectorAll('[data-item-id]').length")
        check("잠그면 DOM에서 일정 카드 제거", left == 0, left)
        body2 = await page.inner_text("body")
        check("잠근 뒤 화면 글자에 평문 없음",
              all(w not in body2 for w in ["버스운전", "왁싱", "쿠팡", "엄마 동행"]),
              [w for w in ["버스운전", "왁싱", "쿠팡", "엄마 동행"] if w in body2])
        check("잠근 뒤 칩·섹션 비어 있음",
              (await page.evaluate("() => document.querySelector('#sections').children.length")) == 0)
        await page.screenshot(path=str(SHOTS / "relocked_390.png"))

        # 새로고침하면 다시 물어본다
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector("#lockScreen", state="visible", timeout=8000)
        check("잠근 뒤 새로고침은 잠금 화면", await locked(page) and await page.is_hidden("#appRoot"))

        # ---------- 6) 기억하지 않기 ----------
        ok = await unlock(page, PASSWORD, remember=False)
        check("기억 해제로도 열림", ok)
        check("기억 해제면 저장 안 함",
              await page.evaluate("() => localStorage.getItem('pickle_office_pass_v1')") is None)
        before = len([u for u in reqs if "data.enc.json" in u])
        await page.click("#refreshBtn")          # 세션 안에서는 비밀번호를 들고 새로고침
        await page.wait_for_timeout(1500)
        after = len([u for u in reqs if "data.enc.json" in u])
        check("↻ 새로고침이 암호문을 다시 받음", after > before, f"{before}→{after}")
        check("↻ 뒤에도 화면 유지", (await visible_items(page)) == TOTAL_ACTIVE)
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector("#lockScreen", state="visible", timeout=8000)
        check("기억 안 했으면 새로고침 때 다시 잠금", await locked(page))

        # 이후 검사를 위해 다시 열기
        ok = await unlock(page, PASSWORD, remember=True)
        check("다시 열기", ok)
        await page.wait_for_selector(".item", timeout=8000)

        # ---------- 7) 대시보드 기능 ----------
        await page.click('.tab[data-tab="apps"]')
        await page.wait_for_timeout(350)
        apps = await visible_items(page)
        secs = await page.eval_on_selector_all(".section:not(.hidden)", "els => els.map(e => e.dataset.section)")
        check("내 웹앱 탭 필터", apps == len(sec_items("apps")) and secs == ["apps"], f"{apps} {secs}")
        await page.click('.tab[data-tab="schedules"]')
        await page.wait_for_timeout(350)
        check("일정·시험 탭 기본 목록", (await visible_items(page)) == len(active_ids("schedules")))
        await page.click('.tab[data-tab="all"]')
        await page.wait_for_timeout(350)

        item = page.locator(f'.section [data-item-id="{SCHED_FIRST}"]')
        toggle = item.locator(".head-toggle")
        await toggle.click()
        await page.wait_for_timeout(400)
        box = await item.locator(".item-body-pad").bounding_box()
        check("아코디언 열림", (await toggle.get_attribute("aria-expanded")) == "true" and box and box["height"] > 40)
        await toggle.click()
        await page.wait_for_timeout(350)
        check("아코디언 닫힘", (await toggle.get_attribute("aria-expanded")) == "false")

        sched = await list_ids(page, "schedules")
        check("일정 시간순 (지난·완료는 빠짐)", sched == order_active("schedules"), sched)
        def archived_desc(sid):
            picked = [it for it in sec_items(sid) if is_archived_item(it)]
            return [it["id"] for it in sorted(picked, key=lambda it: str(it.get("sortAt") or ""), reverse=True)]
        check("지난 일정 = 지난 항목만(최근 순)", (await archive_ids(page, "schedules")) == archived_desc("schedules"),
              await archive_ids(page, "schedules"))
        check("지난 일정 기본 접힘",
              await page.eval_on_selector('.section[data-section="schedules"] .archive-body', "e => e.hidden") is True)
        await page.click('.section[data-section="schedules"] .archive-toggle')
        await page.wait_for_timeout(350)
        check("토글하면 지난 일정 펼침",
              await page.eval_on_selector('.section[data-section="schedules"] .archive-body', "e => e.hidden") is False)
        check_item = SCHED_FIRST
        await page.locator(f'#sections [data-item-id="{check_item}"] .check').click()
        await page.wait_for_timeout(800)
        check("체크하면 기본 목록에서 빠짐", check_item not in await list_ids(page, "schedules"))
        check("체크하면 지난·완료로 들어감", check_item in await archive_ids(page, "schedules"))
        check("체크한 칩은 사라짐", check_item not in await chip_ids(page))
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector(".item", timeout=10000)
        check("새로고침해도 체크 유지 (자동 해제 포함)",
              "done" in (await page.locator(f'.section [data-item-id="{check_item}"]').get_attribute("class")))
        if await page.eval_on_selector('.section[data-section="schedules"] .archive-body', "e => e.hidden"):
            await page.click('.section[data-section="schedules"] .archive-toggle')
            await page.wait_for_timeout(400)
        await page.locator(f'#sections [data-item-id="{check_item}"] .check').click()
        await page.wait_for_timeout(800)
        check("체크 해제하면 기본 목록 복귀", check_item in await list_ids(page, "schedules"))
        await page.click("#clearDoneBtn")
        await page.wait_for_timeout(500)
        check("완료 표시 지우기 → 자리 복구",
              (await list_ids(page, "schedules")) == order_active("schedules"))

        await page.fill("#searchInput", "버스")
        await page.wait_for_timeout(300)
        found = await visible_items(page)
        note = await page.inner_text("#resultNote")
        check("검색 '버스'", found >= 1 and "찾았어요" in note, f"{found} / {note}")
        await page.fill("#searchInput", "존재하지않는검색어")
        await page.wait_for_timeout(300)
        check("결과 없음 안내", await page.is_visible("#empty"))
        await page.click("#resetFilterBtn")
        await page.wait_for_timeout(300)
        check("전체 보기 복귀", (await visible_items(page)) == TOTAL_ACTIVE)

        first_chip = (await chip_ids(page))[0]
        await page.click(f'.chip[data-jump="{first_chip}"]')
        await page.wait_for_timeout(600)
        check("빠른 칩이 카드를 펼침",
              "open" in (await page.locator(f'.section [data-item-id="{first_chip}"]').get_attribute("class")))

        foot = (await page.inner_text("#footLine")).strip()
        check("푸터 문구 유지", foot == "매일 밤 피클이 일정·할 일을 자동으로 최신화해 둬요.", foot)

        css_v = await page.eval_on_selector('link[rel="stylesheet"]', "e => e.getAttribute('href')")
        js_v = await page.evaluate("() => document.querySelector('script[src*=\"app.js\"]').getAttribute('src')")
        check("styles.css?v=6", css_v == "./styles.css?v=6", css_v)
        check("app.js?v=6", js_v == "./app.js?v=6", js_v)
        sw_txt = await (await ctx.request.get(BASE + "sw.js")).text()
        check("sw.js 캐시 v6", "pickle-office-v6" in sw_txt and "VERSION = '6'" in sw_txt)
        check("sw.js 는 암호문만 미리 캐시", "data.enc.json" in sw_txt and "'./data.json'" not in sw_txt)
        check("sw.js skipWaiting + clients.claim", "skipWaiting" in sw_txt and "clients.claim" in sw_txt)
        robots = await (await ctx.request.get(BASE + "robots.txt")).text()
        check("robots.txt Disallow: /", "Disallow: /" in robots, robots)
        meta_robots = await page.eval_on_selector('meta[name="robots"]', "e => e.content")
        check("meta robots noindex", "noindex" in meta_robots and "nofollow" in meta_robots, meta_robots)
        vp = await page.eval_on_selector('meta[name="viewport"]', "e => e.content")
        check("viewport 고정 유지", "maximum-scale=1.0" in vp and "user-scalable=no" in vp, vp)

        # 잠금 히어로가 화면을 넘치지 않는지
        overflow = await page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        check("가로 넘침 없음 (390)", overflow <= 0, overflow)

        # ---------- 8) 오프라인 (서비스워커 캐시 + 저장된 비밀번호) ----------
        try:
            await page.wait_for_function("() => navigator.serviceWorker.controller !== null", timeout=8000)
        except Exception:
            pass
        await ctx.set_offline(True)
        try:
            await page.reload(wait_until="domcontentloaded")
            await page.wait_for_selector(".item", timeout=10000)
            off = await visible_items(page)
            check("오프라인에서도 암호문 캐시로 열림", off == TOTAL_ACTIVE, off)
        except Exception as e:
            check("오프라인에서도 암호문 캐시로 열림", False, str(e)[:200])
        finally:
            await ctx.set_offline(False)

        # ---------- 9) 잠금 화면 모바일 화면 갈무리 (잠근 상태) ----------
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector(".item", timeout=10000)
        await page.click("#lockBtnTop")
        await page.wait_for_selector("#lockScreen", state="visible", timeout=8000)
        await page.fill("#lockPass", WRONG)
        await page.click("#lockSubmit")
        await page.wait_for_selector("#lockError", state="visible", timeout=15000)
        lf = await page.eval_on_selector("#lockPass", "e => getComputedStyle(e).fontSize")
        check("오답 화면에서도 입력 16px", lf == "16px", lf)
        ov_lock = await page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        check("잠금 화면 가로 넘침 없음", ov_lock <= 0, ov_lock)

        # 데스크톱
        await page.set_viewport_size({"width": 1280, "height": 900})
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(SHOTS / "locked_desktop.png"))
        await unlock(page, PASSWORD, remember=True)
        await page.wait_for_selector(".item", timeout=8000)
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(SHOTS / "desktop.png"))
        ov2 = await page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        check("데스크톱 가로 넘침 없음", ov2 <= 0, ov2)

        await browser.close()

    real_errors = [e for e in errors if "favicon" not in e.lower()]
    check("console errors 0", len(real_errors) == 0, real_errors)
    check("no failed requests", len(failed) == 0, failed)

    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} passed")
    (ROOT / "test_report.json").write_text(json.dumps(
        {"results": [{"name": n, "ok": o, "detail": str(d)} for n, o, d in results],
         "console_errors": errors, "failed_requests": failed}, ensure_ascii=False, indent=2))
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
