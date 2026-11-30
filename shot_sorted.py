"""정렬 확인용 스크린샷 — 라이브 390 뷰에서 칩을 줄바꿈해 세 개를 한 장에 담는다."""
import asyncio, pathlib

BASE = "https://bswjys.github.io/pickle-office/"
SHOTS = pathlib.Path("/workspace/downloads/pickle_office")
SHOTS.mkdir(parents=True, exist_ok=True)


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True,
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
        page = await ctx.new_page()
        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_selector(".chip")
        # 칩 줄은 옆으로 넘겨 보는 구조라, 확인용으로만 줄바꿈시켜 세 개를 한 장에 담는다
        await page.evaluate("""() => {
            const c = document.getElementById('chips');
            c.style.flexWrap = 'wrap';
            c.style.overflow = 'visible';
            c.style.height = 'auto';
        }""")
        await page.evaluate("document.getElementById('chips').scrollIntoView({block:'center'})")
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(SHOTS / "sorted_390.png"))
        print("saved", SHOTS / "sorted_390.png")
        await browser.close()


asyncio.run(main())
