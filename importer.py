"""文件夹批量导入：把讲义（PPT/PDF/Word/文本）逐个识别成课，按「科目 → 周次/课次」排好。

零第三方依赖（PDF 需 pypdf），只用标准库 + 项目内的 documents / store。

两种入口：
- import_folder(files)：前端 <input webkitdirectory> 读成 base64 分批传来（浏览器拿不到绝对路径）
- start_path_import(path)：桌面版直接按本地路径扫描（不限大小、可看原 PDF），后台线程跑，带进度

识别规则：
- 科目：所选文件夹下第一层「非通用」子文件夹名（课件/slides/产出/Week 3 这类通用名会被跳过）；
  文件都在根目录时用根文件夹名；请求里显式指定科目则全部归到该科目。
- 周次与类别：认 `Week 02 - Lecture - Number Systems`、`W3`、`第3周`、`Lecture 2`、`Lab 1` 等写法。
- 排序：有周次的按 周次 → 类别（讲课在前、作业复习在后）→ 文件名自然序；没周次的按文件名自然序排在后面。
- 去重：同一科目同一来源文件再次导入时，覆盖原课的讲义而不是重复建课（适合每周同步课件后再导一次）。
"""
import os
import re
import threading
import uuid

import documents
import paths
import store

SUPPORTED_EXT = (".txt", ".md", ".markdown", ".json", ".csv",
                 ".html", ".htm", ".xml", ".docx", ".pdf", ".pptx", ".ppt", ".doc")

DEFAULT_SUBJECT = "导入课程"
MAX_FILES = 300          # 单次网页上传请求上限（前端分批）
MAX_PATH_FILES = 2000    # 按路径导入的总上限

# 课件文件夹里常见、但不代表科目的目录名
GENERIC_DIRS = {
    "课件", "讲义", "资料", "课程资料", "教材", "幻灯片", "产出", "输出", "笔记", "作业", "下载",
    "slides", "slide", "lecture", "lectures", "lecture notes", "notes", "materials", "material",
    "course materials", "resources", "ppt", "pptx", "pdf", "docs", "documents", "files",
    "downloads", "output", "outputs", "handouts", "readings", "tutorials", "labs", "lab",
    "assignments", "coursework", "week", "weeks", "modules", "module", "content",
}
_WEEK_DIR = re.compile(r"^(week|wk|w)\s*\d{1,2}$|^第\s*\d{1,2}\s*周$|^(lecture|chapter|topic|unit|module)\s*\d{1,2}$", re.I)

# 类别：(关键词正则, 规范英文, 中文, 排序权重)
CATEGORIES = [
    (r"planner|syllabus|briefing|overview|timetable|outline|introduction to the course|大纲|课程信息", "Course Info", "课程信息", 0),
    (r"lecture|lec\b|slides?|讲课|讲义|课堂", "Lecture", "讲课", 1),
    (r"notes?|summary|blueprint|笔记|总结", "Notes", "笔记", 2),
    (r"reading|textbook|chapter|阅读|教材", "Reading", "阅读", 3),
    (r"case study|example|案例", "Case Study", "案例", 4),
    (r"tutorial|tut\b|exercise|worksheet|辅导|习题|练习", "Tutorial", "辅导", 5),
    (r"lab|practical|workshop|实验|上机", "Lab", "实验", 6),
    (r"coursework|assignment|project|report|rubric|homework|作业|项目", "Coursework", "作业", 7),
    (r"revision|past year|exam|quiz|test|mock|复习|真题|考试|测验", "Revision", "复习", 8),
]

# 开头序号的各种写法：01_ / 01. / 01- / 第1章 / 第一讲 / 第 3 节 / 1） / (1) / 一、
_CN_NUM = "一二三四五六七八九十百零〇两"
_PREFIX_PATTERNS = [
    re.compile(r"^\s*第\s*[0-9%s]+\s*[章节讲课回部篇单元周]\s*[·\-_.、:：\s]*" % _CN_NUM),
    re.compile(r"^\s*[（(]\s*[0-9%s]+\s*[)）]\s*" % _CN_NUM),
    re.compile(r"^\s*[0-9]{1,3}\s*[）)]\s*"),
    re.compile(r"^\s*[0-9]{1,3}\s*[·\-_.、:：]\s*"),
    re.compile(r"^\s*[0-9]{1,3}\s+(?=[^\s])"),
    re.compile(r"^\s*[%s]+\s*[、.．]\s*" % _CN_NUM),
    re.compile(r"^\s*(lesson|chapter|unit|lecture|week)\s*[0-9]{1,3}\s*[·\-_.、:：]?\s*", re.I),
    re.compile(r"^\s*[·\-_.、:：]+\s*"),
]


