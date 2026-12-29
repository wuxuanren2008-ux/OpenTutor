"""Local classroom catalogue, progress, spaced review and one-shot background requests."""
from __future__ import annotations
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import threading
import time
import uuid

import config
import connections
import game
import lecturer
import materials
import paths
import store
import subscription
from subscription import ModelError

# Intervals from dsh-Grind src/model/recall.ts (MIT, SenmuuuuW).
GAPS = (1, 3, 7, 14, 30)
_JOBS = {}
_AUTH_DRAFTS = {}
_GUARD = threading.RLock()
_REVIEW = threading.Lock()
_DEMOS = ("bubble", "binary")
_FOLLOWUP_STALE_SECONDS = 30.0


def init():
    with store._conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS classrooms(
            id TEXT PRIMARY KEY, fingerprint TEXT, title TEXT, subject TEXT, provider TEXT,
            size INTEGER, pages INTEGER, payload TEXT, created TEXT, updated TEXT,
            section INTEGER DEFAULT 0, beat INTEGER DEFAULT 0, done TEXT DEFAULT '[]');
        CREATE INDEX IF NOT EXISTS classroom_signature ON classrooms(fingerprint);
        CREATE TABLE IF NOT EXISTS classroom_checks(
            lesson TEXT, section INTEGER, first_choice INTEGER, choice INTEGER,
            correct INTEGER, step INTEGER, due TEXT, answered TEXT, PRIMARY KEY(lesson,section));
        CREATE TABLE IF NOT EXISTS classroom_fingerprints(
            fingerprint TEXT, lesson TEXT, PRIMARY KEY(fingerprint,lesson));
        """)


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def demo(slug):
    if slug not in _DEMOS:
        raise ValueError("未找到示范课。")
    return json.loads(Path(paths.static_dir(), "sample-" + slug + ".json").read_text(encoding="utf-8-sig"))


def save(doc, fingerprint="", key=None, extra_fingerprints=(), count_request=False):
    key = key or "ot-" + uuid.uuid4().hex[:16]
    now = store._now()
    fps = {fp for fp in (fingerprint, *extra_fingerprints) if fp}
    with store._conn() as c:
        c.execute("""INSERT OR IGNORE INTO classrooms(id,fingerprint,title,subject,provider,size,pages,
                     payload,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                  (key, fingerprint, doc["title"], doc["subject"], doc["provider"], len(doc["sections"]),
                   len(doc["sources"]), dump(doc), now, now))
        for fp in fps:
            c.execute("INSERT OR IGNORE INTO classroom_fingerprints(fingerprint,lesson) VALUES(?,?)",
                      (fp, key))
        if count_request:
            c.execute("""INSERT INTO progress(key,value) VALUES('classroom_calls','1')
                         ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1""")
    return key


def lesson(key):
    with store._conn() as c:
        r = c.execute("SELECT * FROM classrooms WHERE id=?", (key,)).fetchone()
        if r is None and key in _DEMOS:
            save(demo(key), key=key)
            r = c.execute("SELECT * FROM classrooms WHERE id=?", (key,)).fetchone()
        if not r:
            raise ValueError("课堂不存在或已移除。")
        checks = c.execute("SELECT * FROM classroom_checks WHERE lesson=?", (key,)).fetchall()
    doc = json.loads(r["payload"])
    doc.update({"id": key, "current": r["section"], "beat": r["beat"], "done": json.loads(r["done"]),
                "checks": {str(x["section"]): dict(x) for x in checks}})
    return doc


def catalogue():
    with store._conn() as c:
        rows = [dict(r) for r in c.execute("""SELECT id,title,subject,provider,size,pages,created,updated,
                       section,beat,done FROM classrooms ORDER BY updated DESC, rowid DESC""")]
        stats = c.execute("""SELECT COUNT(*) n, SUM(correct) passed,
             SUM(CASE WHEN due<=? THEN 1 ELSE 0 END) due FROM classroom_checks h JOIN classrooms c ON h.lesson=c.id""",
                          (date.today().isoformat(),)).fetchone()
    for r in rows:
        r["done"] = len(json.loads(r["done"]))
    with _GUARD:
        active = [k for k, job in _JOBS.items() if job["status"] == "running" and job["kind"] == "generate"]
    cfg = config.public_config()
    model = subscription.configured_model() if cfg["provider"]=="codex" else cfg.get("antigravity_model","")
    return {"lessons": rows, "config": cfg, "model": model,
            "stats": {"attempted": stats["n"], "passed": stats["passed"] or 0, "due": stats["due"] or 0,
                      "calls": int(store.get_progress("classroom_calls", "0"))},
            "active": active}


