"""Проверки, отделяющие цитату о веществе от упоминания целой группы."""
import runpy
import unittest

from corpus import ROOT, documents
from harness import grounded

find = runpy.run_path(str(ROOT / "skills/find-drug-interactions/scripts/find_interaction.py"))["run"]


class DrugInteractionsTest(unittest.TestCase):
    def test_selected_revision(self):
        row = next(r for r in documents() if r["id"] == "humalog-v87-section-7")
        answer = find(row, "флуоксетином")
        self.assertEqual(answer["match"], "direct")
        self.assertTrue(grounded(answer, row))
        self.assertFalse(grounded(answer, {"blocks": ["A different source"]}))

    def test_group_requires_a_documented_mapping(self):
        row = {"blocks": ["NSAIDs are mentioned in this example."]}
        answer = find(row, "ибупрофеном")
        self.assertEqual(answer["match"], "class")
        self.assertTrue(answer["class_source"])
        self.assertEqual(find(row, "unlisted")["status"], "not_found")

    def test_direct_match_has_priority(self):
        row = {"blocks": ["Example with ibuprofen.", "Example with NSAIDs."]}
        self.assertEqual(find(row, "ibuprofen")["interaction_quotes"], [row["blocks"][0]])
        self.assertEqual(find(row, "ibu")["status"], "not_found")
