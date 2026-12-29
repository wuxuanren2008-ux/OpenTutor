"""Read-only, in-memory workbench for lesson sources. Only file references reach lesson storage."""
from __future__ import annotations
import base64
import hashlib
import io
import os
from pathlib import Path
import posixpath
import re
import subprocess
import tempfile
import threading
import time
import zipfile
from xml.etree import ElementTree as ET

import documents
import paths
import store
import subscription

MAX_BYTES = 60 * 1024 * 1024
MAX_PAGES = 120
MAX_CHARS = 60000
MAX_PICTURES = 5
MAX_OCR = 16
_LOCK = threading.RLock()
_PDF_LOCK = threading.Lock()  # Serialize PDFium calls, including page and bitmap destruction.
_OPEN: dict[str, Material] = {}
_READERS = threading.BoundedSemaphore(2)
M = 1024 * 1024
ALLOWED = {".pdf", ".ppt", ".pptx", ".docx", ".doc", ".md", ".txt", ".markdown", ".csv",
           ".png", ".jpeg", ".jpg", ".webp"}


class MaterialError(ValueError):
    pass


def _safe_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = z.infolist()
        if len(files) > 12000 or sum(f.file_size for f in files) > 384 * M:
            raise MaterialError("Office 文件解压后过大，请分成几份再导入。")
        if any(f.file_size > 28 * M and f.filename.endswith((".xml", ".rels")) for f in files):
            raise MaterialError("课件的文字结构过大，请先导出为 PDF。")


def _rels(z, file):
    folder, name = posixpath.split(file)
    rel = posixpath.join(folder, "_rels", name + ".rels")
    if rel not in z.namelist():
        return {}
    out = {}
    for edge in ET.fromstring(z.read(rel)):
        if edge.attrib.get("TargetMode") == "External":
            continue
        dest = posixpath.normpath(posixpath.join(folder, edge.get("Target", ""))).lstrip("/")
        if dest in z.NameToInfo:
            out[edge.get("Id")] = dest
    return out