def progress(body):
    key = body["id"]
    idx, beat = int(body["section"]), int(body.get("beat", 0))
    with store._conn() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT payload,done FROM classrooms WHERE id=?", (key,)).fetchone()
        if not r:
            raise ValueError("课堂不存在。")
        sections = json.loads(r["payload"])["sections"]
        if not 0 <= idx < len(sections) or not 0 <= beat < len(sections[idx]["beats"]):
            raise ValueError("无效的课堂位置。")
        done = set(json.loads(r["done"]))
        mark = body.get("done")
        new_marks = []
        if mark is not None:
            raw_marks = list(mark) if isinstance(mark, (list, tuple)) else [mark]
            for item in raw_marks:
                if type(item) is not int or not 0 <= item < len(sections):
                    raise ValueError("无效的小节。")
                if item not in done:
                    done.add(item)
                    new_marks.append(item)
        c.execute("UPDATE classrooms SET section=?,beat=?,done=?,updated=? WHERE id=?",
                  (idx, beat, dump(sorted(done)), store._now(), key))
    if new_marks:
        game.award("board")
        game.bump_goal("board", len(new_marks))
    return {"done": sorted(done)}


def schedule(step, correct, today):
    index = step + 1 if correct else 0
    due = (today + timedelta(days=GAPS[index])).isoformat() if index < len(GAPS) else None
    return index, due


def answer(body):
    key, idx, choice = body["id"], int(body["section"]), int(body["choice"])
    with _REVIEW:
        doc = lesson(key)
        if idx not in range(len(doc["sections"])) or choice not in range(3):
            raise ValueError("题目或选项不存在。")
        quiz = doc["sections"][idx]["quiz"]
        old, today = doc["checks"].get(str(idx)), date.today()
        correct = choice == quiz["answer"]
        is_review = body.get("review") is True
        eligible = old and old["due"] and old["due"] <= today.isoformat()
        if is_review and not eligible:
            raise ValueError("本题今天无需再复习。")
        # Replaying a quiz never resets a wrong answer's due date or farms points.
        should_record_check = not old or (is_review and eligible)
        step = due = None
        if should_record_check:
            step, due = schedule(old["step"] if old else 0, correct, today)
        else:
            due = old["due"]
        gained_board = False
        with store._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT done FROM classrooms WHERE id=?", (key,)).fetchone()
            if not row:
                raise ValueError("课堂不存在或已移除。")
            done_set = set(json.loads(row["done"]))
            if idx not in done_set:
                done_set.add(idx)
                gained_board = True
                c.execute("UPDATE classrooms SET done=?,updated=? WHERE id=?",
                          (dump(sorted(done_set)), store._now(), key))
            if should_record_check:
                c.execute("""INSERT OR REPLACE INTO classroom_checks VALUES(?,?,?,?,?,?,?,?)""",
                          (key, idx, old["first_choice"] if old else choice, choice, int(correct),
                           step, due, store._now()))
        if gained_board:
            game.award("board")
            game.bump_goal("board", 1)
        if should_record_check:
            game.award("review" if is_review else "quiz")
            if is_review:
                game.bump_goal("review", 1)
        return {"correct": correct, "answer": quiz["answer"], "why": quiz["why"], "due": due,
                "done": sorted(done_set)}


def reviews():
    with store._conn() as c:
        rows = c.execute("""SELECT h.lesson,h.section,h.correct,h.due,c.title,c.payload FROM classroom_checks h
                      JOIN classrooms c ON h.lesson=c.id WHERE h.due IS NOT NULL
                      ORDER BY h.due ASC,h.correct ASC,c.updated DESC""").fetchall()
    out = []
    for r in rows:
        part = json.loads(r["payload"])["sections"][r["section"]]
        out.append({"id": r["lesson"], "section": r["section"], "title": r["title"],
                    "lesson_title": part["title"], "question": part["quiz"]["question"],
                    "options": part["quiz"]["options"], "due": r["due"], "correct": bool(r["correct"]),
                    "ready": r["due"] <= date.today().isoformat()})
    return {"items": out}


