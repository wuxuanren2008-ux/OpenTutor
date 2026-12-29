"""双语导读 + 带学：把一节课的英文课件切成小节，逐节生成「原文 → 中文 → 讲解 → 检查站」。

流程：
1. outline(cid)：按【Slide/Page N】把讲义切成 3~4 页一节（纯本地，秒出）
2. overview(cid)：整课双语导读——这课讲什么、学习目标、核心术语表（一次模型调用，缓存）
3. section(cid, i)：第 i 节的带学脚本（一次模型调用，缓存；前端会预取下一节）
4. ask(cid, i, q)：带学途中随时打断提问，结合当前小节原文中英对照回答

离线模式不编造翻译：只展示原文分块，提示接入模型后生成中文讲解。
"""
import json
import re
import threading

import documents
import store

SECTION_CHARS = 1800   # 每节原文大约字数
SECTION_UNITS = 4      # 每节最多几页
SOURCE_LIMIT = 6000    # 单节送给模型的原文上限

SYSTEM_GUIDE = (
    "你是一位双语导学老师，学生是在英文授课环境里学习的中国留学生。"
    "你的任务是把英文课件讲成中文、同时让学生熟悉英文原词：\n"
    "- 中文讲解为主，专业术语第一次出现写成「中文（English）」；\n"
    "- 忠于课件原文，课件没有的内容可以补充但要简短；\n"
    "- 语气像耐心的学长学姐，具体、少空话；\n"
    "- 公式用 $...$，代码用 `...`。\n"
    "严格只输出一个 JSON 对象，不要 Markdown 代码块，不要任何额外文字。"
)

OVERVIEW_PROMPT = (
    "[OPENTUTOR:GUIDE:OVERVIEW]\n"
    "下面是一节课的课件原文（科目：{subject}；课程：{title}）。请做「课前双语导读」，输出 JSON：\n"
    '{{"title_en": "英文课题", "title_zh": "中文课题",\n'
    ' "one_line_zh": "一句话说清这节课在讲什么", "one_line_en": "same in English",\n'
    ' "goals": [{{"en": "learning goal", "zh": "学习目标"}}],\n'
    ' "prerequisites_zh": ["需要先懂的知识"],\n'
    ' "terms": [{{"en": "term", "zh": "中文译名", "note": "一句话中文解释"}}],\n'
    ' "roadmap_zh": ["按课件顺序，每部分一句话"]}}\n'
    "要求：goals 3-5 条；terms 8-15 个，挑最核心、考试最可能考的；roadmap_zh 4-8 条。\n\n"
    "课件原文：\n{text}"
)

SECTION_PROMPT = (
    "[OPENTUTOR:GUIDE:SECTION]\n"
    "现在带学第 {num}/{total} 节（{label}），课程：{title}。上一节讲到：{prev}\n"
    "请把这一节课件讲透，输出 JSON：\n"
    '{{"title_en": "本节英文标题", "title_zh": "本节中文标题",\n'
    ' "blocks": [{{"en": "课件原句或要点（英文，尽量用原话，40 词以内）", '
    '"zh": "对应的中文翻译", "explain": "中文讲解：是什么、为什么、怎么用，2-4 句"}}],\n'
    ' "terms": [{{"en": "term", "zh": "中文", "note": "一句话解释"}}],\n'
    ' "example_zh": "一个具体例子、小演算或代码片段，帮助理解",\n'
    ' "check": {{"q_zh": "检查站题目（中文）", "q_en": "same question in English", '
    '"options": ["A. ...", "B. ...", "C. ...", "D. ..."], "answer": "B", "explain_zh": "为什么选它，其他错在哪"}}}}\n'
    "要求：blocks 3-6 个，按课件顺序覆盖本节全部要点；terms 只列本节新出现的 0-6 个；"
    "检查站考理解不考死记，选项用英文原词能更贴近考试。\n\n"
    "本节课件原文：\n{text}"
)

ASK_SYSTEM = (
    "你是双语导学老师，正在带学生逐节读英文课件。回答学生的打断提问：\n"
    "1. 先直接、清楚地解释（中文为主，关键术语写成「中文（English）」）；\n"
    "2. 紧扣当前小节的课件原文，必要时引用原句；\n"
    "3. 最后用一个小问题确认学生是否听懂（不要长篇）。\n"
    "用 Markdown，公式用 $...$。"
)

_locks = {}
_locks_guard = threading.Lock()


def _lock(key):
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


# ---------------- 切节 ----------------
def _first_line(text, n=70):
    for ln in (text or "").splitlines():
        ln = ln.strip(" \t•·-*▪●○")
        if len(ln) >= 2 and not re.fullmatch(r"[\d\s./]+", ln):
            return ln[:n]
    return ""


