"""Use real in-memory documents to check the admin-to-index contract."""
from io import BytesIO
import unittest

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
