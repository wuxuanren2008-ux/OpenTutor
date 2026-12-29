"""文稿解析：把讲义（PPT / PDF / Word / 文本）提取成纯文本，供导学注入上下文。

依赖策略：
- txt / md / json / csv / html / 代码：标准库直接解码（含 UTF-8/GBK 兜底）
- pptx：标准库 zipfile + XML 逐页提取，含讲者备注（零依赖）
- docx：优先 python-docx，缺失时用标准库 zipfile 兜底
- pdf：pypdf（可选，打包时内置）逐页提取
- ppt / doc（老格式）：尝试调用本机 PowerPoint / Word / LibreOffice 转换，失败给提示

PPT / PDF 输出带「【Slide N】/【Page N】」分页标记，导读模块按它切节。
"""
import base64
import binascii
import html
import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from xml.etree import ElementTree as ET

MAX_CHARS = 200000  # 单篇文稿上限，防止撑爆上下文

TEXT_EXT = (".txt", ".md", ".markdown", ".json", ".csv", ".py", ".js", ".log", ".tex")
HTML_EXT = (".html", ".htm", ".xml", ".svg")
OFFICE_EXT = (".pptx", ".docx", ".pdf", ".ppt", ".doc")

_NS_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_NS_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_UNIT_RE = re.compile(r"^【(Slide|Page|Part)\s*(\d+)】\s*$", re.M)


def _decode_text(data):
    """字节 → 文本，UTF-8 优先，GBK 兜底。"""
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _strip_html(text):
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return html.unescape(re.sub(r"[ \t]+", " ", text))


def _num(name):
    m = re.search(r"(\d+)", os.path.basename(name))
    return int(m.group(1)) if m else 0


# ---------------- pptx ----------------
def _ppt_paragraphs(xml_bytes):
    """一页幻灯片 XML → 段落列表（每个 a:p 一行）。"""
    root = ET.fromstring(xml_bytes)
    out = []
    for p in root.iter(_NS_A + "p"):
        line = "".join((t.text or "") for t in p.iter(_NS_A + "t")).strip()
        if line:
            out.append(line)
    return out


def parse_pptx(data):
    import materials
    materials._safe_zip(data)
    return "\n\n".join(f"【Slide {i}】\n{text}" for i, text in enumerate(materials.slides(data), 1) if text)


# ---------------- docx ----------------
def parse_docx(data):
    try:
        import docx  # python-docx 更准（含表格）
        doc = docx.Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        return "\n".join(parts)
    except ImportError:
        zf = zipfile.ZipFile(io.BytesIO(data))
        root = ET.fromstring(zf.read("word/document.xml"))
        lines = []
        for p in root.iter(_NS_W + "p"):
            lines.append("".join((t.text or "") for t in p.iter(_NS_W + "t")))
        return "\n".join(lines)


# ---------------- pdf ----------------
def parse_pdf(data):
    from pypdf import PdfReader  # ImportError 由调用方处理
    reader = PdfReader(io.BytesIO(data))
    parts = []
    for i, page in enumerate(reader.pages, 1):
        try:
            t = (page.extract_text() or "").strip()
        except Exception:
            t = ""
        if t:
            parts.append("【Page %d】\n%s" % (i, t))
    return "\n\n".join(parts)


# ---------------- 老格式 ppt / doc ----------------
def _find_soffice():
    for p in (shutil.which("soffice"), r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if p and os.path.isfile(p):
            return p
    return None


def convert_legacy(data, ext):
    import materials
    return materials.convert_office(data, ext, {".ppt": "pptx", ".doc": "docx"}[ext])


# ---------------- 入口 ----------------
def parse_bytes(filename, data):
    """解析文件字节。返回 (文本, 提示信息)。文本为空表示解析失败。"""
    name = os.path.basename(filename or "").lower()
    if not data:
        return "", "空文件"
    ext = os.path.splitext(name)[1]
    try:
        if ext in TEXT_EXT:
            text = _decode_text(data)
        elif ext in HTML_EXT:
            text = _strip_html(_decode_text(data))
        elif ext == ".pptx":
            text = parse_pptx(data)
        elif ext == ".docx":
            text = parse_docx(data)
        elif ext == ".pdf":
            try:
                text = parse_pdf(data)
            except ImportError:
                return "", "PDF 解析需要 pypdf（pip install pypdf）"
        elif ext in (".ppt", ".doc"):
            conv = convert_legacy(data, ext)
            if not conv:
                return "", ("老版 %s 需要本机装有 PowerPoint/Word 或 LibreOffice 才能转换；"
                            "也可以手动另存为 %sx 后再导入" % (ext, ext))
            text = parse_pptx(conv) if ext == ".ppt" else parse_docx(conv)
        else:
            text = _decode_text(data)
    except zipfile.BadZipFile:
        return "", "文件损坏或不是有效的 Office 文档"
    except Exception as e:
        return "", "解析失败：%s" % str(e)[:80]

    text = (text or "").strip()
    if not text:
        return "", "没能从文件里提取到文字（可能是扫描版图片）"
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]
        return text, "文稿较长，已截取前 %d 字" % MAX_CHARS
    return text, "已提取 %d 字" % len(text)


def parse_upload(filename, content_b64):
    """解析前端 base64 上传的文件。返回 (文本, 提示信息)。"""
    try:
        data = base64.b64decode(content_b64 or "")
    except (binascii.Error, ValueError):
        return "", "文件解码失败，请重新上传"
    return parse_bytes(filename, data)


def parse_path(path):
    """直接读本地文件解析（桌面版按路径导入用）。"""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        return "", "读取失败：%s" % str(e)[:60]
    return parse_bytes(path, data)


def split_units(text, max_chars=1400):
    """把文稿切成「页」单元：有【Slide/Page N】标记按标记切，否则按段落凑块。

    返回 [{"label": "Slide 3", "kind": "slide", "num": 3, "text": "..."}]
    """
    text = text or ""
    marks = list(_UNIT_RE.finditer(text))
    units = []
    if marks:
        for i, m in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            body = text[m.end():end].strip()
            # 多篇文稿拼接时会带「【文稿：xxx】」头，去掉
            body = re.sub(r"【文稿：[^】]*】", "", body).strip()
            if body:
                units.append({"label": "%s %s" % (m.group(1), m.group(2)), "kind": m.group(1).lower(),
                              "num": int(m.group(2)), "text": body})
        return units
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    buf, n = [], 0
    for p in paras:
        if buf and sum(len(x) for x in buf) + len(p) > max_chars:
            n += 1
            units.append({"label": "Part %d" % n, "kind": "part", "num": n, "text": "\n\n".join(buf)})
            buf = []
        # 单段超长也硬切
        while len(p) > max_chars * 1.5:
            n += 1
            units.append({"label": "Part %d" % n, "kind": "part", "num": n, "text": p[:max_chars]})
            p = p[max_chars:]
        buf.append(p)
    if buf:
        n += 1
        units.append({"label": "Part %d" % n, "kind": "part", "num": n, "text": "\n\n".join(buf)})
    return units
