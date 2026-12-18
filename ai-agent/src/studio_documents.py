"""Parse one local document. The preview and publication share prepare_document()."""
from io import BytesIO
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from knowledge import prepare_document

MAX_BYTES = 4 * 1024 * 1024


def read_text(ext, data):
    if ext in (".md", ".markdown", ".txt"):
        return data.decode("utf-8-sig")
    if ext == ".docx":
        with ZipFile(BytesIO(data)) as archive:
            if archive.getinfo("word/document.xml").file_size > MAX_BYTES:
                raise ValueError("Word 正文超过限制")
            raw = archive.read("word/document.xml")
        if b"<!" in raw.replace(b"\0", b""):
            raise ValueError("不支持含有声明或外部实体的文档")
        root = ET.fromstring(raw)
        return "\n".join("".join(t.text or "" for t in p.iterfind(".//{*}t"))
                         for p in root.iterfind(".//{*}p"))
    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("文件不是有效的 PDF")
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > 60:
            raise ValueError("请上传未加密且不超过 60 页的 PDF")
        return "\n".join(f"# 第 {i} 页\n{page.extract_text() or ''}"
                         for i, page in enumerate(reader.pages, 1))
    raise ValueError("请使用 UTF-8 TXT、Markdown、DOCX 或文字版 PDF")


def preview(filename, data):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("请选择 4 MB 以内的非空文件")
    path = Path(filename)
    title = path.stem.strip()
    try:
        text = read_text(path.suffix.lower(), data)
    except ImportError as exc:
        raise ValueError("缺少 pypdf，请先安装锁定依赖") from exc
    except UnicodeError as exc:
        raise ValueError("文本请另存为 UTF-8") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("无法解析，请检查文件是否完整") from exc
    if "\0" in text or len(text) > 100_000 or "\0" in title:
        raise ValueError("只接受不超过 10 万字的文本")
    sections, lines, heading = [], [], "正文"

    def flush():
        body = " ".join(lines).strip()
        for i in range(0, len(body), 6000):
            sections.append({"section": heading, "text": body[i:i+6000]})
        lines.clear()

    for line in text.splitlines():
        match = re.fullmatch(r"#{1,6}\s+(.+)", line.strip())
        if match:
            flush()
            heading = match[1]
        elif line.strip():
            lines.append(line.strip())
        elif lines:
            flush()
    flush()
    if not sections:
        raise ValueError("没有可提取的文字，扫描件请先做 OCR")
    _, signature = prepare_document("demo", "preview", 1, "content", sections)
    doc_id = "upload-" + signature
    chunks, _ = prepare_document("demo", doc_id, 1, title, sections)
    return {"id": doc_id, "title": title, "sections": sections, "chunks": chunks}
