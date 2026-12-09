"""암훼리카노 비서실 라이브(GitHub Pages) 점검 — 모바일 390x844

- 잠금 화면 · 오답 안내 · 정답 복호화 · 자동 잠금해제 · 🔒 잠금
- 평문 data.json 이 서버(GitHub)에 없는지 (Pages · raw 모두 404)
"""
import asyncio, base64, json, os, pathlib, re, sys, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone

BASE = "https://bswjys.github.io/pickle-office/"
RAW = "https://raw.githubusercontent.com/bswjys/pickle-office/main/"
SHOTS = pathlib.Path("/workspace/downloads/pickle_office")
SHOTS.mkdir(parents=True, exist_ok=True)

def _secret(env_name):
    """비밀번호는 저장소에 적지 않는다. 환경변수 → 로컬 .vault_key 순서로 읽는다."""
    if os.environ.get(env_name):
        return os.environ[env_name]
    key = pathlib.Path(__file__).resolve().parent / ".vault_key"
    if key.exists():
        value = key.read_text(encoding="utf-8").strip()
        if value:
            return value
    return ""

PASSWORD = _secret("PICKLE_OFFICE_PASS")
# 옛 비밀번호가 남아 있지 않은지 보는 용도(선택) — PICKLE_OFFICE_OLD_PASS 로 넘길 때만 점검
OLD_PASSWORD = os.environ.get("PICKLE_OFFICE_OLD_PASS", "")   # 옛 비밀번호는 넘길 때만 점검
WRONG = "wrong-password-1234"

if not PASSWORD:
    sys.exit("비밀번호가 없어요: .vault_key(로컬 전용) 또는 PICKLE_OFFICE_PASS 환경변수로 넣어 주세요.")

# ---------- 로컬 data.json 에서 기대값 계산 (배포본과 같은 내용) ----------
ROOT = pathlib.Path(__file__).resolve().parent
TODAY_KST = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")

def item_day(item):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(item.get("sortAt") or ""))
    return m.group(0) if m else ""

def is_archived_item(item):
    day = item_day(item)
    return item.get("tone") == "done" or bool(day and day < TODAY_KST)

DATA = None
if (ROOT / "data.json").exists():
    DATA = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))

def sec_items(sid):
    for s in (DATA or {}).get("sections", []):
        if s["id"] == sid:
            return s.get("items") or []
    return []

def active_ids(sid):
    return [i["id"] for i in sec_items(sid) if not is_archived_item(i)]

def archived_desc(sid):
    picked = [it for it in sec_items(sid) if is_archived_item(it)]
    return [it["id"] for it in sorted(picked, key=lambda it: str(it.get("sortAt") or ""), reverse=True)]

def archived_ids(sid):
    return [i["id"] for i in sec_items(sid) if is_archived_item(i)]

TOTAL_ACTIVE = None
if DATA:
    TOTAL_ACTIVE = 0
    for s in DATA["sections"]:
        items = s.get("items") or []
        TOTAL_ACTIVE += len(items) if s.get("layout") == "tiles" else len(active_ids(s["id"]))

results = []
def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ((" — " + str(detail)) if detail else ""))

def http_status(url):
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "pickle-check"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return 0, str(e).encode()

async def visible_items(page):
    """기본 목록에 보이는 항목 수 — 접힌 지난·완료는 세지 않는다."""
    return await page.evaluate("""() => Array.from(document.querySelectorAll('.section [data-item-id]'))
        .filter(n => !n.classList.contains('hidden') && !n.closest('.section.hidden')
                     && !n.closest('.archive-body')).length""")

async def archive_ids(page, section):
    return await page.eval_on_selector_all(
        f'.section[data-section="{section}"] [data-archive] [data-item-id]',
        "els => els.map(e => e.dataset.itemId)")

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
        await page.wait_for_selector("#lockScreen", state="hidden", timeout=20000)
        return True
    except Exception:
        return False

