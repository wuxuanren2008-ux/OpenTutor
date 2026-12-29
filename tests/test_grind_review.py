from datetime import date
import io, threading, time, unittest, zipfile
from unittest.mock import patch
import lecturer, materials, studio, store, config
import os, tempfile

def _pptx_bytes(slide_text: str, note_text: str) -> bytes:
    xml = ('<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
           'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cSld><p:spTree>'
           "<p:sp><p:txBody><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>")
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="notesSlide" Target="../notesSlides/notesSlide1.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", xml.format(slide_text))
        zf.writestr("ppt/slides/_rels/slide1.xml.rels", rels)
        zf.writestr("ppt/notesSlides/notesSlide1.xml", xml.format(note_text))
    return buf.getvalue()

def _sample_doc(refs=None) -> dict:
    return {
        "title": "二分查找", "subject": "算法", "goal": "掌握区间收缩", "provider": "codex",
        "lang": "mix", "notes": [], "sources": [], "recap": ["收缩区间", "单调前提"],
        "sections": [{
            "title": "边界不变量", "hook": "为何死循环？", "refs": list(refs or []), "retell": "复述指针移动",
            "beats": [{"board": "左闭右闭", "say": "排除中点"}, {"board": "终止", "say": "区间为空"}],
            "visual": {"kind": "flow", "label": "步骤", "items": ["取中点", "比较"]},
            "quiz": {"question": "每次排除？", "options": ["一半", "一个", "零"], "answer": 0, "why": "折半"},
        }],
    }

class GrindReviewTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for target,field,filename in [(store,"DB_PATH","test.db"),(config,"CONFIG_PATH","settings.json")]:
            redirect=patch.object(target,field,os.path.join(d.name,filename))
            redirect.start()
            self.addCleanup(redirect.stop)
        store.init()
        studio.init()

    def test_schema_and_normalize_ref_bounds(self):
        r0 = lecturer.schema(3)["properties"]["sections"]["items"]["properties"]["refs"]
        self.assertEqual(r0.get("minItems", 0), 0)
        r4 = lecturer.schema(3, refcount=4)["properties"]["sections"]["items"]["properties"]["refs"]
        self.assertGreaterEqual(r4.get("minItems", 0), 1)
        it = r4["items"]
        self.assertTrue((it.get("minimum") == 1 and it.get("maximum") == 4) or it.get("enum") == [1, 2, 3, 4])
        self.assertEqual(lecturer.normalize(_sample_doc([2]), 2, 1)["sections"][0]["refs"], [2])
        with self.assertRaises(lecturer.ModelError):
            lecturer.normalize(_sample_doc([]), 2, 1)
        with self.assertRaises(lecturer.ModelError):
            lecturer.normalize(_sample_doc([3]), 2, 1)

    def test_recognize_preserves_speaker_notes(self):
        mat = materials.Material("deck.pptx", _pptx_bytes("流程图标题", "强调边界条件"))
        with patch.object(materials.Material, "image", return_value=b"png"), patch.object(materials, "_ocr", return_value="x <= right"):
            out = mat.recognize(1)
        for expected in ("流程图标题", "讲者备注", "强调边界条件", "x <= right"):
            self.assertIn(expected, out)

    def test_cancelling_job_not_reused(self):
        studio.init()
        entered, release = threading.Event(), threading.Event()
        body = {"kind": "generate", "topic": "取消去重测试"}
        fake = lambda *_: (entered.set(), release.wait(2), _sample_doc())[2]
        with patch.object(lecturer, "generate", side_effect=fake):
            first = studio.start(body)["job"]
            self.assertTrue(entered.wait(1))
            try:
                studio.handle_post("/cancel", {"id": first})
                try:
                    second = studio.start(body)
                except ValueError:
                    second = None
                if second is not None:
                    self.assertNotEqual(second.get("job"), first)
            finally:
                release.set()
            end = time.monotonic() + 2
            while studio.job_status(first)["status"] == "running" and time.monotonic() < end:
                time.sleep(0.02)
            self.assertEqual(studio.job_status(first)["status"], "stopped")
            self.assertEqual(studio.catalogue()["lessons"], [])

    def test_schedule_and_delete_race_stats(self):
        studio.init()
        day = date(2026, 12, 28)
        self.assertEqual(studio.schedule(0, True, day), (1, "2026-12-31"))
        self.assertEqual(studio.schedule(0, False, day), (0, "2026-12-29"))
        past = type("PastDate", (date,), {"today": classmethod(lambda cls: date(2026, 1, 1))})
        def worker(lid, gate):
            gate.wait(1)
            try:
                studio.handle_post("/answer", {"id": lid, "section": 0, "choice": 1})
            except ValueError:
                pass
        with patch.object(studio, "date", past):
            for _ in range(8):
                lid, gate = studio.save(_sample_doc()), threading.Barrier(2)
                t = threading.Thread(target=worker, args=(lid, gate))
                t.start()
                gate.wait(1)
                studio.handle_post("/delete", {"id": lid, "confirm": True})
                t.join(2)
                self.assertFalse(t.is_alive())
        stats = studio.catalogue()["stats"]
        self.assertEqual(stats["attempted"], 0)
        self.assertEqual(stats["due"], len(studio.reviews()["items"]))

if __name__ == "__main__":
    unittest.main()
