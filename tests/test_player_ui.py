from contextlib import contextmanager
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

import config
import server
import store
import studio

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
class PlayerUITests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for target, field, filename in [
            (store, "DB_PATH", "test.db"),
            (config, "CONFIG_PATH", "settings.json"),
        ]:
            redirect = patch.object(target, field, os.path.join(d.name, filename))
            redirect.start()
            self.addCleanup(redirect.stop)
        store.init()
        studio.init()
        self.srv, self.port = server.pick_server(0)
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.port}/"

        def cleanup():
            studio.stop_all()
            self.srv.shutdown()
            self.srv.server_close()
            self.thread.join(2)

        self.addCleanup(cleanup)

    @contextmanager
    def _new_browser_page(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1360, "height": 870}, locale="zh-CN")
                page.set_default_timeout(8000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                yield page, errors
            finally:
                browser.close()

    def test_empty_asked_preserves_saved_position(self):
        studio.lesson("bubble")
        studio.handle_post("/progress", {"id": "bubble", "section": 1, "beat": 2})
        with self._new_browser_page() as (page, errors):
            page.goto(self.base_url + "#lesson/bubble/", wait_until="networkidle")
            page.wait_for_selector(".chapter.current")
            page.wait_for_timeout(300)
            cur = studio.lesson("bubble")
            self.assertEqual((cur["current"], cur["beat"]), (1, 2))
            self.assertEqual(page.locator(".chapter.current").get_attribute("data-section"), "1")
            self.assertEqual(errors, [])

    def test_progress_retry_and_quiz_done_on_leave(self):
        studio.lesson("bubble")
        progress_bodies = []
        failed_once = {"done": False}
        answer_seen = threading.Event()

        with self._new_browser_page() as (page, errors):

            def handle_progress(route):
                body = json.loads(route.request.post_data or "{}")
                progress_bodies.append(body)
                if not failed_once["done"] and body.get("done") is not None:
                    failed_once["done"] = True
                    route.fulfill(status=500, content_type="application/json", body=json.dumps({"error": "boom"}))
                else:
                    route.continue_()

            def handle_answer(route):
                answer_seen.set()
                page.wait_for_timeout(250)
                route.continue_()

            page.route("**/api/studio/progress", handle_progress)
            page.route("**/api/studio/answer", handle_answer)

            page.goto(self.base_url + "#lesson/bubble", wait_until="networkidle")
            page.wait_for_selector("#play")

            # Advance to last beat of section 0 and click #do-quiz (triggers record(0) which fails once).
            page.click('[data-beat="2"]')
            page.click("#do-quiz")
            page.wait_for_selector('[data-answer="1"]')
            page.wait_for_timeout(200)
            self.assertTrue(failed_once["done"])
            self.assertNotIn(0, studio.lesson("bubble")["done"])

            # Move to section 1 -> next /progress must retry done: 0.
            page.click('[data-section="1"]')
            page.wait_for_timeout(250)
            self.assertIn(0, studio.lesson("bubble")["done"])
            retried = [b for b in progress_bodies[1:] if b.get("done") == 0 or (isinstance(b.get("done"), list) and 0 in b.get("done"))]
            self.assertTrue(retried, f"Expected retry with done=0, got {progress_bodies}")

            # Open section 1 quiz, click answer, and immediately switch to section 0 before response returns.
            page.click("#check")
            page.wait_for_selector('[data-answer="2"]')
            page.click('[data-answer="2"]')
            page.click('[data-section="0"]')
            page.wait_for_timeout(600)
            self.assertTrue(answer_seen.is_set())
            self.assertIn(1, studio.lesson("bubble")["done"])
            self.assertEqual(errors, [])

    def test_focus_retention_inert_and_ink_escape(self):
        studio.lesson("bubble")
        with self._new_browser_page() as (page, errors):
            page.goto(self.base_url + "#lesson/bubble", wait_until="networkidle")
            page.wait_for_selector("#pen")

            # Focus #pen, click it, verify focus remains; Space natively toggles #pen without starting playback.
            page.focus("#pen")
            page.click("#pen")
            self.assertEqual(page.evaluate("document.activeElement?.id"), "pen")
            self.assertEqual(page.locator("#pen").get_attribute("aria-pressed"), "true")
            page.keyboard.press("Space")
            page.wait_for_timeout(150)
            self.assertEqual(page.locator("#play").get_attribute("aria-label"), "播放讲解")
            self.assertEqual(page.locator("#pen").get_attribute("aria-pressed"), "false")

            # Enable #pen, start dragging ink, press Escape, release pointerup, re-enable #pen and draw a stroke.
            page.click("#pen")
            self.assertEqual(page.locator("#pen").get_attribute("aria-pressed"), "true")
            box = page.locator("#ink").bounding_box()
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(cx, cy)
            page.mouse.down()
            page.keyboard.press("Escape")
            page.mouse.up()
            self.assertEqual(page.locator("#pen").get_attribute("aria-pressed"), "false")

            page.click("#pen")
            page.mouse.move(cx - 20, cy - 10)
            page.mouse.down()
            page.mouse.move(cx + 25, cy + 15)
            page.mouse.up()
            page.wait_for_selector("#undo")
            page.keyboard.press("Escape")

            # Focus time-rail seek button [data-to="1"], trigger transport via sound toggle, confirm focus stays.
            page.focus('[data-to="1"]')
            self.assertEqual(page.evaluate("document.activeElement?.dataset?.to"), "1")
            page.evaluate("document.querySelector('#sound').dispatchEvent(new MouseEvent('click', {bubbles:true}))")
            page.wait_for_timeout(100)
            self.assertEqual(page.evaluate("document.activeElement?.dataset?.to"), "1")

            # Open #teachback -> #paper and #deck must be inert.
            page.click("#teachback")
            self.assertTrue(page.evaluate("document.querySelector('#paper').inert"))
            self.assertTrue(page.evaluate("document.querySelector('#deck').inert"))
            page.click("#close-side")
            self.assertFalse(page.evaluate("document.querySelector('#paper').inert"))
            self.assertFalse(page.evaluate("document.querySelector('#deck').inert"))
            self.assertEqual(errors, [])

    def test_sidebar_draft_preservation_and_cross_section_stop(self):
        studio.lesson("bubble")
        cancelled = []
        with self._new_browser_page() as (page, errors):

            def handle_catalog(route):
                if route.request.url.endswith("/api/studio"):
                    resp = route.fetch()
                    data = resp.json()
                    data["config"]["provider"] = "codex"
                    route.fulfill(response=resp, body=json.dumps(data))
                else:
                    route.continue_()

            def handle_start(route):
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"job": "mock-ask-1"}))

            def handle_job(route):
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"status": "running", "label": "thinking", "detail": ""}),
                )

            def handle_cancel(route):
                cancelled.append(json.loads(route.request.post_data or "{}"))
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"status": "stopped"}))

            page.route("**/api/studio", handle_catalog)
            page.route("**/api/studio/start", handle_start)
            page.route("**/api/studio/job?*", handle_job)
            page.route("**/api/studio/cancel", handle_cancel)

            page.goto(self.base_url + "#lesson/bubble", wait_until="networkidle")
            page.wait_for_selector("#ask")
            page.click("#ask")
            page.fill("#ask-input", "为什么最大值一定会换到末尾？")
            page.click("#submit-ask")
            page.wait_for_selector("#stop-ask")

            # Close sidebar with Escape while request is pending.
            page.keyboard.press("Escape")
            self.assertTrue(page.evaluate("document.querySelector('#aside').hidden"))

            # Switch to section 1 and open ask sidebar -> shows cross-section stop label and keeps input usable.
            page.click('[data-section="1"]')
            page.click("#ask")
            page.wait_for_selector("#stop-ask")
            self.assertIn("停止第 1 节提问", page.locator("#stop-ask").inner_text())
            self.assertFalse(page.locator("#ask-input").is_disabled())

            # Stop cancels immediately and unlocks submit button.
            page.click("#stop-ask")
            page.wait_for_selector("#submit-ask")
            self.assertTrue(any(c.get("id") == "mock-ask-1" for c in cancelled))

            # Return to section 0 -> original draft is preserved and submit is enabled.
            page.click('[data-section="0"]')
            page.click("#ask")
            page.wait_for_selector("#ask-input")
            self.assertEqual(page.locator("#ask-input").input_value(), "为什么最大值一定会换到末尾？")
            self.assertFalse(page.locator("#submit-ask").is_disabled())
            self.assertEqual(errors, [])

    def test_voice_failure_no_spam_and_hang_timeout(self):
        studio.lesson("bubble")
        with self._new_browser_page() as (page, errors):
            page.goto(self.base_url + "#lesson/bubble", wait_until="networkidle")
            page.wait_for_selector("#play")

            # Deliberately exercise browser TTS failure even on hosts with native Windows voices.
            page.route("**/api/studio/voices", lambda r: r.fulfill(json={"voices": []}))
            # Scenario 1: TTS fails synchronously on speak() -> falls back cleanly, single toast, advances caption.
            page.evaluate("""() => {
                window.__toasts = [];
                const orig = document.querySelector('#alerts');
                new MutationObserver(muts => {
                    for (const m of muts) for (const n of m.addedNodes) {
                        if (n.textContent) window.__toasts.push(n.textContent);
                    }
                }).observe(orig, {childList: true});
                window.Grind = {
                    ...window.Grind,
                    systemVoice: async () => ({
                        silent: false,
                        speak(_t, opts) { opts.onFail(); return () => {}; }
                    }),
                    silentVoice: {
                        silent: true,
                        speak(_t, opts) {
                            const id = setTimeout(() => opts.onEnd(), 30);
                            return () => clearTimeout(id);
                        }
                    }
                };
            }""")
            first_cap = page.locator("#caption").inner_text()
            page.click("#play")
            page.wait_for_timeout(300)
            second_cap = page.locator("#caption").inner_text()
            self.assertNotEqual(first_cap, second_cap)
            fail_toasts = page.evaluate("window.__toasts.filter(t => t.includes('本机语音暂不可用')).length")
            self.assertEqual(fail_toasts, 1)

            # Scenario 2: systemVoice hangs forever -> 3s timeout switches to subtitles without stalling.
            page.reload(wait_until="networkidle")
            page.wait_for_selector("#play")
            page.evaluate("""() => {
                window.Grind = {
                    ...window.Grind,
                    systemVoice: () => new Promise(() => {}),
                    silentVoice: {
                        silent: true,
                        speak(_t, opts) {
                            const id = setTimeout(() => opts.onEnd(), 30);
                            return () => clearTimeout(id);
                        }
                    }
                };
            }""")
            first_cap2 = page.locator("#caption").inner_text()
            page.click("#play")
            page.wait_for_timeout(3500)
            self.assertNotEqual(page.locator("#caption").inner_text(), first_cap2)
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
