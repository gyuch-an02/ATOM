"""Capture Agent Chat UI on top of the Deep Agents graph, with real clicks:
reject the mail reply, approve the day plan, approve the share.

    python ui/capture_deep.py http://127.0.0.1:2024 day1   # after seeding up to e07 with --leave-pending
    python ui/capture_deep.py http://127.0.0.1:2024 day2   # after seeding e08–e11d, then e12 with --leave-pending

See ui/capture_all.sh for the full sequence."""

import asyncio
import os
import sys
from pathlib import Path

from playwright.async_api import async_playwright
from langgraph_sdk import get_client

API = sys.argv[1]
OUT = str(Path(__file__).resolve().parent / "captures")
BASE = "http://localhost:3000/?chatHistoryOpen=true&threadId="
CHROME = os.environ.get("CHROME_PATH")  # None uses Playwright's own Chromium
STEP = sys.argv[2] if len(sys.argv) > 2 else "day1"


async def thread_by_event(client, eid):
    for t in await client.threads.search(limit=100):
        if (t.get("metadata") or {}).get("event_id") == eid:
            return t["thread_id"]
    raise SystemExit(f"no thread for {eid}")


async def main():
    client = get_client(url=API)
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=CHROME) if CHROME else await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1440, "height": 1200}, device_scale_factor=2)

        async def open_(eid):
            tid = await thread_by_event(client, eid)
            await pg.goto(BASE + tid, wait_until="networkidle")
            await pg.add_style_tag(content="nextjs-portal{display:none!important}")
            await pg.wait_for_timeout(3000)

        async def shot(name):
            await pg.screenshot(path=f"{OUT}/{name}.png")
            print("saved", name)

        if STEP == "day1":
            await open_("e01"); await shot("01_day_pending")
            await open_("e02"); await shot("02_block_skeleton")
            await open_("e04"); await shot("03_stall_question_and_reply")
            await open_("e06"); await shot("04_mail_pending")
            await pg.get_by_role("button", name="거절", exact=True).click()
            await pg.get_by_placeholder("거절하는 이유를").fill("답장은 제가 직접 쓸게요")
            await pg.evaluate("document.activeElement && document.activeElement.blur()")
            await pg.wait_for_timeout(400)
            await shot("05_mail_rejecting")
            await pg.get_by_role("button", name="거절 보내기").click()
            await pg.wait_for_timeout(6000)
            await open_("e06"); await shot("06_mail_rejected")
            await open_("e01")
            await pg.get_by_role("button", name="승인", exact=True).click()
            await pg.wait_for_timeout(6000)
            await open_("e01"); await shot("07_day_approved")
            await open_("e07"); await shot("08_swap_pending")
        else:
            await open_("e10"); await shot("09_mail_remembered")
            await open_("e12"); await shot("10_share_pending")
            await pg.get_by_role("button", name="승인", exact=True).click()
            await pg.wait_for_timeout(6000)
            await open_("e12"); await shot("11_share_approved")
        await b.close()


asyncio.run(main())
