"""T30 freeze integrity and rehearsal/research separation."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.research_release import readiness, run_paths, sha, snapshot, verify


class ResearchReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.write("config/generation-m1.json", '{"model":"example-model"}')
        self.write("generation/rag_generation/prompts/m1.vi.txt", "Frozen prompt")
        self.write("retrieval/index/hci-dsa-v1/collection.json", '{"indexes":[]}')
        self.manifest = snapshot(self.root)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_model_prompt_and_runtime_drift_are_detected(self):
        self.assertEqual(verify(self.root, self.manifest), [])
        self.write("config/generation-m1.json", '{"model":"changed"}')
        self.write("generation/rag_generation/prompts/new.vi.txt", "Extra prompt")
        self.write("retrieval/index/hci-dsa-v1/collection.json", '{"indexes":["changed"]}')
        problems = verify(self.root, self.manifest)
        for value in ("generation-m1.json", "new.vi.txt", "collection.json"):
            self.assertTrue(any(value in issue for issue in problems), problems)

    def test_rehearsal_outputs_never_change_frozen_inputs_or_overlap_research(self):
        rehearsal = run_paths(self.root, "rehearsal", "run-01")
        research = run_paths(self.root, "research", "run-01")
        self.assertNotEqual(rehearsal["database"], research["database"])
        self.assertNotEqual(rehearsal["runtime"], research["runtime"])
        self.write("data/rehearsal/run-01/rag-runtime/queries/result.json", "{}")
        self.assertEqual(verify(self.root, self.manifest), [])
        for run_id in ("../research", "a/b", "", "a" * 65):
            with self.assertRaises(ValueError):
                run_paths(self.root, "rehearsal", run_id)

    def test_compatible_check_allows_environment_changes_but_still_checks_files(self):
        actual = {**self.manifest, "environment": {"python": "3.10.11"}}
        self.assertTrue(verify(self.root, self.manifest, actual=actual))
        self.assertEqual(verify(self.root, self.manifest, actual=actual, check_environment=False), [])
        actual["files"] = {}
        self.assertTrue(verify(self.root, self.manifest, actual=actual, check_environment=False))

    def test_missing_pilot_forms_and_team_rehearsal_block_research(self):
        problems = readiness(self.root, self.manifest, {"approvals": {}, "inputs": {}})
        for label in ("T24", "T28", "Team rehearsal", "Pilot blocker"):
            self.assertTrue(any(label in issue for issue in problems), problems)

    def test_readiness_requires_reports_for_the_exact_release_and_unchanged_references(self):
        path = self.write("docs/report.json", json.dumps({"passed": True, "release_id": self.manifest["release_id"]}))
        reference = {"path": "docs/report.json", "sha256": sha(path)}
        approval = {"confirmed_by": "fixture", "confirmed_on": "2026-11-28", "evidence": "test fixture only"}
        handoff = {"inputs": {"T24": reference, "T28": reference}, "approvals": {
            "quiz_answer_key": approval, "adaptation_policy": approval},
            "team_rehearsal": {"confirmed_by": "fixture", "form_and_metrics_reconciled": True, "evidence": reference},
            "verification": {key: reference for key in ("regression", "live_http", "live_browser")}, "unresolved_blockers": []}
        self.assertEqual(readiness(self.root, self.manifest, handoff), [])
        path.write_text('{"passed":false}', encoding="utf-8")
        self.assertTrue(readiness(self.root, self.manifest, handoff))
