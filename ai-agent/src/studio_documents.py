"""Parse one local document. The preview and publication share prepare_document()."""
from io import BytesIO
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from knowledge import prepare_document

MAX_BYTES = 4 * 1024 * 1024


# DOCX 正文里的段落和文字分散在多个 XML 节点中。先还原为文本行，再与其他文件格式共用分段步骤。
def word_lines(root):
    for paragraph in root.iterfind(".//{*}p"):
        text = "".join(t.text or "" for t in paragraph.iterfind(".//{*}t")).strip()
        style = paragraph.find("./{*}pPr/{*}pStyle")
        if style is not None:
            name = next((v for k, v in style.attrib.items() if k.split("}")[-1] == "val"), "")
            if re.fullmatch(r"(?:heading|标题)\s*[1-9]", name, re.I) and text:
                yield "# " + text
                continue
        yield text


# 数据是请求体里的字节。扩展名决定如何提取文字，这一步不会写入知识库。
def read_text(ext, data):
    if ext in (".md", ".markdown", ".txt"):
        return data.decode("utf-8-sig")
    if ext == ".docx":
        # DOCX 是压缩包。只读取需要的正文，并在解压之前检查正文声明的大小。
        with ZipFile(BytesIO(data)) as archive:
            if archive.getinfo("word/document.xml").file_size > MAX_BYTES:
                raise ValueError("Word 正文超过限制")
            raw = archive.read("word/document.xml")
        if b"<!" in raw.replace(b"\0", b""):
            raise ValueError("不支持含有声明或外部实体的文档")
        return "\n".join(word_lines(ET.fromstring(raw)))
    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("文件不是有效的 PDF")
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > 60:
            raise ValueError("请上传未加密且不超过 60 页的 PDF")
        pages, length = [], 0
        # PDF 逐页取文字，自己加上 Markdown 标题保留页码。这样后面可以按页组织章节。
        for i, page in enumerate(reader.pages, 1):
            content = page.extract_text() or ""
            length += len(content)
            if length > 100_000:
                raise ValueError("只接受不超过 10 万字的文本")
            pages.append(f"# 第 {i} 页\n{content}")
        return "\n".join(pages)
    raise ValueError("请使用 UTF-8 TXT、Markdown、DOCX 或文字版 PDF")


# 章节受下游接口长度限制，检索片段有另外一套更小的长度限制，后者由 knowledge.prepare_document 处理。
def sections_for(heading, text):
    # Java validation and the editor measure UTF-16 code units, not code points.
    if len(heading.encode("utf-16-le")) > 320:
        raise ValueError("章节标题过长，请缩短后再导入")
    while text:
        end = min(len(text), 6000)
        # Ignore only a split trailing surrogate. The next section starts at
        # the matching code point in the original string, so no text is lost.
        # 一个表情可能占两个 UTF-16 单元。按字节截断后再解码，得到可安全切分的 Python 字符数。
        end = len(text[:end].encode("utf-16-le")[:12000].decode("utf-16-le", errors="ignore"))
        if end < len(text):
            boundary = max(text.rfind(ch, end // 2, end) for ch in "。！？；\n ")
            if boundary >= 0:
                end = boundary + 1
        yield {"section": heading, "text": text[:end].strip()}
        text = text[end:].lstrip()


# 同一份预览逻辑也供服务端导入使用。文件名只用于校验、判断类型和提取标题。
def preview(filename, data):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("请选择 4 MB 以内的非空文件")
    path = Path(filename)
    title = path.stem.strip()
    if (not title or len(title.encode("utf-16-le")) > 320 or re.search(r"[/\\\x00-\x1f]", filename)):
        raise ValueError("文件名无效或过长")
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

    # 把当前标题下积累的行合并成正文。遇到下一个标题要先处理旧内容，最后一节也要单独收尾。
    def flush():
        body = " ".join(lines).strip()
        sections.extend(sections_for(heading, body))
        lines.clear()

    for line in text.splitlines():
        match = re.fullmatch(r"#{1,6}\s+(.+)", line.strip())
        if match:
            flush()
            heading = match[1]
        elif line.strip():
            lines.append(line.strip())
    flush()
    if not sections:
        raise ValueError("没有可提取的文字，扫描件请先做 OCR")
    # 首次用固定标识计算内容签名，便于识别相同资料。第二次再带上生成的文档号和真实标题生成预览片段。
    _, signature = prepare_document("demo", "preview", 1, "content", sections)
    doc_id = "upload-" + signature
    chunks, _ = prepare_document("demo", doc_id, 1, title, sections)
    return {"id": doc_id, "title": title, "sections": sections, "chunks": chunks}
