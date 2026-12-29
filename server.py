"""OpenTutor loopback app and integrated classic tutor."""
import json
import os
import sys
import uuid
import secrets
import connections
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import config
import curriculum
import documents
import game
import guide
import importer
import memory
import model_provider
import paths
import quota
import teaching
import store
import studio
import materials
import narration
import subscription
import mimetypes
from pathlib import Path
import tutor

_SESSION = secrets.token_urlsafe(32)
STATIC = paths.static_dir()
HOST = "127.0.0.1"
PORT = int(os.environ.get("OPEN_TUTOR_PORT", "8766"))


def provider():
    return model_provider.create_provider(config.get_config())


def ok(handler, data, code=200):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 静默日志，避免泄露查询内容

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        super().end_headers()

    def do_OPTIONS(self):
        ok(self, {"error": "仅接受本机窗口请求。"}, 403)

    def _guard(self, fn):
        port = self.server.server_address[1]
        valid = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin", "http://" + host)
        site = self.headers.get("Sec-Fetch-Site", "none")
        if (host not in valid or origin != "http://" + host or
                (site not in ("same-origin", "none") and urlparse(self.path).path.startswith("/api/"))):
            return ok(self, {"error": "请通过 OpenTutor 窗口访问。"}, 403)
        if self.command == "POST":
            token=self.headers.get("X-OpenTutor-Session","")
            if not token.isascii() or not secrets.compare_digest(token,_SESSION):
                return ok(self, {"error":"应用已重新启动，请刷新窗口后再操作。"}, 403)
            path=urlparse(self.path).path
            if path.startswith("/api/") and not path.startswith("/api/studio/"):
                if self.headers.get("X-OpenTutor-Revision","")!=config.get_config()["revision"]:
                    return ok(self, {"error":"模型已切换，请刷新页面后继续。"},409)
        try:
            fn()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except subscription.ModelError as e:
            return ok(self, {"error": str(e)}, 502)
        except materials.MaterialError as e:
            return ok(self, {"error": str(e)}, 400)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as e:
            note = str(e) if type(e) == ValueError and str(e) and str(e)[0] > "\u3000" else "请求参数无效，请核对输入。"
            return ok(self, {"error": note}, 400)
        except Exception:
            return ok(self, {"error": "本机处理失败，请检查输入或重启课堂。"}, 500)

    def do_GET(self):
        self._guard(self._get)

    def do_POST(self):
        self._guard(self._post)

    def _body(self, binary=False):
        if self.headers.get_content_type() != ("application/octet-stream" if binary else "application/json"):
            raise ValueError("数据格式不支持。")
        length = int(self.headers.get("Content-Length", "0"))
        limit = 512 * 1024 if self.path.startswith("/api/studio/") else 88 * 1024 * 1024
        if not 0 < length <= (materials.MAX_BYTES if binary else limit):
            raise ValueError("数据为空或文件过大。")
        data = self.rfile.read(length)
        if binary:
            return data
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise ValueError("数据格式不支持。")
        return payload

    def _get(self):
        parsed = urlparse(self.path)
        path, q = parsed.path, parse_qs(parsed.query)
        if path == "/api/studio/voices":
            return ok(self, {"voices": narration.voices()})
        if path == "/classic":
            return self._static("classic.html")
        if path == "/api/studio" or path.startswith("/api/studio/"):
            return ok(self, studio.handle_get(path[11:], {k: v[0] for k, v in q.items()}))
        if path == "/" or path == "/index.html":
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if path == "/api/meta":
            return ok(self, {
                "subjects": curriculum.SUBJECTS,
                "exams": curriculum.EXAMS,
                "config": config.public_config(),
                "progress": {
                    "messages": int(store.get_progress("messages", "0")),
                    "questions": int(store.get_progress("questions", "0")),
                    "streak": int(store.get_progress("streak", "0")),
                },
                "game": game.state(),
                "quota": quota.state(),
                "stages": teaching.stage_meta(),
            })
        if path == "/api/game":
            return ok(self, game.state())
        if path == "/api/quota":
            return ok(self, quota.state())
        if path == "/api/academy":
            # 科目 → 课程树，附每门课的文稿数与最近文稿；课程按 sort_order 升序（第1课→第N课）
            subjects = {}
            progress = store.all_guide_progress()
            for c in sorted(store.list_courses(), key=lambda x: (x["subject"] or "", x.get("sort_order") or 0)):
                key = c["subject"] or "未分科"
                docs = store.list_documents(c["id"])
                try:
                    prog = json.loads(progress.get(c["id"]) or "{}")
                except ValueError:
                    prog = {}
                cat = importer.category_info(c.get("category"))
                subjects.setdefault(key, []).append({
                    "id": c["id"], "title": c["title"], "session_id": c["session_id"],
                    "created_at": c["created_at"], "sort_order": c.get("sort_order", 0),
                    "week": c.get("week"), "category": c.get("category") or "",
                    "category_zh": cat["zh"], "category_key": cat["key"],
                    "has_file": bool(c.get("file_path")),
                    "progress": {"done": len(prog.get("done") or []), "total": prog.get("total", 0),
                                 "current": prog.get("current", 0)},
                    "doc_count": len(docs),
                    "docs": [{"id": d["id"], "filename": d["filename"], "chars": d["chars"]} for d in docs]})
            return ok(self, {"subjects": [{"name": k, "courses": v} for k, v in subjects.items()]})
        if path == "/api/course":
            cid = q.get("id", [""])[0]
            course = store.get_course(cid)
            if not course:
                return ok(self, {"error": "课程不存在"}, 404)
            course = dict(course)
            course["has_file"] = bool(course.get("file_path")) and os.path.isfile(course.get("file_path") or "")
            course["category_zh"] = importer.category_info(course.get("category"))["zh"]
            course.pop("file_path", None)  # 不把本机绝对路径给前端
            # 同科目上一课 / 下一课，带学完一课可以直接续上
            sibs = store.list_courses(course["subject"])
            ids = [s["id"] for s in sibs]
            i = ids.index(cid) if cid in ids else -1
            course["prev_id"] = ids[i - 1] if i > 0 else ""
            course["next_id"] = ids[i + 1] if 0 <= i < len(ids) - 1 else ""
            return ok(self, {"course": course, "documents": store.list_documents(cid),
                             "messages": store.get_messages(course["session_id"]) if course["session_id"] else []})
        if path == "/api/guide":
            cid = q.get("id", [""])[0]
            if not store.get_course(cid):
                return ok(self, {"error": "课程不存在"}, 404)
            secs = guide.outline(cid)
            g = store.get_guide(cid)
            return ok(self, {"sections": guide.public_outline(secs),
                             "overview": json.loads(g["overview"]) if g and g.get("overview") else None,
                             "progress": guide.get_progress(cid),
                             "offline": getattr(provider(), "kind", "offline") == "offline"})
        if path == "/api/import/status":
            return ok(self, importer.job_status(q.get("job", [""])[0]))
        if path == "/api/pet":
            cue = q.get("cue", ["idle"])[0]
            seed = int(q.get("seed", ["0"])[0] or 0)
            return ok(self, {"text": teaching.pet_say(cue, seed)})
        if path == "/api/sessions":
            return ok(self, store.list_sessions())
        if path == "/api/messages":
            return ok(self, store.get_messages(q.get("sid", [""])[0]))
        if path == "/api/artifacts":
            return ok(self, store.list_artifacts(q.get("sid", [""])[0] or None))
        if path == "/api/cards":
            return ok(self, store.list_cards(only_due=q.get("due", ["0"])[0] == "1"))
        return ok(self, {"error": "not found"}, 404)

    def _post(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/studio/source":
            name = parse_qs(parsed.query).get("name", [""])[0]
            return ok(self, materials.load(name, self._body(True)))
        b = self._body()
        if path == "/api/studio/speak":
            audio = narration.render(b)
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(audio)))
            self.end_headers()
            self.wfile.write(audio)
            return
        if path.startswith("/api/studio/"):
            return ok(self, studio.handle_post(path[11:], b))

        if path == "/api/config":
            studio.change_settings(b)
            return ok(self, {"config": config.public_config(), "ok": True, "note": "设置已保存。"})

        if path == "/api/test-model":
            result, note = model_provider.test_provider(config.get_config())
            return ok(self, {"ok": result, "note": note})

        if path == "/api/session/new":
            sid = "s-" + uuid.uuid4().hex[:10]
            store.create_session("导学 " + store._now(), b.get("subject", ""), sid)
            return ok(self, {"sid": sid})

        if path == "/api/session/delete":
            store.delete_session(b.get("sid", ""))
            return ok(self, {"ok": True})

        if path == "/api/chat":
            sid = b.get("sid", "")
            question = b.get("question", "").strip()
            if not sid or not question:
                return ok(self, {"error": "缺少 sid 或 question"}, 400)
            hist = store.get_messages(sid)
            subject = b.get("subject", "")
            reply = tutor.tutor_reply(provider(), hist, question, subject)
            store.add_message(sid, "user", question)
            store.add_message(sid, "assistant", reply)
            store.bump_counter("messages", 2)
            store.bump_counter("questions", 1)
            # 白板分步
            steps = tutor.parse_board(tutor.board_steps(provider(), reply, question))
            return ok(self, {"reply": reply, "steps": steps})

        if path == "/api/board":
            answer = b.get("answer", "")
            question = b.get("question", "")
            steps = tutor.parse_board(tutor.board_steps(provider(), answer, question))
            return ok(self, {"steps": steps})

        if path == "/api/artifact":
            sid = b.get("sid", "")
            kind = b.get("kind", "notes")
            hist = store.get_messages(sid)
            content = tutor.make_artifact(provider(), kind, hist)
            title = {"notes": "学习笔记", "solution": "解题过程", "flashcards": "抽认卡"}.get(kind, kind)
            version = store.add_artifact(sid, kind, title, content)
            if kind == "flashcards":
                for c in tutor.parse_flashcards(content):
                    store.add_card(c["question"], c["answer"], b.get("subject", ""))
            return ok(self, {"content": content, "version": version})

        if path == "/api/card/new":
            cid = store.add_card(b.get("question", ""), b.get("answer", ""), b.get("subject", ""))
            return ok(self, {"id": cid})

        if path == "/api/card/review":
            card_id = int(b.get("id", 0))
            quality = int(b.get("quality", 3))
            cards = {c["id"]: c for c in store.list_cards()}
            card = cards.get(card_id)
            if not card:
                return ok(self, {"error": "卡片不存在"}, 404)
            reps, interval = memory.next_schedule(card["reps"], quality)
            due = memory.due_date(interval)
            store.review_card(card_id, quality, reps, interval, due)
            return ok(self, {"reps": reps, "interval": interval, "due_at": due})

        if path == "/api/card/delete":
            store.delete_card(int(b.get("id", 0)))
            return ok(self, {"ok": True})

        if path == "/api/question/bank":
            code = b.get("code", "MATH")
            return ok(self, curriculum.SAMPLE_QUESTIONS.get(code, []))

        if path == "/api/streak":
            v = store.bump_counter("streak", 1)
            return ok(self, {"streak": v})

        # ---- 科目 / 课程 / 文稿 ----
        if path == "/api/course/new":
            import uuid as _uuid
            cid = "c-" + _uuid.uuid4().hex[:10]
            subject = b.get("subject", "").strip() or "未分科"
            title = b.get("title", "").strip() or "新课程"
            store.create_course(cid, subject, title)
            return ok(self, {"id": cid, "subject": subject, "title": title})

        if path == "/api/course/delete":
            importer.delete_file_copy(store.get_course(b.get("id", "")))
            store.delete_course(b.get("id", ""))
            return ok(self, {"ok": True})

        if path == "/api/subject/delete":
            for c in store.list_courses(b.get("subject", "")):
                importer.delete_file_copy(c)
                store.delete_course(c["id"])
            return ok(self, {"ok": True})

        # ---- 双语导读 / 带学 ----
        if path == "/api/guide/overview":
            data = guide.overview(provider(), b.get("course_id", ""), force=bool(b.get("force")))
            return ok(self, data, 200 if not data.get("error") else 502)
        if path == "/api/guide/section":
            cid = b.get("course_id", "")
            idx = int(b.get("idx", 0) or 0)
            p = provider()
            data = guide.section(p, cid, idx, force=bool(b.get("force")))
            if not data.get("error"):
                guide.save_progress(cid, current=idx, total=data["total"])
            return ok(self, data, 200 if not data.get("error") else 502)
        if path == "/api/guide/progress":
            cid = b.get("course_id", "")
            correct = b.get("correct")
            prog = guide.save_progress(cid, current=b.get("current"), done_idx=b.get("done"),
                                       total=b.get("total"), correct=correct)
            if b.get("done") is not None:
                game.award("board")
                game.bump_goal("board", 1)
            if correct:
                game.award("ask")
            return ok(self, {"progress": prog, "game": game.state()})
        if path == "/api/guide/cards":
            cid = b.get("course_id", "")
            course = store.get_course(cid)
            if not course:
                return ok(self, {"error": "课程不存在"}, 404)
            have = {(c["question"] or "").strip().lower() for c in store.list_cards()}
            added = 0
            for t in guide.collect_terms(cid):
                qtext = t["en"].strip()
                if qtext.lower() in have:
                    continue
                store.add_card(qtext, "%s — %s" % (t["zh"], t.get("note", "")) if t.get("note") else t["zh"],
                               course["subject"])
                have.add(qtext.lower())
                added += 1
            return ok(self, {"added": added})
        if path == "/api/guide/ask":
            cid = b.get("course_id", "")
            course = store.get_course(cid)
            question = (b.get("question") or "").strip()
            if not course or not question:
                return ok(self, {"error": "缺少课程或问题"}, 400)
            p = provider()
            if getattr(p, "kind", "offline") == "openai" and not quota.can_use(1):
                return ok(self, {"error": "本地 API 额度已用完，请到设置里调整或重置"}, 402)
            secs = guide.outline(cid)
            idx = int(b.get("idx", 0) or 0)
            sec = secs[idx] if 0 <= idx < len(secs) else {"text": store.get_course_documents_text(cid), "title": ""}
            sid = course["session_id"]
            if not sid:
                sid = "cs-" + uuid.uuid4().hex[:10]
                store.update_course_session(cid, sid)
            hist = store.get_messages(sid)
            reply = p.chat(guide.ask_messages(course, sec["text"], sec["title"], hist, question))
            quota.charge_for_provider(p, getattr(p, "last_usage", None))
            store.add_message(sid, "user", question)
            store.add_message(sid, "assistant", reply)
            store.bump_counter("messages", 2)
            store.bump_counter("questions", 1)
            game.award("ask")
            return ok(self, {"reply": reply, "game": game.state()})

        if path == "/api/course/import":
            # 文件夹批量导入：每篇文档 → 一门课，标题「第N课 · XXX」，按 N 升序展示
            result = importer.import_folder(b.get("files") or [], (b.get("subject") or "").strip())
            return ok(self, result, 200 if result.get("ok") else 400)

        if path == "/api/document/upload":
            cid = b.get("course_id", "")
            name = b.get("filename", "")
            if not store.get_course(cid):
                return ok(self, {"error": "课程不存在"}, 404)
            text, note = documents.parse_upload(name, b.get("content_b64", ""))
            if not text:
                return ok(self, {"error": note or "解析失败"}, 400)
            doc_id = store.add_document(cid, name, text, len(text))
            return ok(self, {"id": doc_id, "chars": len(text), "note": note})

        if path == "/api/document/delete":
            doc_id = int(b.get("id", 0))
            store.delete_document(doc_id)
            return ok(self, {"ok": True})

        # ---- 本地订阅额度 ----
        if path == "/api/quota/config":
            return ok(self, quota.configure(
                name=b.get("name"), total=b.get("total"), unit=b.get("unit"), note=b.get("note")))
        if path == "/api/quota/reset":
            return ok(self, quota.reset_used())

        # ---- 课程导学：注入该课文稿 + 按额度扣减 ----
        if path == "/api/course/chat":
            cid = b.get("course_id", "")
            course = store.get_course(cid)
            if not course:
                return ok(self, {"error": "课程不存在"}, 404)
            question = b.get("question", "").strip()
            if not question:
                return ok(self, {"error": "缺少问题"}, 400)
            p = provider()
            # 只有自己填 key 的 API 才受本地账本额度限制；订阅/离线/本地不拦
            if getattr(p, "kind", "offline") == "openai" and not quota.can_use(1):
                return ok(self, {"error": "本地 API 额度已用完，请到设置里调整或重置", "quota": quota.state()}, 402)
            sid = course["session_id"]
            if not sid:
                import uuid as _uuid
                sid = "cs-" + _uuid.uuid4().hex[:10]
                store.update_course_session(cid, sid)
            hist = store.get_messages(sid)
            subject = course["subject"]
            ctx = store.get_course_documents_text(cid)
            msgs = [{"role": "system", "content": teaching.stage_system(b.get("stage", "hint"))}]
            if subject:
                msgs.append({"role": "system", "content": "当前课程：%s（%s）" % (course["title"], subject)})
            if ctx:
                msgs.append({"role": "system", "content":
                    "以下是本课讲义，回答时优先依据它；讲义没覆盖的再结合常识，并说明是补充：\n" + ctx})
            for item in hist:
                if item.get("role") in ("user", "assistant"):
                    msgs.append({"role": item["role"], "content": item.get("content", "")})
            msgs.append({"role": "user", "content": question})
            reply = p.chat(msgs)
            charged, charge_amount, qstate = quota.charge_for_provider(p, getattr(p, "last_usage", None))
            store.add_message(sid, "user", question)
            store.add_message(sid, "assistant", reply)
            store.bump_counter("messages", 2)
            store.bump_counter("questions", 1)
            game.award("ask")
            return ok(self, {"reply": reply, "quota": qstate, "charged": charged,
                             "games": game.state()})

        # ---- 经典课堂 ----
        if path == "/api/stage/chat":
            # 四阶段引导：把该阶段的系统提示注入导学请求
            sid = b.get("sid", "")
            question = b.get("question", "").strip()
            stage = b.get("stage", "hint")
            if not sid or not question:
                return ok(self, {"error": "缺少 sid 或 question"}, 400)
            hist = store.get_messages(sid)
            subject = b.get("subject", "")
            system = teaching.stage_system(stage)
            msgs = [{"role": "system", "content": system}]
            if subject:
                msgs.append({"role": "system", "content": "当前学科：%s" % subject})
            for item in hist:
                if item.get("role") in ("user", "assistant"):
                    msgs.append({"role": item["role"], "content": item.get("content", "")})
            msgs.append({"role": "user", "content": question})
            reply = provider().chat(msgs)
            store.add_message(sid, "user", question)
            store.add_message(sid, "assistant", reply)
            store.bump_counter("messages", 2)
            store.bump_counter("questions", 1)
            pts, unlocked = game.award("ask")
            game.bump_goal("questions", 1)
            return ok(self, {"reply": reply, "stage": stage, "cue": stage,
                             "points": pts, "unlocked": unlocked,
                             "game": game.state()})

        if path == "/api/live/timeline":
            steps = b.get("steps")
            if not isinstance(steps, list) or not steps:
                question = b.get("question", "")
                answer = b.get("answer", "")
                steps = tutor.parse_board(tutor.board_steps(provider(), answer, question))
            tl = teaching.board_timeline(steps)
            store.bump_counter("board_reads", 1)
            game.bump_goal("board", 1)
            game.award("board")
            return ok(self, tl)

        if path == "/api/plan":
            exam = b.get("exam", "SAT")
            target = b.get("target", "")
            days = int(b.get("days", 7) or 7)
            weak = teaching.parse_weak_points(b.get("weak", ""))
            plan = teaching.build_plan(exam, target, days, weak)
            game.award("plan")
            return ok(self, plan)

        if path == "/api/game/checkin":
            return ok(self, game.checkin())

        if path == "/api/game/skin":
            return ok(self, game.set_skin(b.get("skin", "classic")))

        if path == "/api/game/bump":
            action = b.get("action", "")
            pts, unlocked = game.award(action, b.get("amount"))
            return ok(self, {"points": pts, "unlocked": unlocked, "game": game.state()})

        return ok(self, {"error": "not found"}, 404)

    def _static(self, name):
        root = Path(STATIC).resolve()
        full = (root / name).resolve()
        if not full.is_relative_to(root) or not full.is_file() or full.suffix.lower() not in {
                ".html", ".js", ".css", ".svg", ".json", ".txt", ".png", ".woff2", ".ico"}:
            return ok(self, {"error":"not found"}, 404)
        data = full.read_bytes()
        if name in ("index.html","classic.html"):
            data = data.replace(b"__OT_SESSION__",_SESSION.encode("ascii"))
        self.send_response(200)
        ctype = {".js": "application/javascript", ".css": "text/css", ".svg":"image/svg+xml"}.get(
            full.suffix, mimetypes.guess_type(str(full))[0] or "application/octet-stream")
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if not ctype.startswith("image/") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def pick_server(start_port):
    """端口被占用时自动往后找一个可用端口，最多试 20 个。"""
    last = None
    for p in range(start_port, start_port + 20):
        try:
            srv = ThreadingHTTPServer((HOST, p), Handler)
            return srv, srv.server_address[1]
        except OSError as e:
            last = e
    raise SystemExit("端口 %d-%d 都被占用，请设 OPEN_TUTOR_PORT 指定其它端口。" %
                     (start_port, start_port + 19))


def main():
    store.init()
    studio.init()
    srv, port = pick_server(PORT)
    url = "http://%s:%d/" % (HOST if HOST != "0.0.0.0" else "127.0.0.1", port)
    print("OpenTutor running at " + url, flush=True)
    print("Provider:", config.get_config()["provider"], flush=True)
    if port != PORT:
        print("端口 %d 被占用，已自动改用 %d。" % (PORT, port), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        connections.clear()
        subscription.shutdown()
        studio.stop_all(wait=12)
        srv.server_close()


if __name__ == "__main__":
    main()