def _signature(body):
    cfg = config.get_config()
    fields = {"topic": str(body.get("topic") or "").strip(), "lang": body.get("lang", "mix"),
              "level": body.get("level", "college"), "style": body.get("style", "teach"),
              "size": body.get("size", "normal"), "images": bool(body.get("images")),
              "provider": body.get("provider", cfg["provider"]), "sources": []}
    for src in body.get("sources", []):
        item = materials.get(src["id"])
        pages = materials.page_numbers(src.get("range"),len(item.pages))
        fields["sources"].append([item.id,pages,sorted(set(pages) & item.ocr_pages)])
    kind = fields.get("provider", cfg["provider"])
    if kind == "magpie":
        fields["model"] = cfg["magpie_model"]
    elif kind == "antigravity":
        fields["model"] = cfg["antigravity_model"]
    elif kind == "codex" and cfg["provider"]=="codex":
        fields["model"] = subscription.configured_model()
    else:
        fields["model"] = cfg["ollama_model" if kind == "ollama" else "model"]
        fields["endpoint"] = cfg["ollama_base_url" if kind=="ollama" else "base_url"]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def _work(job_id, body, fingerprint):
    job = _JOBS[job_id]
    stop = job["stop"]

    def notify(label, detail):
        with _GUARD:
            job.update(label=label, detail=detail)

    try:
        if job["kind"] == "generate":
            doc = lecturer.generate(body, stop, notify)
            with _GUARD:
                if stop.is_set():
                    raise ModelError("已停止生成。")
                # Auto OCR may have enriched a page since start(); keep both fingerprints.
                initial_fp = fingerprint
                final_fp = initial_fp
                try:
                    final_fp = _signature(body)
                except materials.MaterialError:
                    pass
                result = {"id": save(doc, final_fp, extra_fingerprints=(initial_fp,), count_request=True)}
                job.update(status="ready", result=result)
        else:
            result = lecturer.followup(lesson(body["id"]), body, stop, notify)
            with _GUARD:
                if stop.is_set():
                    raise ModelError("已停止生成。")
                store.bump_counter("classroom_calls", 1)
                job.update(status="ready", result=result)
    except (ModelError, materials.MaterialError) as e:
        with _GUARD:
            job.update(status="stopped" if stop.is_set() else "failed", error=str(e))
    except (ValueError, KeyError, IndexError, TypeError):
        with _GUARD:
            job.update(status="failed", error="请求内容无效，请核对课堂位置、材料、页码和模型设置。")
    except Exception:
        with _GUARD:
            job.update(status="failed", error="这次处理未完成。请检查材料和本机模型，或换用更小的文件。")
    finally:
        job["finished"] = time.monotonic()


def start(body):
    kind = body.get("kind", "generate")
    if kind not in ("generate", "ask", "retell"):
        raise ValueError("无效的生成请求。")
    key = uuid.uuid4().hex
    signature = _signature(body) if kind == "generate" else ""
    with _GUARD:
        now = time.monotonic()
        for job_id, job in list(_JOBS.items()):
            if job.get("finished") and now - job["finished"] > 900:
                _JOBS.pop(job_id)
            elif job["status"] == "running":
                if (job["kind"] in ("ask", "retell")
                        and now - job.get("last_poll", job.get("started_mono", now)) > _FOLLOWUP_STALE_SECONDS):
                    job["stop"].set()
                    job.update(label="正在停止", detail="连接已断开，已自动停止。")
                    continue
                if job["stop"].is_set():
                    raise ValueError("上个任务正在停止，请稍后重试。")
                if signature and job["signature"] == signature:
                    return {"job": job_id}
                raise ValueError("正在准备另一项请求，请等它完成，或先停止。")
        if kind == "generate" and not body.get("force"):
            with store._conn() as c:
                row = c.execute(
                    """SELECT id FROM classrooms
                       WHERE fingerprint=? OR id IN (SELECT lesson FROM classroom_fingerprints WHERE fingerprint=?)
                       ORDER BY created DESC LIMIT 1""",
                    (signature, signature)).fetchone()
            if row:
                return {"existing": row["id"]}
        _JOBS[key] = {"kind": kind, "status": "running", "stop": threading.Event(), "signature": signature,
                      "label": "整理课堂材料", "detail": "在本机检查内容和范围", "started": time.time(),
                      "started_mono": now, "last_poll": now}
        worker = threading.Thread(target=_work, args=(key, body, signature), daemon=True)
        _JOBS[key]["worker"] = worker
        worker.start()
    return {"job": key}