def is_supported(filename):
    base = os.path.basename(filename or "")
    if base.startswith("~$") or base.startswith("."):
        return False  # Office 临时文件 / 隐藏文件
    return os.path.splitext(base)[1].lower() in SUPPORTED_EXT


def clean_title(filename):
    """文件名 → 干净课程名：去目录、去扩展名、去开头序号。"""
    name = (filename or "").replace("\\", "/").split("/")[-1]
    stem, _ext = os.path.splitext(name)
    title = stem.strip()
    # 序号可能叠两层（如「01_第1讲_函数」），最多剥 3 次
    for _ in range(3):
        before = title
        for pat in _PREFIX_PATTERNS:
            title = pat.sub("", title, count=1)
        title = title.strip(" _·-、:：")
        if title == before:
            break
    return title or stem.strip() or "未命名课程"


def lesson_title(index, filename):
    """第 N 课的展示标题（没有周次信息的文件用）。"""
    return "第%d课 · %s" % (index, clean_title(filename))


def sort_key(path):
    """文件夹内的自然排序：数字段按数值比较，避免 10 排在 2 前面。"""
    parts = re.split(r"(\d+)", (path or "").lower())
    return [(0, int(p)) if p.isdigit() else (1, p) for p in parts if p != ""]


def category_info(raw):
    """原始类别片段（如 'Lecture 1'、'Lab'）→ {key, zh, rank}。"""
    s = (raw or "").strip().lower()
    if s:
        for pat, key, zh, rank in CATEGORIES:
            if re.search(pat, s):
                return {"key": key, "zh": zh, "rank": rank}
    return {"key": "", "zh": "", "rank": 5}


def parse_meta(path):
    """从文件名（及所在目录）里认出周次、类别、主题。

    'Week 02 - Lecture - Number Systems.pptx' → {week:2, category:'Lecture', topic:'Number Systems'}
    'Week 15 (Revision) - Past Year Final Exam 2021-2022.pdf' → {week:15, category:'Revision', ...}
    """
    p = (path or "").replace("\\", "/")
    stem = os.path.splitext(p.split("/")[-1])[0].strip()
    week, cat, topic = None, "", stem

    m = re.match(r"^(?:week|wk)\s*[_\-]?\s*(\d{1,2})\s*(?:\(([^)]*)\))?\s*(?:[-–—_:：.]\s*|\s+)(.*)$", stem, re.I) \
        or re.match(r"^w(\d{1,2})\s*(?:\(([^)]*)\))?\s*[-–—_:：.\s]\s*(.*)$", stem, re.I) \
        or re.match(r"^第\s*(\d{1,2})\s*周\s*(?:\(([^)]*)\))?\s*[-–—_:：.、\s]*(.*)$", stem)
    if m:
        week = int(m.group(1))
        cat = (m.group(2) or "").strip()
        topic = (m.group(3) or "").strip() or stem
    else:
        # 目录名里的周次（如 Week 3/lecture.pdf）
        for d in reversed(p.split("/")[:-1]):
            dm = re.match(r"^(?:week|wk|w)\s*(\d{1,2})$|^第\s*(\d{1,2})\s*周$", d.strip(), re.I)
            if dm:
                week = int(dm.group(1) or dm.group(2))
                break

    # 「Lecture 1 - 主题」「Notes - 主题」：第一段若是类别词就拆出来
    segs = [s.strip() for s in re.split(r"\s+[-–—]\s+", topic) if s.strip()]
    if len(segs) >= 2 and category_info(segs[0])["key"] and len(segs[0]) <= 32:
        if not cat:
            cat = segs[0]
        else:
            cat = cat + " · " + segs[0]
        topic = " - ".join(segs[1:])
    elif not cat:
        info = category_info(topic)
        if info["key"] in ("Course Info", "Revision", "Coursework"):
            cat = info["key"]
    if week is None:
        topic = clean_title(topic + ".x")
    return {"week": week, "category": cat, "topic": topic or stem}


def pretty_subject(name):
    """'CS101 编程基础 (PROGRAMMING BASICS)' → 'CS101 Programming Basics'。"""
    name = (name or "").strip()
    m = re.match(r"^([A-Z]{2,5}\s?\d{3,4}[A-Z]?)\b.*\(([^()]+)\)\s*$", name)
    if m and re.search(r"[A-Za-z]", m.group(2)):
        small = {"of", "and", "to", "in", "for", "the", "a", "an", "on", "with"}
        words = m.group(2).split()
        en = " ".join(w.lower() if (i and w.lower() in small) else w.capitalize() for i, w in enumerate(words))
        return "%s %s" % (m.group(1).replace(" ", ""), en)
    return name