def outline(cid):
    """返回 [{idx, label, title, units:[labels], text}]。纯本地计算。"""
    units = documents.split_units(store.get_course_raw_text(cid))
    sections, buf = [], []

    def flush():
        if not buf:
            return
        a, b = buf[0], buf[-1]
        if a["kind"] == "part":
            label = a["label"] if a is b else "Part %d–%d" % (a["num"], b["num"])
        else:
            name = "Slide" if a["kind"] == "slide" else "Page"
            label = "%s %d" % (name, a["num"]) if a is b else "%ss %d–%d" % (name, a["num"], b["num"])
        text = "\n\n".join("[%s]\n%s" % (u["label"], u["text"]) for u in buf)
        title = next((_first_line(u["text"]) for u in buf if _first_line(u["text"])), label)
        sections.append({"idx": len(sections), "label": label, "title": title,
                         "chars": len(text), "text": text})
        buf.clear()

    for u in units:
        size = sum(len(x["text"]) for x in buf)
        if buf and (size + len(u["text"]) > SECTION_CHARS or len(buf) >= SECTION_UNITS):
            # 太短的尾巴（如只有标题页）并进当前节，不单独成节
            if size >= 200:
                flush()
        buf.append(u)
    flush()
    return sections


def public_outline(sections):
    return [{k: s[k] for k in ("idx", "label", "title", "chars")} for s in sections]


# ---------------- JSON 解析 ----------------
def parse_json(reply):
    """从模型回复里抠出 JSON 对象；失败返回 None。"""
    if not reply:
        return None
    s = reply.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.I | re.M).strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j <= i:
        return None
    body = s[i:j + 1]
    for attempt in (body, re.sub(r",\s*([}\]])", r"\1", body)):
        try:
            obj = json.loads(attempt)
            return obj if isinstance(obj, dict) else None
        except ValueError:
            continue
    return None


def _is_error(reply):
    r = (reply or "").lstrip()
    return r.startswith("[调用失败]") or r.startswith("[本地模型失败]") or r.startswith("[订阅") \
        or "未填写" in r[:40]


def _offline(provider):
    return getattr(provider, "kind", "offline") == "offline"


def _clean_list(items, keys):
    out = []
    for it in items or []:
        if isinstance(it, dict):
            out.append({k: str(it.get(k, "") or "").strip() for k in keys})
        elif isinstance(it, str) and it.strip():
            out.append({keys[0]: it.strip(), **{k: "" for k in keys[1:]}})
    return out


# ---------------- 整课导读 ----------------
def overview(provider, cid, force=False):
    course = store.get_course(cid)
    if not course:
        return {"error": "课程不存在"}
    g = store.get_guide(cid)
    if g and g.get("overview") and not force:
        return json.loads(g["overview"])
    with _lock(("ov", cid)):
        g = store.get_guide(cid)
        if g and g.get("overview") and not force:
            return json.loads(g["overview"])
        raw = store.get_course_raw_text(cid)
        if _offline(provider):
            return {"offline": True, "title_en": "", "title_zh": course["title"],
                    "one_line_zh": "离线模式：可以先按小节阅读课件原文。到「设置」接入 API / Ollama / 订阅账号后，"
                                   "这里会生成中文导读、学习目标和术语表。",
                    "goals": [], "terms": [], "roadmap_zh": []}
        prompt = OVERVIEW_PROMPT.format(subject=course["subject"], title=course["title"], text=raw[:12000])
        reply = provider.chat([{"role": "system", "content": SYSTEM_GUIDE},
                               {"role": "user", "content": prompt}], temperature=0.3)
        if _is_error(reply):
            return {"error": reply}
        obj = parse_json(reply)
        if not obj:
            obj = {"title_zh": course["title"], "one_line_zh": reply[:600], "goals": [], "terms": []}
        data = {
            "title_en": str(obj.get("title_en", "")), "title_zh": str(obj.get("title_zh", "")),
            "one_line_zh": str(obj.get("one_line_zh", "")), "one_line_en": str(obj.get("one_line_en", "")),
            "goals": _clean_list(obj.get("goals"), ["en", "zh"]),
            "prerequisites_zh": [str(x) for x in (obj.get("prerequisites_zh") or []) if x][:6],
            "terms": _clean_list(obj.get("terms"), ["en", "zh", "note"])[:20],
            "roadmap_zh": [str(x) for x in (obj.get("roadmap_zh") or []) if x][:10],
        }
        store.save_guide(cid, overview=json.dumps(data, ensure_ascii=False))
        return data


# ---------------- 小节带学脚本 ----------------
def _offline_section(sec):
    lines = [ln.strip() for ln in sec["text"].splitlines()
             if ln.strip() and not re.fullmatch(r"\[(Slide|Page|Part) \d+\]", ln.strip())]
    blocks, buf = [], []
    for ln in lines:
        buf.append(ln)
        if len(" ".join(buf)) > 160:
            blocks.append(" ".join(buf))
            buf = []
    if buf:
        blocks.append(" ".join(buf))
    blocks = blocks[:8] or ["（本节没有可显示的文字）"]
    return {"offline": True, "title_en": sec["title"], "title_zh": "",
            "blocks": [{"en": b, "zh": "", "explain": ""} for b in blocks],
            "terms": [], "example_zh": "",
            "note": "离线模式只展示课件原文。接入模型后会逐句给出中文翻译、讲解和检查站题目。",
            "check": None}