def job_status(key, cancel=False):
    with _GUARD:
        job = _JOBS.get(key)
        if not job:
            raise ValueError("任务已过期。已生成的课可以从「我的课堂」打开。")
        if cancel and job["status"] == "running":
            job["stop"].set()
            job.update(label="正在停止", detail="已经发送的请求可能计入订阅用量。")
        elif not cancel and job["status"] == "running":
            job["last_poll"] = time.monotonic()
        return {k: v for k, v in job.items() if k in ("label", "detail", "status", "result", "error", "kind", "started")}


def stop_all(wait=0):
    workers = []
    with _GUARD:
        for job in _JOBS.values():
            if job["status"] == "running":
                job["stop"].set()
            if job.get("worker") is not None:
                workers.append(job["worker"])
    if wait:
        deadline = time.monotonic() + wait
        for w in workers:
            w.join(max(0, deadline - time.monotonic()))


def handle_get(route, q):
    if route == "":
        return catalogue()
    if route == "/lesson":
        return lesson(q.get("id"))
    if route == "/job":
        return job_status(q.get("id"))
    if route == "/gateway":
        import gateway
        return {"models":gateway.models()}
    if route == "/limits":
        return connections.limits(q.get("refresh") == "1")
    if route == "/connection":
        return connections.read()
    if route == "/review":
        return reviews()
    if route == "/page":
        return materials.preview(q.get("id"), int(q.get("n", 1)))
    raise ValueError("无效的课堂操作。")


def _auth_draft(body):
    """Hold only transient form data while the user leaves to authenticate."""
    now = time.monotonic()
    with _GUARD:
        for key, (when, _) in list(_AUTH_DRAFTS.items()):
            if now - when > 900:
                del _AUTH_DRAFTS[key]
        action = body.get("action")
        key = str(body.get("id",""))
        if action=="restore":
            pair=_AUTH_DRAFTS.get(key)
            if not pair:
                return {}
            result = dict(pair[1])
            result["files"]=[]
            for ref, span in result.pop("refs"):
                try:
                    result["files"].append({**materials.get(ref).summary(),"range":span})
                except materials.MaterialError:
                    result["missing"]=True
            return result
        if action=="clear":
            _AUTH_DRAFTS.pop(key,None)
            return {}
        if action!="hold":
            raise ValueError("无效操作。")
        contents={"topic":str(body.get("topic",""))[:1400],"images":body.get("images") is True}
        for field,choices in (("lang",lecturer.LANGS),("style",lecturer.STYLES),
                              ("size",lecturer.SIZES),("level",lecturer.LEVELS)):
            if body.get(field) in choices:
                contents[field]=body[field]
        contents["refs"]=[(str(f["id"])[:40],str(f.get("range",""))[:1000])
                          for f in body.get("files",[])[:6]]
        while len(_AUTH_DRAFTS)>=12:
            _AUTH_DRAFTS.pop(next(iter(_AUTH_DRAFTS)))
        key=uuid.uuid4().hex
        _AUTH_DRAFTS[key]=(now,contents)
        return {"id":key}


def _require_idle():
    if any(job["status"]=="running" for job in _JOBS.values()):
        raise ValueError("正在生成课堂或回答问题，请先停止再切换模型。")


def change_settings(body):
    with _GUARD:
        _require_idle()
        config.save_config(body)
        connections.clear()
        return config.public_config()


def handle_post(route, body):
    if route == "/auth-draft":
        return _auth_draft(body)
    if route == "/connect":
        action=body.get("action")
        with _GUARD:
            if action=="disconnect":
                stop_all()
            elif action=="authorize":
                _require_idle()
            return connections.change(action,body)
    if route == "/start":
        with _GUARD:
            lecturer.select_model(body)
            return start(body)
    if route == "/cancel":
        return job_status(body["id"], True)
    if route == "/progress":
        return progress(body)
    if route == "/answer":
        return answer(body)
    if route == "/course":
        return materials.legacy(body["id"])
    if route == "/ocr":
        return materials.preview(body["id"], int(body["n"]), True)
    if route == "/settings":
        return change_settings(body)
    if route == "/delete":
        if body.get("confirm") is not True:
            raise ValueError("请先确认删除。")
        with _REVIEW, store._conn() as c:
            c.execute("DELETE FROM classroom_fingerprints WHERE lesson=?", (body["id"],))
            c.execute("DELETE FROM classroom_checks WHERE lesson=?", (body["id"],))
            c.execute("DELETE FROM classrooms WHERE id=?", (body["id"],))
        return {"ok": True}
    raise ValueError("无效的课堂操作。")