def _subject_of(path, fallback_subject):
    """科目归属：请求指定 > 第一层非通用子文件夹 > 根文件夹名 > 默认。

    path 是相对所选文件夹的路径，第一段为所选文件夹本身（webkitRelativePath 的格式）。
    """
    if fallback_subject:
        return fallback_subject
    p = (path or "").replace("\\", "/").strip("/")
    segs = p.split("/")
    if len(segs) < 2:
        return DEFAULT_SUBJECT
    root, dirs = segs[0], segs[1:-1]
    for d in dirs:
        dl = d.strip().lower()
        if dl in GENERIC_DIRS or _WEEK_DIR.match(dl):
            continue
        return pretty_subject(d.strip())
    return pretty_subject(root.strip()) or DEFAULT_SUBJECT


def _course_key(c):
    """科目内排序键：有周次的在前（周→类别→文件名），无周次的导入课随后，手建课最后保持原序。"""
    if c.get("source"):
        if c.get("week") is not None:
            return (0, c["week"], category_info(c.get("category"))["rank"], sort_key(c["source"]))
        return (1, 0, 0, sort_key(c["source"]))
    return (2, c.get("sort_order") or 0, 0, [])


def renumber(subject):
    """按规则重排一个科目的 sort_order；没有周次的导入课同步刷新「第N课」前缀。"""
    courses = sorted(store.list_courses(subject), key=_course_key)
    for i, c in enumerate(courses, 1):
        fields = {}
        if c.get("sort_order") != i:
            fields["sort_order"] = i
        if c.get("source") and c.get("week") is None and re.match(r"^第\d+课 · ", c.get("title") or ""):
            t = lesson_title(i, c["source"])
            if t != c["title"]:
                fields["title"] = t
        if fields:
            store.update_course(c["id"], **fields)


def _files_dir():
    d = os.path.join(paths.data_dir(), "files")
    os.makedirs(d, exist_ok=True)
    return d


def _add_one(relpath, text, subject_override, file_path="", raw_bytes=None):
    """把一篇已解析的讲义入库（新建或覆盖），返回课程信息。"""
    subj = _subject_of(relpath, subject_override)
    meta = parse_meta(relpath)
    source = relpath.replace("\\", "/")
    filename = source.split("/")[-1]
    existing = store.find_course_by_source(subj, source)
    if meta["week"] is not None:
        title = meta["topic"]
    else:
        title = lesson_title(0, relpath)  # 序号在 renumber 时补正
    if existing:
        cid = existing["id"]
        store.replace_documents(cid, filename, text)
        store.update_course(cid, week=meta["week"], category=meta["category"],
                            title=title if meta["week"] is not None else existing["title"])
        updated = True
    else:
        cid = "c-" + uuid.uuid4().hex[:10]
        store.create_course(cid, subj, title, "", sort_order=9999)
        store.update_course(cid, source=source, week=meta["week"], category=meta["category"])
        store.add_document(cid, filename, text, len(text))
        updated = False
    # Keep only catalogue metadata. The original stays with the learner.
    return {"id": cid, "title": title, "subject": subj, "week": meta["week"],
            "category": meta["category"], "chars": len(text), "source": source, "updated": updated}


def _summary(created, skipped):
    subjects = sorted({c["subject"] for c in created})
    for s in subjects:
        renumber(s)
    # 回填 renumber 后的最终标题
    for c in created:
        cur = store.get_course(c["id"])
        if cur:
            c["title"] = cur["title"]
            c["sort_order"] = cur["sort_order"]
    created.sort(key=lambda c: (c["subject"], c.get("sort_order") or 0))
    return {
        "ok": True,
        "imported": len(created),
        "updated": sum(1 for c in created if c.get("updated")),
        "skipped": len(skipped),
        "courses": created,
        "skipped_files": skipped[:80],
        "subjects": subjects,
    }