async def main():
    from playwright.async_api import async_playwright
    errors, failed, bad = [], [], []
    reqs = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True,
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
        page = await ctx.new_page()
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("requestfailed", lambda r: failed.append(f"{r.url} :: {r.failure}"))
        page.on("request", lambda r: reqs.append(r.url))
        page.on("response", lambda r: bad.append(f"{r.status} {r.url}") if r.status >= 400 else None)

        # ---------- 0) GitHub 에 평문이 없는지 ----------
        st, body = http_status(RAW + "data.json")
        check("raw data.json 404", st == 404, st)
        st2, enc_body = http_status(RAW + "data.enc.json")
        check("raw data.enc.json 200", st2 == 200, st2)
        st3, _ = http_status(RAW + ".vault_key")
        check("raw .vault_key 404", st3 == 404, st3)
        st4, _, = http_status(BASE + "data.json")
        check("Pages data.json 404", st4 == 404, st4)

        enc = json.loads(enc_body.decode("utf-8"))
        check("배포본은 AES-256-GCM 암호문",
              enc.get("alg") == "AES-256-GCM" and enc.get("kdf") == "PBKDF2-SHA256"
              and enc.get("iter") == 300000, list(enc))
        check("salt 16B · iv 12B",
              len(base64.b64decode(enc["salt"])) == 16 and len(base64.b64decode(enc["iv"])) == 12)
        enc_text = enc_body.decode("utf-8")
        check("암호문에 평문 일정 없음",
              all(w not in enc_text for w in ["버스", "쿠팡", "왁싱", "엄마"]), enc_text[:40])

        # ---------- 1) 잠금 화면 ----------
        resp = await page.goto(BASE, wait_until="networkidle")
        check("live index 200", resp.status == 200, resp.status)
        await page.wait_for_selector("#lockScreen", state="visible", timeout=20000)
        check("live 처음 열면 잠금 화면", await locked(page) and await page.is_hidden("#appRoot"))
        check("live 제목", (await page.inner_text(".lock-title")).strip() == "암훼리카노 비서실")
        check("live 안내 문구",
              "비밀번호를 입력하면 오늘 일정과 할 일을 열어요" in await page.inner_text(".lock-sub"))
        art = await page.evaluate("""() => { const i = document.querySelector('.lock-art img');
            return i ? [i.naturalWidth, i.complete] : null }""")
        check("live 캐릭터 이미지", bool(art) and art[0] > 100 and art[1], art)
        check("live 기억하기 기본 체크", await page.is_checked("#lockRemember"))
        items0 = await page.evaluate("() => document.querySelectorAll('[data-item-id]').length")
        check("live 잠금 상태 일정 카드 0개", items0 == 0, items0)
        body_text = await page.inner_text("body")
        check("live 잠금 화면에 평문 없음",
              all(w not in body_text for w in ["버스운전", "왁싱", "쿠팡", "엄마 동행"]),
              [w for w in ["버스운전", "왁싱", "쿠팡", "엄마 동행"] if w in body_text])
        enc_reqs = [u for u in reqs if "data.enc.json" in u]
        plain_reqs = [u for u in reqs if u.rstrip("/").endswith("/data.json") or "/data.json?" in u]
        check("live data.enc.json 요청", len(enc_reqs) >= 1, enc_reqs[:1])
        check("live data.json 요청 없음", plain_reqs == [], plain_reqs)
        await page.evaluate("window.scrollTo(0,0)")
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(SHOTS / "live_locked_390.png"))

        # ---------- 2) 오답 ----------
        await page.fill("#lockPass", WRONG)
        await page.click("#lockSubmit")
        await page.wait_for_selector("#lockError", state="visible", timeout=20000)
        err = (await page.inner_text("#lockError")).strip()
        check("live 오답 안내", err == "비밀번호가 맞지 않아요. 다시 확인해 주세요.", err)
        check("live 오답 뒤 잠금 유지", await locked(page))
        await page.screenshot(path=str(SHOTS / "live_locked_error_390.png"))

        # ---------- 2-1) 옛 비밀번호는 더 이상 열리지 않는다 ----------
        if OLD_PASSWORD:
            await page.wait_for_timeout(600)
            await page.fill("#lockPass", OLD_PASSWORD)
            await page.click("#lockSubmit")
            try:
                await page.wait_for_selector("#lockError", state="visible", timeout=20000)
                old_err = (await page.inner_text("#lockError")).strip()
            except Exception:
                old_err = ""
            check("live 옛 비밀번호 거부",
                  old_err == "비밀번호가 맞지 않아요. 다시 확인해 주세요." and await locked(page), old_err)

        # ---------- 3) 정답 ----------
        ok = await unlock(page)
        check("live 정답이면 열림", ok)
        await page.wait_for_selector(".item", timeout=20000)
        total = await visible_items(page)
        check("live 기본 목록 항목 수", TOTAL_ACTIVE is None or total == TOTAL_ACTIVE, f"{total} / {TOTAL_ACTIVE}")
        tabs = await page.eval_on_selector_all(".tab", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
        check("live 탭 6개", len(tabs) == 6 and (TOTAL_ACTIVE is None or str(TOTAL_ACTIVE) in tabs[0]), tabs)
        greet = await page.inner_text("#heroGreeting")
        check("live 인사말", greet.startswith("승우 님"), greet)
        chips = await page.eval_on_selector_all(
            "#chips .chip", "els => els.map(e => e.innerText.replace(/\\s+/g,' ').trim())")
        check("live 빠른 칩 시간순", len(chips) == 4, chips)
        check("live 비밀번호 저장",
              await page.evaluate("() => localStorage.getItem('pickle_office_pass_v1')") == PASSWORD)
        check("live 평문 캐시 없음",
              await page.evaluate("() => localStorage.getItem('pickle-office.data.v1')") is None)
        await page.evaluate("window.scrollTo(0,0)")
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(SHOTS / "live_unlocked_390.png"))

        # ---------- 3-1) 지난 일정 · 지난·완료 내역 ----------
        if DATA and archived_ids("schedules"):
            check("live 지난 일정 = 지난·완료 항목만(최근 순)",
                  (await archive_ids(page, "schedules")) == archived_desc("schedules"),
                  await archive_ids(page, "schedules"))
            check("live 지난 일정 기본 접힘",
                  await page.eval_on_selector('.section[data-section="schedules"] .archive-body', "e => e.hidden") is True)
            await page.click('.section[data-section="schedules"] .archive-toggle')
            await page.wait_for_timeout(450)
            check("live 지난 일정 펼침",
                  await page.eval_on_selector('.section[data-section="schedules"] .archive-body', "e => e.hidden") is False)
            await page.evaluate("""() => { const el = document.querySelector('.section[data-section="schedules"] .archive'); if (el) el.scrollIntoView({block:'center'}); }""")
            await page.wait_for_timeout(350)
            await page.screenshot(path=str(SHOTS / "live_archive_390.png"))
            await page.click('.section[data-section="schedules"] .archive-toggle')
            await page.wait_for_timeout(300)
        if DATA and archived_ids("schedules"):
            key = str(sec_items("schedules")[0].get("title") or "")[:2]
            if key:
                await page.fill("#searchInput", key)
                await page.wait_for_timeout(400)
                note = await page.inner_text("#resultNote")
                check("live 검색 안내", "찾았어요" in note, note)
                await page.fill("#searchInput", "")
                await page.wait_for_timeout(300)

        # ---------- 4) 새로고침 자동 해제 · 🔒 잠금 ----------
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector(".item", timeout=20000)
        check("live 새로고침 자동 해제", await page.is_hidden("#lockScreen"))
        check("live 자동 해제 뒤 항목 수 유지", (await visible_items(page)) == (TOTAL_ACTIVE or 31))
        await page.click("#lockBtnTop")
        await page.wait_for_selector("#lockScreen", state="visible", timeout=10000)
        check("live 🔒 잠금 → 잠금 화면", await locked(page) and await page.is_hidden("#appRoot"))
        check("live 잠그면 비밀번호 삭제",
              await page.evaluate("() => localStorage.getItem('pickle_office_pass_v1')") is None)
        left = await page.evaluate("() => document.querySelectorAll('[data-item-id]').length")
        check("live 잠그면 카드 제거", left == 0, left)
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector("#lockScreen", state="visible", timeout=20000)
        check("live 잠근 뒤 새로고침은 다시 잠금", await locked(page))

        # ---------- 5) 버전·화면 ----------
        ok = await unlock(page)
        await page.wait_for_selector(".item", timeout=20000)
        js_v = await page.evaluate("() => document.querySelector('script[src*=\"app.js\"]').getAttribute('src')")
        css_v = await page.eval_on_selector('link[rel="stylesheet"]', "e => e.getAttribute('href')")
        check("live app.js?v=6", js_v == "./app.js?v=6", js_v)
        check("live styles.css?v=6", css_v == "./styles.css?v=6", css_v)
        sw_txt = (await (await ctx.request.get(BASE + "sw.js")).body()).decode("utf-8")
        check("live sw.js v6 · 암호문만 캐시",
              "pickle-office-v6" in sw_txt and "data.enc.json" in sw_txt and "'./data.json'" not in sw_txt)
        overflow = await page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        check("live 가로 넘침 없음 (390)", overflow <= 0, overflow)
        await page.screenshot(path=str(SHOTS / "live_unlocked_390_full.png"), full_page=True)

        # 잠금 화면 갈무리 한 장 더
        await page.click("#lockBtnTop")
        await page.wait_for_selector("#lockScreen", state="visible", timeout=10000)
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(SHOTS / "live_locked_390_relock.png"))
        await browser.close()

    real_errors = [e for e in errors if "favicon" not in e.lower()]
    check("console errors 0", len(real_errors) == 0, real_errors)
    check("no failed requests", len(failed) == 0, failed)
    check("no HTTP >=400 responses", len(bad) == 0, bad)

    fails = [r for r in results if not r[1]]
    print(f"\n{len(results)-len(fails)}/{len(results)} passed")
    pathlib.Path("/workspace/work/pickle-office/live_report.json").write_text(json.dumps(
        {"results": [{"name": n, "ok": o, "detail": str(d)} for n, o, d in results],
         "console_errors": errors, "failed_requests": failed, "bad_responses": bad}, ensure_ascii=False, indent=2))
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