def slides(raw):
    """Use presentation order, not slideN.xml order, including speaker notes and table cells."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        main = "ppt/presentation.xml"
        rels = _rels(z, main)
        files = []
        if main in z.NameToInfo:
            for node in ET.fromstring(z.read(main)).findall("./{*}sldIdLst/{*}sldId"):
                key = next((v for k, v in node.attrib.items() if k.endswith("}id")), None)
                if key in rels:
                    files.append(rels[key])
        if not files:
            files = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                           key=documents._num)
        pages = []
        for path in files:
            body = documents._ppt_paragraphs(z.read(path))
            for ref in _rels(z, path).values():
                if ref.startswith("ppt/notesSlides/") and ref.endswith(".xml"):
                    notes = [s for s in documents._ppt_paragraphs(z.read(ref)) if not s.isdigit()]
                    if notes:
                        body.append("讲者备注\n" + "\n".join(notes))
            pages.append("\n".join(body))
        return pages


def _external_media(blob):
    # Never have the converter resolve remotely linked objects. Normal hyperlinks can remain inert.
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for filename in z.namelist():
            if filename.endswith(".rels"):
                for rel in ET.fromstring(z.read(filename)):
                    if rel.get("TargetMode") == "External" and not rel.get("Type","").endswith("/hyperlink"):
                        return True
    return False


def convert_office(raw, ext, target, stop=None):
    """Run the local office converter with an isolated disposable profile; never use Office macros."""
    if ext in (".docx", ".pptx") and _external_media(raw):
        raise MaterialError("文件含外部链接对象。仅提取内嵌文字，请将课件另存为 PDF 查看原页。")
    exe = documents._find_soffice()
    if not exe:
        raise MaterialError("这项转换需要 LibreOffice。请先另存为 PDF，或导入 PPTX。")
    with tempfile.TemporaryDirectory(prefix="ot-office-") as d:
        root = Path(d)
        source = root / ("pages" + ext)
        source.write_bytes(raw)
        dest = root / ("pages." + target)
        profile = (root / "viewer").as_uri()
        fmt = target
        if target == "pdf" and ext.startswith(".ppt"):
            fmt = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'
        args = [exe, "-env:UserInstallation=" + profile, "--headless", "--nologo", "--nodefault",
                "--norestore", "--convert-to", fmt, "--outdir", d, str(source)]
        try:
            env = {k:v for k,v in subscription._environment().items()
                   if not k.upper().endswith("PROXY") and k != "CODEX_HOME"}
            proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, env=env,
                                    stderr=subprocess.DEVNULL, creationflags=subscription.NO_WINDOW)
            deadline = time.monotonic() + 100
            try:
                while proc.poll() is None:
                    if stop and stop.is_set():
                        raise MaterialError("已停止生成。")
                    if time.monotonic() > deadline:
                        raise MaterialError("课件转换超时。可改用 PDF 或仅使用文字。")
                    try:
                        proc.wait(.3)
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if proc.poll() is None:
                    subscription.terminate_child(proc)
            if dest.is_file() and dest.stat().st_size <= MAX_BYTES * 2:
                return dest.read_bytes()
        except (OSError, subprocess.TimeoutExpired):
            pass
    raise MaterialError("没有成功转换课件，可能带密码或文件过大。请另存为 PDF 后再试。")


def _ocr(png):
    """Windows.Media.Ocr uses installed language packs; image bytes stay in RAM."""
    if os.name != "nt":
        return ""
    try:
        import asyncio
        import winrt.windows.foundation.collections
        import winrt.windows.globalization
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import InMemoryRandomAccessStream, DataWriter
        from winrt.windows.graphics.imaging import BitmapDecoder, BitmapPixelFormat, BitmapAlphaMode

        async def recognize():
            engine = OcrEngine.try_create_from_user_profile_languages()
            if not engine:
                return ""
            with InMemoryRandomAccessStream() as stream:
                writer = DataWriter(stream)
                writer.write_bytes(png)
                await writer.store_async()
                writer.detach_stream()
                writer.close()
                stream.seek(0)
                decoder = await BitmapDecoder.create_async(stream)
                bmp = await decoder.get_software_bitmap_async(
                    BitmapPixelFormat.BGRA8, BitmapAlphaMode.PREMULTIPLIED)
                try:
                    result = await engine.recognize_async(bmp)
                    return "\n".join(line.text for line in result.lines)
                finally:
                    bmp.close()

        text = asyncio.run(recognize())
        return re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", text)
    except (ImportError, OSError, RuntimeError, ValueError, AttributeError):
        return ""


def _open_pdf(data):
    import pypdfium2 as pdf
    try:
        return pdf.PdfDocument(data)
    except pdf.PdfiumError as exc:
        if getattr(exc, "err_code", None) == pdf.raw.FPDF_ERR_PASSWORD or "password" in str(exc).lower():
            raise MaterialError("PDF 需要密码。请先自行解锁后导入。") from None
        raise MaterialError("无法打开这份 PDF，请确认文件完整。") from None


def _raster(data, page, side=1480):
    from contextlib import closing
    with _PDF_LOCK, _open_pdf(data) as doc, closing(doc[page - 1]) as sheet:
        width, height = sheet.get_size()
        scale = side / max(1, width, height)
        with closing(sheet.render(scale=scale, may_draw_forms=False, draw_annots=False)) as bitmap:
            with bitmap.to_pil() as image:
                png = io.BytesIO()
                image.save(png, "PNG")
                return png.getvalue()


def _pdf_pages(data):
    from contextlib import closing
    with _PDF_LOCK, _open_pdf(data) as doc:
        if len(doc) > 1500:
            raise MaterialError("PDF 超过 1500 页。请先按章节拆分。")
        pages, total = [], 0
        for i in range(len(doc)):
            with closing(doc[i]) as page, closing(page.get_textpage()) as chars:
                if chars.count_chars() > 5_000_000 - total:
                    raise MaterialError("文档文字超过 500 万字，请先分章。")
                text = chars.get_text_bounded().replace("\r\n", "\n").strip()
            if text.count("\ufffd") > max(5, len(text) // 5):
                text = ""
            total += len(text)
            if total > 5_000_000:
                raise MaterialError("文档文字超过 500 万字，请先分章。")
            pages.append(text)
        return pages


def _normal_image(data):
    # Decode WebP as well as JPEG/PNG and honor a phone's EXIF rotation.
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as source:
        if getattr(source, "n_frames", 1) != 1:
            raise MaterialError("请使用静态图片。")
        if source.width * source.height > 54_000_000:
            raise MaterialError("图片像素过多，请先缩小到 5400 万像素以内。")
        source.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
        pixels = ImageOps.exif_transpose(source).convert("RGBA")
        background = Image.new("RGB", pixels.size, "white")
        background.paste(pixels, mask=pixels.getchannel("A"))
        png = io.BytesIO()
        background.save(png, "PNG")
        return png.getvalue()


class Material:
    def __init__(self, name, data, legacy_text=None):
        self.name = Path(name.replace("\\", "/")).name[:175]
        self.ext = Path(name).suffix.lower()
        self.id = hashlib.sha256(data).hexdigest()[:32]
        self.data, self.pdf, self.png = data, None, None
        self.touched = time.monotonic()
        self._lock = threading.Lock()
        self.ocr_pages = set()
        self.unit = "页"
        if legacy_text is not None:
            self.pages = [u["text"] for u in documents.split_units(legacy_text)]
            self.unit = "段"
        elif self.ext == ".pdf":
            self.pdf = data
            self.pages = _pdf_pages(data)
        elif self.ext in (".pptx", ".ppt"):
            if self.ext == ".ppt":
                self.data = convert_office(data, ".ppt", "pptx")
                self.ext = ".pptx"
            _safe_zip(self.data)
            self.pages = slides(self.data)
            self.unit = "张"
        elif self.ext in (".jpg", ".jpeg", ".png", ".webp"):
            self.png = _normal_image(data)
            self.pages = [""]
        else:
            if self.ext in (".doc", ".docx"):
                blob = convert_office(data, ".doc", "docx") if self.ext == ".doc" else data
                _safe_zip(blob)
                text = documents.parse_docx(blob)
            else:
                text = documents._decode_text(data)
            if len(text) > 2_000_000:
                raise MaterialError("文档过长，请按章节拆分。")
            self.pages = [u["text"] for u in documents.split_units(text)]
            self.unit = "段"
        if not self.pages:
            raise MaterialError("文档为空，或未找到可读取的页。")
        if len(self.pages) > 1500:
            raise MaterialError("文档页数过多，请先分章。")

    def summary(self):
        return {"id": self.id, "name": self.name, "unit": self.unit, "count": len(self.pages),
                "sizes": [len(p) for p in self.pages], "visual": self.unit != "段",
                "ocr": sorted(self.ocr_pages)}

    def check(self, n):
        if not 1 <= n <= len(self.pages):
            raise MaterialError("当前页超出材料范围。")

    def image(self, n, stop=None):
        self.check(n)
        if self.png:
            return self.png
        if self.unit == "张":
            with self._lock:
                if self.pdf is None:
                    rendered = convert_office(self.data, self.ext, "pdf", stop)
                    if len(_pdf_pages(rendered)) != len(self.pages):
                        raise MaterialError("转换后页数变化，为确保页码准确，仅显示提取文字。")
                    self.pdf = rendered
        if self.pdf:
            return _raster(self.pdf, n)
        return None

    def recognize(self, n, stop=None):
        self.check(n)
        if n in self.ocr_pages:
            return self.pages[n - 1]
        img = self.image(n, stop)
        if img:
            text = _ocr(img)
            if text:
                with self._lock:
                    if n not in self.ocr_pages:
                        original = self.pages[n - 1].strip()
                        if original and text not in original:
                            text = original + "\n\n【图片补充识别】\n" + text
                        elif original:
                            text = original
                        self.pages[n - 1] = text
                        self.ocr_pages.add(n)
        return self.pages[n - 1]


def _put(src):
    with _LOCK:
        _OPEN[src.id] = src
        # Keep only a bounded set of recently used originals in memory.
        while len(_OPEN) > 16 or (len(_OPEN) > 1 and sum(len(s.data) for s in _OPEN.values()) > 260 * M):
            oldest = min(_OPEN, key=lambda k: _OPEN[k].touched)
            _OPEN.pop(oldest)
    return src.summary()


def load(name, raw):
    if not raw or len(raw) > MAX_BYTES:
        raise MaterialError("文件为空或超过 60 MB。")
    if not isinstance(name, str) or Path(name).suffix.lower() not in ALLOWED:
        raise MaterialError("请导入 PDF、PPTX、PPT、Word、文本或图片。")
    try:
        with _READERS:
            return _put(Material(name, raw))
    except MaterialError:
        raise
    except Exception:
        raise MaterialError("无法读取这份材料，请检查格式、密码和文件完整性。") from None


def legacy(cid):
    course = store.get_course(cid)
    if not course:
        raise MaterialError("原课程不存在。")
    sources = []
    for row in store.list_documents(cid)[:6]:
        doc = store.get_document(row["id"])
        text = (doc or {}).get("content") or ""
        if text.strip():
            sources.append(_put(Material(row["filename"], text.encode(), legacy_text=text)))
    return {"title": course["title"], "subject": course["subject"], "sources": sources}


def get(key):
    with _LOCK:
        src = _OPEN.get(key)
        if not src:
            raise MaterialError("原件未保存在课堂里。请重新选择同一份文件来对照原页。")
        src.touched = time.monotonic()
        return src


def preview(key, n, ocr=False):
    src = get(key)
    src.check(n)
    note = ""
    image = None
    try:
        image = src.image(n)
        if ocr or not src.pages[n - 1]:
            src.recognize(n)
    except MaterialError as e:
        note = str(e)
    except Exception:
        note = "无法生成原页预览，已切换到文字。"
    return {"text": src.pages[n - 1][:24000], "ocr": n in src.ocr_pages, "note": note,
            "image": base64.b64encode(image).decode("ascii") if image else ""}


def page_numbers(expr, count):
    if not expr or not str(expr).strip():
        return list(range(1, count + 1))
    result = set()
    for item in re.split(r"[,，、]", str(expr)):
        match = re.fullmatch(r"\s*(\d{1,4})\s*(?:[-–—~至]\s*(\d{1,4}))?\s*", item)
        if not match:
            raise MaterialError("页码请写成 1-5, 8, 11-13。")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            raise MaterialError("页码超出范围，或起止顺序有误。")
        result.update(range(first, last + 1))
    return sorted(result)


def collect(requested, allow_images, notify, stop):
    if not isinstance(requested, list) or len(requested) > 6:
        raise MaterialError("一次最多合讲 6 份材料。")
    plan, known, ocr_count = [], set(), 0
    for selection in requested:
        src = get(selection["id"])
        for n in page_numbers(selection.get("range"), len(src.pages)):
            if (src.id, n) not in known:
                plan.append((src, n))
                known.add((src.id, n))
    if len(plan) > MAX_PAGES:
        raise MaterialError("一次最多选 120 页，请按章节选择页码。")
    if allow_images and sum(s.unit != "段" for s, _ in plan) > MAX_PICTURES:
        raise MaterialError("附上原页图时，请最多选择 5 页。取消附图可使用文字讲解。")
    source_text, refs, images, empty = [], [], [], []
    labels = {}
    for i, (src, n) in enumerate(plan):
        if stop.is_set():
            raise MaterialError("已停止生成。")
        txt = src.pages[n - 1].strip()
        if len(txt) < 5 and src.unit != "段" and ocr_count < MAX_OCR:
            notify("本机识别图片文字", f"第 {i+1} / {len(plan)} 页")
            ocr_count += 1
            try:
                txt = src.recognize(n, stop).strip()
            except MaterialError:
                pass
        figure = ""
        if allow_images and src.unit != "段" and len(images) < MAX_PICTURES:
            notify("准备选中页的图表", f"第 {i+1} / {len(plan)} 页")
            png = src.image(n, stop)
            if png:
                images.append(png)
                figure = f"附图 {len(images)}"
        if not txt and not figure:
            empty.append(f"{src.name} 第 {n} {src.unit}")
            continue
        refs.append({"id": src.id, "name": src.name, "page": n, "unit": src.unit, "ocr": n in src.ocr_pages})
        source_text.append({"ref": len(refs), "document": labels.setdefault(src.id, len(labels)+1), "text": txt, "figure": figure})
    if requested and not refs:
        raise MaterialError("未识别到文字。请用本机 Codex 勾选「附上原页图」并选择至多 5 页，或更换带文字的文件。")
    # Allocate text fairly across the entire selection. Do not drop the last chapters.
    remaining, clipped = MAX_CHARS, 0
    ordered = sorted(source_text, key=lambda s: len(s["text"]))
    for i, block in enumerate(ordered):
        cap = remaining // (len(ordered) - i)
        txt = block["text"]
        if len(txt) > cap:
            clipped += 1
            head = int(cap * .68)
            block["text"] = txt[:head] + "\n[…节选…]\n" + txt[-(cap-head-8):]
        remaining -= len(block["text"])
    notes = []
    if empty:
        notes.append("未识别并跳过 " + str(len(empty)) + " 页，包括 " + "、".join(empty[:3]))
    if clipped:
        notes.append(f"总文字超过 {MAX_CHARS} 字，已对 {clipped} 页取首尾节选。")
    if any(r["ocr"] for r in refs):
        notes.append("部分文字由本机 OCR 识别，请对照原页核对公式与数字。")
    return source_text, refs, images, notes
