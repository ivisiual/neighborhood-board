"""Use real in-memory documents to check the admin-to-index contract."""
from io import BytesIO
import unittest
from zipfile import ZIP_DEFLATED, ZipFile

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from studio_documents import preview
from knowledge import KnowledgeStore


def pdf_bytes(*, encrypted=False, blank=False):
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    if not blank:
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 30 250 Td (Meet at gate B) Tj ET")
        page[NameObject("/Contents")] = stream
    if encrypted:
        writer.encrypt("test-only")
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class KnowledgeFiles(unittest.TestCase):
    def test_pdf_page_reference_and_empty_or_locked_files(self):
        data = pdf_bytes()
        self.assertEqual(preview("Guide.pdf", data)["chunks"], [("第 1 页", "Meet at gate B")])
        for invalid in [pdf_bytes(blank=True), pdf_bytes(encrypted=True)]:
            with self.assertRaises(ValueError):
                preview("Guide.pdf", invalid)

    def test_word_heading_and_malformed_archive(self):
        def word(xml):
            data = BytesIO()
            with ZipFile(data, "w", ZIP_DEFLATED) as archive:
                archive.writestr("word/document.xml", xml)
            return data.getvalue()
        doc = word('<document><p><pPr><pStyle val="Heading1"/></pPr><r><t>交接</t></r></p>'
                   '<p><r><t>地点</t><t>在北门。</t></r></p></document>')
        self.assertEqual(preview("规则.docx", doc)["chunks"], [("交接", "地点在北门。")])
        for data in (word('<!DOCTYPE document><document/>'), word('a' * (4 * 1024 * 1024 + 1))):
            with self.assertRaises(ValueError):
                preview("规则.docx", data)

    def test_admin_body_limit_includes_surrogate_pairs(self):
        source = "🥕" * 3800
        parsed = preview("蔬菜.md", source.encode())
        self.assertEqual("".join(s["text"] for s in parsed["sections"]), source)
        self.assertTrue(all(len(s["text"].encode("utf-16-le")) <= 12000 for s in parsed["sections"]))

    def test_short_paragraphs_do_not_consume_the_chapter_budget(self):
        lines = [f"第{i}项，注意交接。" for i in range(150)]
        doc = preview("取餐.md", ("# 公共区域\n" + "\n\n".join(lines)).encode())
        self.assertEqual(len(doc["sections"]), 1)
        self.assertEqual(doc["sections"][0]["text"].split(), lines)

    def test_preview_matches_actual_index_chunks(self):
        data = ("# 取餐地点\n" + "凭取餐码在北门交接。" * 800).encode()
        doc = preview("取餐公约.md", data)
        kb = KnowledgeStore(":memory:")
        self.addCleanup(kb.close)
        kb.publish("A", "guide", 1, doc["title"], doc["sections"])
        chunks = kb._db.execute("SELECT section,body FROM agent_passage ORDER BY seq").fetchall()
        self.assertEqual(chunks, doc["chunks"])
        self.assertGreater(len(chunks), 2)
        self.assertFalse(kb.search("B", "取餐地点"))
