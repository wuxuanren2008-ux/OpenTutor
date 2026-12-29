from datetime import date
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import config
import game
import lecturer
import materials
import store
import studio


def _sample_doc(title="二分查找") -> dict:
    return {
        "title": title,
        "subject": "算法",
        "goal": "掌握区间收缩",
        "provider": "codex",
        "lang": "mix",
        "notes": [],
        "sources": [],
        "recap": ["收缩区间", "单调前提"],
        "sections": [
            {
                "title": "边界不变量",
                "hook": "为何死循环？",
                "refs": [],
                "retell": "复述指针移动",
                "beats": [
                    {"board": "左闭右闭", "say": "排除中点"},
                    {"board": "终止", "say": "区间为空"},
                ],
                "visual": {"kind": "flow", "label": "步骤", "items": ["取中点", "比较"]},
                "quiz": {"question": "每次排除？", "options": ["一半", "一个", "零"], "answer": 0, "why": "折半"},
            },
            {
                "title": "循环终止",
                "hook": "什么时候停？",
                "refs": [],
                "retell": "复述终止条件",
                "beats": [
                    {"board": "left > right", "say": "区间为空"},
                    {"board": "返回 -1", "say": "未找到目标"},
                ],
                "visual": {"kind": "contrast", "label": "边界", "items": ["闭区间", "开区间"]},
                "quiz": {"question": "何时停止？", "options": ["越界", "相等", "为零"], "answer": 0, "why": "区间空"},
            },
        ],
    }


def _wait_job(job_id: str, timeout: float = 3.0) -> dict:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        status = studio.job_status(job_id)
        if status["status"] != "running":
            return status
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