def import_folder(files, subject=""):
    """网页上传批量导入。files: [{"path"/"name": str, "content_b64": str}, ...]"""
    import base64
    files = files or []
    if not isinstance(files, list):
        return {"ok": False, "error": "files 必须是数组"}
    if len(files) > MAX_FILES:
        return {"ok": False, "error": "一次最多导入 %d 个文件，请分文件夹导入" % MAX_FILES}

    accepted, skipped = [], []
    for f in files:
        if not isinstance(f, dict):
            skipped.append({"name": "?", "reason": "格式无效"})
            continue
        path = f.get("path") or f.get("name") or ""
        if not path:
            skipped.append({"name": "?", "reason": "缺少文件名"})
            continue
        if not is_supported(path):
            skipped.append({"name": path, "reason": "不支持的类型"})
            continue
        accepted.append(f)
    accepted.sort(key=lambda f: sort_key(f.get("path") or f.get("name") or ""))

    created = []
    for f in accepted:
        path = f.get("path") or f.get("name") or ""
        try:
            raw = base64.b64decode(f.get("content_b64", "") or "")
        except Exception:
            raw = b""
        text, note = documents.parse_bytes(path, raw)
        if not text:
            skipped.append({"name": path, "reason": note or "解析失败"})
            continue
        created.append(_add_one(path, text, subject, raw_bytes=raw))
    return _summary(created, skipped)


# ---------------- 按本地路径导入（桌面版） ----------------
_JOBS = {}
_JOBS_LOCK = threading.Lock()


def scan_folder(root):
    """递归列出可导入文件，返回相对路径（以根文件夹名开头）。跳过隐藏目录。"""
    root = os.path.abspath(root)
    base = os.path.basename(root.rstrip("\\/")) or root
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in ("__pycache__", "node_modules"))
        for fn in filenames:
            if is_supported(fn):
                full = os.path.join(dirpath, fn)
                rel = base + "/" + os.path.relpath(full, root).replace("\\", "/")
                out.append((rel, full))
    out.sort(key=lambda x: sort_key(x[0]))
    return out


def preview_folder(root):
    """导入前预览：会建出哪些科目、各多少课。"""
    if not root or not os.path.isdir(root):
        return {"ok": False, "error": "文件夹不存在"}
    files = scan_folder(root)
    subjects = {}
    for rel, _full in files:
        subjects.setdefault(_subject_of(rel, ""), 0)
        subjects[_subject_of(rel, "")] += 1
    return {"ok": True, "path": os.path.abspath(root), "total": len(files),
            "root_name": os.path.basename(os.path.abspath(root)),
            "subjects": [{"name": k, "count": v} for k, v in subjects.items()],
            "too_many": len(files) > MAX_PATH_FILES}


def _run_path_job(job_id, root, subject):
    job = _JOBS[job_id]
    try:
        files = scan_folder(root)[:MAX_PATH_FILES]
        job["total"] = len(files)
        created, skipped = [], []
        for i, (rel, full) in enumerate(files, 1):
            job["current"] = rel.split("/")[-1]
            text, note = documents.parse_path(full)
            if text:
                created.append(_add_one(rel, text, subject, file_path=full))
            else:
                skipped.append({"name": rel, "reason": note or "解析失败"})
            job["done"] = i
        job["result"] = _summary(created, skipped)
    except Exception as e:  # 后台线程兜底，错误回给前端
        job["result"] = {"ok": False, "error": "导入出错：%s" % str(e)[:120]}
    finally:
        job["finished"] = True


def start_path_import(root, subject=""):
    if not root or not os.path.isdir(root):
        return {"ok": False, "error": "文件夹不存在：%s" % root}
    job_id = uuid.uuid4().hex[:10]
    with _JOBS_LOCK:
        _JOBS[job_id] = {"total": 0, "done": 0, "current": "", "finished": False, "result": None}
    threading.Thread(target=_run_path_job, args=(job_id, root, subject), daemon=True).start()
    return {"ok": True, "job": job_id}


def job_status(job_id):
    job = _JOBS.get(job_id)
    if not job:
        return {"finished": True, "result": {"ok": False, "error": "任务不存在"}}
    return dict(job)


def pick_folder():
    """弹出系统「选择文件夹」对话框（桌面版），返回绝对路径；取消返回空串。"""
    try:
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory(title="选择课件文件夹（可以选包含多门课的总文件夹）", mustexist=True)
        root.destroy()
        return os.path.abspath(path) if path else ""
    except Exception:
        pass
    # tkinter 不可用时回退到 PowerShell 的文件夹对话框
    if os.name == "nt":
        import subprocess
        ps = ("Add-Type -AssemblyName System.Windows.Forms;"
              "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$d.Description='选择课件文件夹';$d.ShowNewFolderButton=$false;"
              "if($d.ShowDialog() -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8;$d.SelectedPath}")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True,
                               timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return r.stdout.decode("utf-8", "ignore").strip()
        except Exception:
            return ""
    return ""


def delete_file_copy(course):
    """删课时清理网页上传留下的 PDF 副本（本地原文件不动）。"""
    fp = (course or {}).get("file_path") or ""
    if fp and os.path.abspath(fp).startswith(os.path.abspath(_files_dir())):
        try:
            os.remove(fp)
        except OSError:
            pass
