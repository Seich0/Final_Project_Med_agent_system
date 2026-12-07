import runpy
import unittest
from xml.etree import ElementTree as ET

from corpus import ROOT, extract_xml


class WarningFragmentTest(unittest.TestCase):
    def test_nested_heading_keeps_context_and_limits_quotes(self):
        # У некоторых SPL новый заголовок находится в конце предыдущего пункта.
        doc = ET.fromstring('''<document xmlns="urn:hl7-org:v3">
          <code code="34390-5"/><setId root="example"/><versionNumber value="3"/>
          <section><code code="34071-1"/><title>Warnings</title><text><list>
            <item>First warning.<paragraph><content styleCode="bold">Do not use</content></paragraph></item>
            <item>Condition A.<paragraph><content styleCode="bold">Ask a doctor before use</content></paragraph></item>
            <item>Condition B.</item></list></text></section></document>''')
        row, = extract_xml(doc, "example", 3, "example", True, "source", "4")
        overview, = extract_xml(doc, "example", 3, "example", True, "source", "label")
        self.assertEqual(row, overview)
        self.assertEqual(row["text"], "First warning.\n\nDo not use\nCondition A.\n\nAsk a doctor before use\nCondition B.")
        script = runpy.run_path(str(ROOT/"skills/find-contraindications/scripts/get_items.py"))
        result = script["run"](row)
        self.assertEqual(result["text"], row["text"])
        self.assertEqual(result["quotes"], ["Do not use\nCondition A."])