class PlayerBackendFixTests(unittest.TestCase):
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
        orig_jobs = dict(studio._JOBS)
        self.addCleanup(lambda: (studio._JOBS.clear(), studio._JOBS.update(orig_jobs)))
        self.addCleanup(studio.stop_all, 3)

    def test_progress_accepts_list_and_validates(self):
        lid = studio.save(_sample_doc())
        with patch.object(game, "award") as award, patch.object(game, "bump_goal") as bump:
            res = studio.handle_post("/progress", {"id": lid, "section": 0, "beat": 1, "done": 0})
            self.assertEqual(res["done"], [0])
            self.assertEqual(award.call_count, 1)
            bump.assert_called_with("board", 1)

            # Batch retry containing already-done 0 plus new 1 only counts section 1 once.
            res = studio.handle_post("/progress", {"id": lid, "section": 1, "beat": 0, "done": [0, 1, 1]})
            self.assertEqual(res["done"], [0, 1])
            self.assertEqual(award.call_count, 2)
            bump.assert_called_with("board", 1)

            for bad in (True, False, -1, 2, [0, True], [0, 99], "0"):
                with self.assertRaises(ValueError):
                    studio.handle_post("/progress", {"id": lid, "section": 0, "beat": 0, "done": bad})

    def test_answer_marks_section_done_and_delete_race_safe(self):
        lid = studio.save(_sample_doc())
        res = studio.handle_post("/answer", {"id": lid, "section": 0, "choice": 0})
        self.assertTrue(res["correct"])
        self.assertEqual(res["done"], [0])
        self.assertEqual(studio.lesson(lid)["done"], [0])

        # Replaying an already-answered quiz keeps section marked done without error.
        res2 = studio.handle_post("/answer", {"id": lid, "section": 0, "choice": 1})
        self.assertEqual(res2["done"], [0])
        self.assertEqual(studio.lesson(lid)["done"], [0])

        # Concurrent answer + delete must never leave orphan checks or stats mismatch.
        past = type("PastDate", (date,), {"today": classmethod(lambda cls: date(2026, 1, 1))})

        def worker(lesson_id, gate):
            gate.wait(1)
            try:
                studio.handle_post("/answer", {"id": lesson_id, "section": 0, "choice": 1})
            except ValueError:
                pass

        with patch.object(studio, "date", past):
            for _ in range(6):
                target = studio.save(_sample_doc())
                gate = threading.Barrier(2)
                t = threading.Thread(target=worker, args=(target, gate))
                t.start()
                gate.wait(1)
                studio.handle_post("/delete", {"id": target, "confirm": True})
                t.join(2)
                self.assertFalse(t.is_alive())
        stats = studio.catalogue()["stats"]
        items = studio.reviews()["items"]
        # Only the first lesson (`lid`, answered today so due in +3 days) remains after concurrent deletes.
        self.assertEqual(stats["attempted"], 1)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], lid)
        self.assertEqual(stats["due"], sum(1 for item in items if item["ready"]))

    def test_ocr_fingerprint_dedup_across_restart_and_manual_ocr(self):
        mat = materials.Material("scan.txt", b"page one auto ocr")
        with materials._LOCK:
            materials._OPEN[mat.id] = mat
        self.addCleanup(lambda: materials._OPEN.pop(mat.id, None))

        body = {"kind": "generate", "topic": "扫描讲义", "sources": [{"id": mat.id, "range": "1"}]}

        def fake_auto_ocr(*_):
            mat.ocr_pages.add(1)
            return _sample_doc("自动OCR课堂")

        with patch.object(lecturer, "generate", side_effect=fake_auto_ocr) as gen:
            first = studio.start(body)
            self.assertIn("job", first)
            status = _wait_job(first["job"])
            self.assertEqual(status["status"], "ready")
            lesson_id = status["result"]["id"]
            self.assertEqual(gen.call_count, 1)

            # Same session (ocr_pages still contains 1) deduplicates.
            self.assertEqual(studio.start(body), {"existing": lesson_id})
            # Simulated restart / cache eviction (ocr_pages empty) still deduplicates.
            mat.ocr_pages.clear()
            self.assertEqual(studio.start(body), {"existing": lesson_id})
            self.assertEqual(gen.call_count, 1)

        # Delete cleans fingerprint mapping rows too.
        studio.handle_post("/delete", {"id": lesson_id, "confirm": True})
        with store._conn() as c:
            cnt = c.execute("SELECT COUNT(*) FROM classroom_fingerprints WHERE lesson=?", (lesson_id,)).fetchone()[0]
        self.assertEqual(cnt, 0)

        # Without auto OCR, later manual OCR produces a distinct fingerprint and allows regeneration.
        mat2 = materials.Material("manual.txt", b"page two manual ocr")
        with materials._LOCK:
            materials._OPEN[mat2.id] = mat2
        self.addCleanup(lambda: materials._OPEN.pop(mat2.id, None))
        body2 = {"kind": "generate", "topic": "手动OCR讲义", "sources": [{"id": mat2.id, "range": "1"}]}

        with patch.object(lecturer, "generate", return_value=_sample_doc("手动OCR课堂")) as gen2:
            first2 = studio.start(body2)
            status2 = _wait_job(first2["job"])
            self.assertEqual(status2["status"], "ready")
            self.assertEqual(gen2.call_count, 1)
            self.assertEqual(studio.start(body2), {"existing": status2["result"]["id"]})

            mat2.ocr_pages.add(1)
            second2 = studio.start(body2)
            self.assertIn("job", second2)
            self.assertEqual(_wait_job(second2["job"])["status"], "ready")
            self.assertEqual(gen2.call_count, 2)

    def test_stale_followup_auto_cancelled_on_new_start(self):
        lid = studio.save(_sample_doc())
        entered = threading.Event()
        release = threading.Event()

        def slow_followup(doc, body, stop, notify):
            entered.set()
            release.wait(2)
            if stop.is_set():
                raise lecturer.ModelError("已停止生成。")
            return {"answer": "ok"}

        base = time.monotonic()
        with patch.object(lecturer, "followup", side_effect=slow_followup):
            first = studio.start({"kind": "ask", "id": lid, "section": 0, "text": "第一问"})["job"]
            try:
                self.assertTrue(entered.wait(1))
                first_stop = studio._JOBS[first]["stop"]
                self.assertFalse(first_stop.is_set())

                # Advance monotonic clock past stale window without polling first job.
                with patch.object(studio.time, "monotonic", return_value=base + 35.0):
                    second = studio.start({"kind": "ask", "id": lid, "section": 0, "text": "第二问"})["job"]
                self.assertNotEqual(second, first)
                self.assertTrue(first_stop.is_set())
            finally:
                release.set()
            self.assertEqual(_wait_job(first)["status"], "stopped")
            self.assertEqual(_wait_job(second)["status"], "ready")


if __name__ == "__main__":
    unittest.main()
