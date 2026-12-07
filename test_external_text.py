"""Проверки на искусственных данных. Для запуска серверы не нужны."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import corpus
import dailymed
import harness
import mcp_client
import rag
from external_text import after_external_read, ExternalTextError


EMAIL = "audit@example.invalid"
SET_ID = "00000000-0000-4000-8000-000000000001"


class ExternalTextTests(unittest.TestCase):
    def test_nested_fields(self):
        samples = [
            {"table": [{EMAIL: "ячейка"}]},
            {"references": [{"section": EMAIL}]},
            {"text": "a" * 30001},
        ]
        for sample in samples:
            with self.subTest(sample=list(sample)), self.assertRaises(ExternalTextError):
                after_external_read(sample)
        safe = {"table": [{"NDC": "0088-2220-33"}], "version": 36}
        self.assertEqual(after_external_read(safe), safe)

    def test_catalogue_and_trace(self):
        response = Mock(status_code=200)
        response.json.return_value = {"data": [{
            "title": "APIXABAN " + EMAIL, "setid": SET_ID,
            "spl_version": 1, "published_date": "2026-01-01",
        }]}
        with tempfile.TemporaryDirectory() as temp, patch.object(rag, "DATA", Path(temp)):
            state = harness.start("проверка")
            state["queue"] = [("lookup_dailymed", {"drug": "apixaban"})]
            with patch.object(dailymed.requests, "get", return_value=response) as request:
                harness.run(state)
                request.assert_not_called()  # Сначала пользователь даёт разрешение.
                harness.run(state, True)
            self.assertIsNone(state["answer"])
            self.assertNotIn("options", state)
            self.assertIn("электронной почты", state["stop"])
            path = next((Path(temp) / "traces").glob("*.jsonl"))
            log = path.read_text(encoding="utf-8")
            self.assertNotIn(EMAIL, log)
            self.assertEqual(json.loads(log.splitlines()[-1]), state["trace"][-1])

    def test_xml_heading_before_section_selection(self):
        response = Mock()
        response.content = f"""
        <document xmlns="urn:hl7-org:v3"><setId root="{SET_ID}"/><versionNumber value="1"/>
          <section><code code="demo"/><title>3 {EMAIL}</title><text><paragraph>Safe body</paragraph></text></section>
        </document>""".encode()
        record = {"set_id": SET_ID, "version": 1, "title": "APIXABAN"}
        with patch.object(dailymed.requests, "get", return_value=response), self.assertRaises(ExternalTextError):
            dailymed.download("apixaban", "label", record)

    def test_archived_catalogue_of_sections(self):
        row = {"id": "lantus-v36-section-label-1-0", "section": EMAIL, "text": "Safe body"}
        with patch.object(corpus.requests, "get", return_value=Mock(content=b"zip")), patch.object(corpus, "extract", return_value=[row]):
            with self.assertRaises(ExternalTextError):
                corpus.fetch_section("Lantus", "label")

    def test_final_trace_check(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(rag, "DATA", Path(temp)):
            state = harness.start("проверка")
            harness.record_step(state, "catalog", {}, {"unexpected": EMAIL})
            self.assertEqual(state["trace"][-1]["result"], {})
            path = next((Path(temp) / "traces").glob("*.jsonl"))
            self.assertNotIn(EMAIL, path.read_text(encoding="utf-8"))

    def test_mcp_reply(self):
        reply = Mock(is_error=False, structured_content={"references": [{"section": EMAIL}]})
        with self.assertRaises(ExternalTextError):
            mcp_client.read_reply(reply)

    def test_model_reply_with_escaped_email(self):
        # В JSON символ @ может быть записан как код Unicode.
        content = json.dumps({"title": EMAIL}).replace("@", r"\u0040")
        response = Mock()
        response.json.return_value = {"choices": [{"message": {"content": content}}]}
        with patch.object(rag.requests, "post", return_value=response), self.assertRaises(ExternalTextError):
            rag.structured("example", {}, "test", {})


if __name__ == "__main__":
    unittest.main()
