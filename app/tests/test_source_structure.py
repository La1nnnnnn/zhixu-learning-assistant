from _support import TEMP
import unittest
from unittest.mock import patch
from source_structure import source_scopes, presentation_scopes
from retrieval_context import ContextBuilder


class SourceScopeTests(unittest.TestCase):
    def setUp(self):
        self.path = TEMP / "guide.md"
        self.path.write_text("# Guide\nIntroduction\n## Storage\n### SQLite\nSQL facts\n### Chroma\nVector facts\n## Network\n### API\nNetwork facts\n```md\n# Not a heading\n```\n", encoding="utf-8")
        self.texts = {"Guide": "Introduction", "Guide / Storage / SQLite": "SQL facts",
                      "Guide / Storage / Chroma": "Vector facts", "Guide / Network / API": "Network facts"}
        self.scopes = source_scopes({"path": str(self.path)}, self.texts)

    def test_md_expands_siblings_within_parent(self):
        self.assertEqual(self.scopes["Guide / Storage / SQLite"]["locations"], ["Guide / Storage / SQLite", "Guide / Storage / Chroma"])

    def test_md_does_not_include_other_chapter(self):
        self.assertNotIn("Guide / Network / API", self.scopes["Guide / Storage / SQLite"]["locations"])

    def test_book_intro_is_not_whole_book(self):
        self.assertEqual(self.scopes["Guide"]["locations"], ["Guide"])

    def test_fenced_heading_is_ignored(self):
        self.assertFalse(any("Not a heading" in scope["heading_path"] for scope in self.scopes.values()))

    def test_repeated_parent_remains_ambiguous(self):
        path = TEMP / "duplicate.md"
        path.write_text("# Book\n## Repeat\n### One\nA\n## Repeat\n### Two\nB\n", encoding="utf-8")
        scopes = source_scopes({"path": str(path)}, {"Book / Repeat / One": "A", "Book / Repeat / Two": "B"})
        self.assertEqual(scopes, {})

    def test_missing_source_keeps_position_fallback(self):
        self.assertEqual(source_scopes({"path": str(TEMP / "absent.md")}, self.texts), {})

    def test_invalid_ppt_keeps_position_fallback(self):
        path = TEMP / "invalid.pptx"; path.write_bytes(b"synthetic-invalid")
        self.assertEqual(source_scopes({"path": str(path)}, {"幻灯片 1": "saved text"}), {})

    def test_ppt_title_range_ends_before_next_title(self):
        path = TEMP / "titles.pptx"; path.write_bytes(b"fixture")
        texts = {"幻灯片 1": "Storage", "幻灯片 2": "image text " * 40, "幻灯片 3": "body", "幻灯片 4": "Network", "幻灯片 5": "body"}
        with patch("source_structure._slide_titles", return_value={1: "Storage", 2: "image text", 4: "Network"}):
            scopes = presentation_scopes(path, texts)
        self.assertEqual(scopes["幻灯片 1"]["locations"], ["幻灯片 1", "幻灯片 2", "幻灯片 3"])
        self.assertNotIn("幻灯片 2", scopes)

    def test_context_never_reads_another_file(self):
        docs = {"one": {"id": "one", "name": "guide.md", "path": str(self.path)}, "two": {"id": "two", "name": "other.md", "path": str(self.path)}}
        chunks = [{"id": "one-0", "text": "SQL facts", "location": "Guide / Storage / SQLite", "kind": "native"},
                  {"id": "one-1", "text": "Vector facts", "location": "Guide / Storage / Chroma", "kind": "native"}]
        with patch("retrieval_context.allrows", return_value=chunks) as rows:
            section = ContextBuilder(docs).section("one", "Guide / Storage / SQLite")
        rows.assert_called_once()
        self.assertEqual(rows.call_args.args[1], ("one",))
        self.assertIn("SQL facts", section["text"])
        self.assertIn("Vector facts", section["text"])

    def test_docx_existing_chapter_boundary_preserved(self):
        docs = {"doc": {"name": "fixture.docx", "path": "unused"}}
        structure = {"units": [{"location": "段落 1", "heading_level": 1, "section": "段落 1", "heading_path": "Policy"},
                               {"location": "段落 2", "heading_level": None, "section": "段落 1", "heading_path": "Policy"},
                               {"location": "段落 3", "heading_level": 1, "section": "段落 3", "heading_path": "Other"}]}
        chunks = [{"id": "doc-0", "text": "Policy", "location": "段落 1", "kind": "native"},
                  {"id": "doc-1", "text": "Target body", "location": "段落 2", "kind": "native"},
                  {"id": "doc-2", "text": "Other body", "location": "段落 3", "kind": "native"}]
        with patch("retrieval_context.allrows", return_value=chunks), patch("retrieval_context.structure_for", return_value=structure):
            value = ContextBuilder(docs).section("doc", "段落 1")
        self.assertIn("Target body", value["text"])
        self.assertNotIn("Other body", value["text"])
