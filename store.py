"""SQLite 持久化：会话、消息、学习产物版本、复习卡、进度。"""
import os
import sqlite3
import threading
import itertools
from contextlib import closing, contextmanager
from datetime import datetime

import paths

DB_PATH = os.path.join(paths.data_dir(), "tutor.db")
# Legacy conversations and materials remain readable. New originals never enter SQLite.
_SESSION_LOCK = threading.RLock()
_MESSAGES = {}
_DOCUMENTS = {}
_REPLACED = set()
_NEXT_DOC = itertools.count(-1, -1)


@contextmanager
def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with closing(sqlite3.connect(DB_PATH, timeout=15)) as c, c:
        c.row_factory = sqlite3.Row
        yield c


def init():
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY, title TEXT, subject TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT,
            content TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS artifacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, kind TEXT,
            title TEXT, content TEXT, version INTEGER, created_at TEXT);
        CREATE TABLE IF NOT EXISTS cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT, answer TEXT,
            subject TEXT, reps INTEGER DEFAULT 0, interval INTEGER DEFAULT 0,
            due_at TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS progress (
            key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS courses (
            id TEXT PRIMARY KEY, subject TEXT, title TEXT,
            session_id TEXT, created_at TEXT, sort_order INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT, course_id TEXT,
            filename TEXT, content TEXT, size INTEGER, created_at TEXT);
        CREATE TABLE IF NOT EXISTS guides (
            course_id TEXT PRIMARY KEY, overview TEXT, progress TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS guide_sections (
            course_id TEXT, idx INTEGER, content TEXT, created_at TEXT,
            PRIMARY KEY (course_id, idx));
        """)
        # 旧库兼容：courses 表逐列补齐（sort_order / 导入来源 / 周次 / 类别 / 原文件路径）
        cols = [r["name"] for r in c.execute("PRAGMA table_info(courses)")]
        for col, decl in (("sort_order", "INTEGER DEFAULT 0"), ("source", "TEXT DEFAULT ''"),
                          ("week", "INTEGER"), ("category", "TEXT DEFAULT ''"),
                          ("file_path", "TEXT DEFAULT ''")):
            if col not in cols:
                c.execute("ALTER TABLE courses ADD COLUMN %s %s" % (col, decl))


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---- sessions ----
def create_session(title, subject, sid):
    with _conn() as c:
        c.execute("INSERT INTO sessions VALUES (?,?,?,?)", (sid, title, subject, _now()))
    return sid


def list_sessions():
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM sessions ORDER BY created_at DESC")]


def delete_session(sid):
    with _SESSION_LOCK:
        _MESSAGES.pop(sid, None)
    with _conn() as c:
        c.execute("DELETE FROM sessions WHERE id=?", (sid,))
        for t in ("messages", "artifacts"):
            c.execute("DELETE FROM %s WHERE session_id=?" % t, (sid,))


def add_message(sid, role, content):
    with _SESSION_LOCK:
        history = _MESSAGES.setdefault(sid, [])
        history.append({"role": role, "content": content, "created_at": _now()})
        del history[:-140]


def get_messages(sid):
    with _conn() as c:
        history = [dict(r) for r in c.execute(
            "SELECT role,content,created_at FROM messages WHERE session_id=? ORDER BY id", (sid,))]
    with _SESSION_LOCK:
        return history + list(_MESSAGES.get(sid, []))


# ---- artifacts ----
def add_artifact(sid, kind, title, content):
    with _conn() as c:
        row = c.execute("SELECT MAX(version) v FROM artifacts WHERE session_id=? AND title=?",
                        (sid, title)).fetchone()
        version = (row["v"] or 0) + 1
        c.execute("INSERT INTO artifacts(session_id,kind,title,content,version,created_at) VALUES (?,?,?,?,?,?)",
                  (sid, kind, title, content, version, _now()))
        return version


def list_artifacts(sid=None):
    with _conn() as c:
        if sid:
            return [dict(r) for r in c.execute(
                "SELECT * FROM artifacts WHERE session_id=? ORDER BY id DESC", (sid,))]
        return [dict(r) for r in c.execute("SELECT * FROM artifacts ORDER BY id DESC")]


# ---- review cards ----
def add_card(question, answer, subject):
    with _conn() as c:
        cur = c.execute("INSERT INTO cards(question,answer,subject,due_at,created_at) VALUES (?,?,?,?,?)",
                        (question, answer, subject, _now(), _now()))
        return cur.lastrowid


def list_cards(only_due=False):
    from memory import is_due
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM cards ORDER BY id")]
    if only_due:
        rows = [r for r in rows if is_due(r.get("due_at"))]
    return rows


def review_card(cid, quality, reps, interval, due_at):
    with _conn() as c:
        c.execute("UPDATE cards SET reps=?, interval=?, due_at=? WHERE id=?",
                  (reps, interval, due_at, cid))


def delete_card(cid):
    with _conn() as c:
        c.execute("DELETE FROM cards WHERE id=?", (cid,))


# ---- progress ----
def get_progress(key, default=None):
    with _conn() as c:
        row = c.execute("SELECT value FROM progress WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def set_progress(key, value):
    with _conn() as c:
        c.execute("INSERT INTO progress(key,value) VALUES (?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def bump_counter(key, amount=1):
    with _conn() as c:
        c.execute("INSERT INTO progress(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+?", (key,str(amount),amount))
        return int(c.execute("SELECT value FROM progress WHERE key=?", (key,)).fetchone()[0])


# ---- courses（科目下的课程）----
def create_course(cid, subject, title, session_id="", sort_order=None):
    """建课。sort_order 为 None 时取该科目当前最大值 +1，保证「按创建顺序从前往后」而不是倒序。"""
    with _conn() as c:
        if sort_order is None:
            row = c.execute("SELECT MAX(sort_order) m FROM courses WHERE subject=?", (subject,)).fetchone()
            sort_order = (row["m"] or 0) + 1
        c.execute("INSERT INTO courses(id,subject,title,session_id,created_at,sort_order) "
                  "VALUES (?,?,?,?,?,?)", (cid, subject, title, session_id, _now(), int(sort_order)))
    return cid


def list_courses(subject=None):
    """按 sort_order 升序（第1课→第2课…），同序时按创建时间升序兜底。"""
    with _conn() as c:
        if subject:
            rows = c.execute("SELECT * FROM courses WHERE subject=? "
                             "ORDER BY sort_order ASC, created_at ASC", (subject,))
        else:
            rows = c.execute("SELECT * FROM courses ORDER BY sort_order ASC, created_at ASC")
        return [dict(r) for r in rows]


def get_course(cid):
    with _conn() as c:
        row = c.execute("SELECT * FROM courses WHERE id=?", (cid,)).fetchone()
        return dict(row) if row else None


def update_course_session(cid, session_id):
    with _conn() as c:
        c.execute("UPDATE courses SET session_id=? WHERE id=?", (session_id, cid))


def update_course(cid, **fields):
    """更新课程任意列（只允许白名单列）。"""
    allowed = ("subject", "title", "sort_order", "source", "week", "category", "file_path")
    sets = [(k, v) for k, v in fields.items() if k in allowed]
    if not sets:
        return
    with _conn() as c:
        c.execute("UPDATE courses SET %s WHERE id=?" % ", ".join("%s=?" % k for k, _ in sets),
                  [v for _, v in sets] + [cid])


def find_course_by_source(subject, source):
    with _conn() as c:
        row = c.execute("SELECT * FROM courses WHERE subject=? AND source=? AND source!=''",
                        (subject, source)).fetchone()
        return dict(row) if row else None


def replace_documents(course_id, filename, content):
    # A new upload overrides old material only while the application is open.
    with _SESSION_LOCK:
        _drop_documents(course_id)
        _REPLACED.add(course_id)
        clear_guide(course_id)
        return add_document(course_id, filename, content, len(content))


def _drop_documents(cid):
    for key, doc in list(_DOCUMENTS.items()):
        if doc["course_id"] == cid:
            del _DOCUMENTS[key]
    _REPLACED.discard(cid)


def delete_course(cid):
    with _SESSION_LOCK:
        _drop_documents(cid)
        current = get_course(cid)
        if current:
            _MESSAGES.pop(current["session_id"], None)
    with _conn() as c:
        c.execute("DELETE FROM documents WHERE course_id=?", (cid,))
        c.execute("DELETE FROM guides WHERE course_id=?", (cid,))
        c.execute("DELETE FROM guide_sections WHERE course_id=?", (cid,))
        c.execute("DELETE FROM courses WHERE id=?", (cid,))


# ---- guides（双语导读缓存与带学进度）----
def get_guide(cid):
    with _conn() as c:
        row = c.execute("SELECT * FROM guides WHERE course_id=?", (cid,)).fetchone()
        return dict(row) if row else None


def save_guide(cid, overview=None, progress=None):
    with _conn() as c:
        c.execute("INSERT OR IGNORE INTO guides(course_id, updated_at) VALUES (?,?)", (cid, _now()))
        if overview is not None:
            c.execute("UPDATE guides SET overview=?, updated_at=? WHERE course_id=?", (overview, _now(), cid))
        if progress is not None:
            c.execute("UPDATE guides SET progress=?, updated_at=? WHERE course_id=?", (progress, _now(), cid))


def all_guide_progress():
    with _conn() as c:
        return {r["course_id"]: r["progress"] for r in
                c.execute("SELECT course_id, progress FROM guides WHERE progress IS NOT NULL")}


def get_guide_section(cid, idx):
    with _conn() as c:
        row = c.execute("SELECT content FROM guide_sections WHERE course_id=? AND idx=?",
                        (cid, idx)).fetchone()
        return row["content"] if row else None


def save_guide_section(cid, idx, content):
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO guide_sections(course_id, idx, content, created_at) "
                  "VALUES (?,?,?,?)", (cid, idx, content, _now()))


def clear_guide(cid):
    with _conn() as c:
        c.execute("DELETE FROM guide_sections WHERE course_id=?", (cid,))
        c.execute("UPDATE guides SET overview=NULL WHERE course_id=?", (cid,))


# ---- documents（课程文稿）----
def add_document(course_id, filename, content, size=0):
    with _SESSION_LOCK:
        doc_id = next(_NEXT_DOC)
        _DOCUMENTS[doc_id] = dict(id=doc_id, course_id=course_id, filename=filename,
                                  content=content, size=size, created_at=_now())
        return doc_id


def delete_document(doc_id):
    if doc_id < 0:
        with _SESSION_LOCK:
            _DOCUMENTS.pop(doc_id, None)
    else:
        with _conn() as c:
            c.execute("DELETE FROM documents WHERE id=?", (doc_id,))


def _course_docs(course_id):
    with _SESSION_LOCK:
        current = [dict(d) for d in _DOCUMENTS.values() if d["course_id"] == course_id]
        if course_id in _REPLACED:
            return current
    with _conn() as c:
        old = c.execute("SELECT * FROM documents WHERE course_id=? ORDER BY id", (course_id,))
        return [dict(r) for r in old] + current


def list_documents(course_id):
    return [{k: doc[k] for k in ("id", "filename", "size", "created_at")} | {
        "chars": len(doc["content"] or "")} for doc in _course_docs(course_id)]


def get_document(doc_id):
    if int(doc_id) < 0:
        with _SESSION_LOCK:
            doc = _DOCUMENTS.get(int(doc_id))
            return dict(doc) if doc else None
    with _conn() as c:
        row = c.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        return dict(row) if row else None


def get_course_raw_text(course_id):
    return "\n\n".join((r["content"] or "") for r in _course_docs(course_id))


def get_course_documents_text(course_id, limit=24000):
    rows = _course_docs(course_id)
    parts, used = [], 0
    for r in rows:
        seg = "【文稿：%s】\n%s" % (r["filename"], r["content"] or "")
        if used + len(seg) > limit:
            seg = seg[:max(0, limit - used)]
            parts.append(seg)
            break
        parts.append(seg)
        used += len(seg)
    return "\n\n".join(parts)