def _normalize_section(obj, sec):
    blocks = _clean_list(obj.get("blocks"), ["en", "zh", "explain"])
    blocks = [b for b in blocks if b["en"] or b["zh"] or b["explain"]][:8]
    chk = obj.get("check") if isinstance(obj.get("check"), dict) else None
    if chk:
        opts = [str(o).strip() for o in (chk.get("options") or []) if str(o).strip()][:5]
        ans = str(chk.get("answer", "")).strip()[:1].upper()
        chk = {"q_zh": str(chk.get("q_zh", "")), "q_en": str(chk.get("q_en", "")),
               "options": opts, "answer": ans, "explain_zh": str(chk.get("explain_zh", ""))}
        if not chk["q_zh"] and not chk["q_en"]:
            chk = None
    return {"title_en": str(obj.get("title_en", "")) or sec["title"],
            "title_zh": str(obj.get("title_zh", "")),
            "blocks": blocks, "terms": _clean_list(obj.get("terms"), ["en", "zh", "note"])[:8],
            "example_zh": str(obj.get("example_zh", "") or ""), "check": chk}


def section(provider, cid, idx, force=False):
    course = store.get_course(cid)
    if not course:
        return {"error": "课程不存在"}
    secs = outline(cid)
    if not secs:
        return {"error": "这节课还没有讲义内容"}
    if idx < 0 or idx >= len(secs):
        return {"error": "小节不存在"}
    sec = secs[idx]
    cached = None if force else store.get_guide_section(cid, idx)
    if cached:
        data = json.loads(cached)
    elif _offline(provider):
        data = _offline_section(sec)
    else:
        with _lock(("sec", cid, idx)):
            cached = None if force else store.get_guide_section(cid, idx)
            if cached:
                data = json.loads(cached)
            else:
                prev = secs[idx - 1]["title"] if idx > 0 else "（这是第一节）"
                prompt = SECTION_PROMPT.format(num=idx + 1, total=len(secs), label=sec["label"],
                                               title=course["title"], prev=prev,
                                               text=sec["text"][:SOURCE_LIMIT])
                reply = provider.chat([{"role": "system", "content": SYSTEM_GUIDE},
                                       {"role": "user", "content": prompt}], temperature=0.3)
                if _is_error(reply):
                    return {"error": reply}
                obj = parse_json(reply)
                if obj and obj.get("blocks"):
                    data = _normalize_section(obj, sec)
                else:
                    data = {"title_en": sec["title"], "title_zh": "",
                            "blocks": [{"en": "", "zh": "", "explain": reply[:2000]}],
                            "terms": [], "example_zh": "", "check": None}
                store.save_guide_section(cid, idx, json.dumps(data, ensure_ascii=False))
    data = dict(data)
    data.update({"idx": idx, "total": len(secs), "label": sec["label"], "source": sec["text"]})
    return data


def prefetch(provider, cid, idx):
    """后台预生成下一节，翻页时不用等。"""
    if _offline(provider):
        return

    def run():
        try:
            if store.get_guide_section(cid, idx) is None:
                section(provider, cid, idx)
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()


# ---------------- 打断提问 ----------------
def ask_messages(course, sec_text, sec_title, history, question):
    msgs = [{"role": "system", "content": ASK_SYSTEM},
            {"role": "system", "content": "课程：%s（%s）\n当前小节：%s\n本节课件原文：\n%s"
             % (course["title"], course["subject"], sec_title, (sec_text or "")[:SOURCE_LIMIT])}]
    for item in history[-12:]:
        if item.get("role") in ("user", "assistant"):
            msgs.append({"role": item["role"], "content": item.get("content", "")})
    msgs.append({"role": "user", "content": question})
    return msgs


# ---------------- 进度 ----------------
def get_progress(cid):
    g = store.get_guide(cid)
    try:
        return json.loads(g["progress"]) if g and g.get("progress") else {}
    except ValueError:
        return {}


def save_progress(cid, current=None, done_idx=None, total=None, correct=None):
    p = get_progress(cid)
    done = set(p.get("done") or [])
    if done_idx is not None:
        done.add(int(done_idx))
    if current is not None:
        p["current"] = int(current)
    if total is not None:
        p["total"] = int(total)
    if correct is not None:
        p["answered"] = int(p.get("answered", 0)) + 1
        p["correct"] = int(p.get("correct", 0)) + (1 if correct else 0)
    p["done"] = sorted(done)
    store.save_guide(cid, progress=json.dumps(p))
    return p


def collect_terms(cid):
    """整课 + 已生成小节的术语，去重。"""
    terms, seen = [], set()
    g = store.get_guide(cid)
    pools = []
    if g and g.get("overview"):
        pools.append(json.loads(g["overview"]).get("terms") or [])
    for s in range(len(outline(cid))):
        raw = store.get_guide_section(cid, s)
        if raw:
            pools.append(json.loads(raw).get("terms") or [])
    for pool in pools:
        for t in pool:
            key = (t.get("en") or "").strip().lower()
            if key and key not in seen and t.get("zh"):
                seen.add(key)
                terms.append(t)
    return terms
