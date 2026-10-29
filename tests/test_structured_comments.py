import copy
import hashlib
import json
import unittest
from pathlib import Path

import test_publication
import test_hybrid_policy
from uer_publication import PublicationError
from uer_publication.service import validate_plan
from uer_state.validation import canonical_bytes


def communication(language="ru"):
    if language == "en":
        return {"language": "en", "category": "Accessibility",
                "title": "Incorrect `aria-expanded` on mobile",
                "problem": "The trigger reports a collapsed state for an open dialog.",
                "condition": "`mobile=true` and `open=true`.",
                "actual": "`aria-expanded=false`; the controlled content exists.",
                "expected": "`aria-expanded` reflects the open controlled content.",
                "impact": "The DOM exposes contradictory accessibility state.",
                "change": "Synchronize `aria-expanded` with the controlled content.",
                "constraints": ["Preserve the desktop behavior and bottom-sheet flow."],
                "acceptance_criteria": ["Check `aria-expanded` in mobile open/closed states and on desktop."],
                "limitations": ["Screen-reader output was not tested.",
                                "Full Vitest, verify:ci and browser E2E were not run in the original assessment."]}
    return {"language": "ru", "category": "Accessibility",
            "title": "Некорректный `aria-expanded` на мобильном устройстве",
            "problem": "Триггер сообщает о закрытом содержимом при открытом диалоге.",
            "condition": "При `mobile=true` и `open=true`.",
            "actual": "`aria-expanded=false`, хотя управляемое содержимое присутствует.",
            "expected": "`aria-expanded` отражает открытое управляемое содержимое.",
            "impact": "DOM передаёт противоречивое состояние доступности.",
            "change": "Синхронизировать `aria-expanded` с управляемым содержимым.",
            "constraints": ["Сохранить поведение desktop и открытие bottom-sheet."],
            "acceptance_criteria": ["Проверить `aria-expanded` для mobile open/closed и desktop."],
            "limitations": ["Вывод screen reader не проверялся.",
                            "Полный Vitest, verify:ci и browser E2E не запускались в исходной проверке."]}


class StructuredCommentTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_publication.PublicationTests()
        self.fixture.setUp()
        historical = json.loads((Path(__file__).parent / "fixtures/uer-f0001.json").read_text())
        self.value = copy.deepcopy(self.fixture.value)
        self.finding = historical["finding"]
        self.finding["comment"] = communication()
        self.value["findings"] = [self.finding]
        self.value["coverage"] = historical["coverage"]
        self.path = self.finding["location"]["file"]
        self.fixture.source["diff"]["files"][0].update(old_path=self.path, new_path=self.path)
        self.proposal = {"finding_id": "F-0001", "side": "new", "line": 39,
                         "old_path": self.path, "new_path": self.path}

    def plan(self, language=None):
        state = self.fixture.repo.validate_snapshot(self.value)
        return self.fixture.planner.plan(state, self.fixture.source,
                {(self.path, self.path): '@@ -39 +39 @@\n-:aria-expanded="open"\n+:aria-expanded="open && !mobile"'},
                [self.proposal], comment_language=language)

    def test_russian_required_fix_uses_validated_fields_and_preserves_identifiers(self):
        body = self.plan()["items"][0]["body"]
        for text in ("F-0001", "P2", "Required Fix", "verified", self.path + ":39",
                     "**Фактически:** " + self.finding["comment"]["actual"],
                     "**Ожидается:** " + self.finding["comment"]["expected"],
                     "2/2 passed", "Вывод screen reader не проверялся."):
            self.assertIn(text, body)
        self.assertNotIn('"schema_version"', body)
        self.assertNotIn("Potential issue here", body)
        self.assertNotIn("FileNoteBackend", body)  # state-storage coverage is unrelated to this defect

    def test_english_and_language_mismatch(self):
        self.finding["comment"] = communication("en")
        with self.assertRaises(PublicationError): self.plan()
        body = self.plan("en")["items"][0]["body"]
        self.assertIn("**Actual:** " + self.finding["comment"]["actual"], body)
        self.assertIn("**Expected:** " + self.finding["comment"]["expected"], body)
        self.assertIn("Acceptance criteria", body)

    def test_missing_unverified_placeholder_and_free_body_are_not_planned(self):
        for mutation in (lambda f: f.pop("comment"),
                         lambda f: f.update(evidence_level="derived"),
                         lambda f: f.update(evidence_refs=[]),
                         lambda f: f["comment"].update(impact="Please fix this."),
                         lambda f: f["comment"].update(condition=" ")):
            with self.subTest(mutation=mutation):
                previous = copy.deepcopy(self.finding)
                mutation(self.finding)
                try:
                    with self.assertRaises((PublicationError, ValueError)): self.plan()
                finally:
                    self.finding.clear(); self.finding.update(previous)
        self.proposal["body"] = "Invented final comment"
        with self.assertRaises(PublicationError): self.plan()

    def test_language_claim_and_duplicate_sections_do_not_bypass_quality_gate(self):
        self.finding["comment"]["impact"] = "The operation cannot be completed."
        with self.assertRaises(PublicationError): self.plan()
        self.finding["comment"]["impact"] = self.finding["comment"]["problem"]
        with self.assertRaises(PublicationError): self.plan()

    def test_unsafe_and_oversized_content_is_rejected(self):
        self.finding["comment"]["problem"] += " glpat-sensitive"
        with self.assertRaises(ValueError): self.plan()
        self.finding["comment"]["problem"] = communication()["problem"]
        self.finding["comment"]["acceptance_criteria"] = ["Проверка " + str(i) + "я" * 900 for i in range(5)]
        with self.assertRaisesRegex(PublicationError, "too long"): self.plan()

    def test_recommendation_is_compact_and_advisory(self):
        self.finding["disposition"] = "Recommended"
        self.value["coverage"] = {key: [] for key in self.value["coverage"]}
        self.finding["evidence_refs"] = ["source:AppDisclosure.vue:39"]
        body = self.plan()["items"][0]["body"]
        self.assertIn("Предлагаемое улучшение", body)
        self.assertNotIn("Обязательное исправление", body)
        self.assertLess(len(body), 1800)

    def test_fingerprint_changes_with_validated_text_but_old_plan_stays_valid(self):
        first = self.plan()
        before = copy.deepcopy(first)
        self.finding["comment"]["impact"] += " Проверить семантику DOM."
        second = self.plan()
        self.assertNotEqual(first["items"][0]["fingerprint"], second["items"][0]["fingerprint"])
        self.assertNotEqual(first["plan_digest"], second["plan_digest"])
        self.assertEqual(first, before)
        validate_plan(first); validate_plan(second)

    def test_structured_reply_and_locale_change_do_not_duplicate(self):
        fixture = test_hybrid_policy.HybridTests(); fixture.setUp()
        record = fixture._resolution_record()
        fixture.policy["actions"]["reply_to_discussion"] = "automatic"
        fixture.executor().reply_to_discussion(record["id"], 388, 6236)
        body = fixture.gateway.discussions[0]["notes"][-1]["body"]
        for text in ("F-0001", record["git_snapshot"]["head_sha"], "fixed_verified",
                     "Проверки", "Ограничения", record["id"]):
            self.assertIn(text, body)
        fixture.policy["comment_language"] = "en"
        self.assertEqual(fixture.executor().reply_to_discussion(record["id"], 388, 6236)["status"], "ALREADY_REPLIED")
        self.assertEqual(fixture.gateway.replies, 1)

    def test_configured_english_reply(self):
        fixture = test_hybrid_policy.HybridTests(); fixture.setUp()
        record = fixture._resolution_record()
        fixture.policy["actions"]["reply_to_discussion"] = "automatic"
        fixture.policy["comment_language"] = "en"
        fixture.executor().reply_to_discussion(record["id"], 388, 6236)
        body = fixture.gateway.discussions[0]["notes"][-1]["body"]
        self.assertIn("Reviewed commit", body)
        self.assertIn("Individual criteria were not recorded", body)
        self.assertIn("fixed_verified", body)
        self.assertNotIn("Проверки", body)

    def test_legacy_reply_is_recognized_without_rewriting(self):
        fixture = test_hybrid_policy.HybridTests(); fixture.setUp()
        record = fixture._resolution_record()
        fixture.policy["actions"]["reply_to_discussion"] = "automatic"
        legacy = ("UER technical review: Fixed and verified. Evidence: source:verified.\n\n"
                  f"<!-- UER-RES/v1:{record['id']} -->")
        fixture.gateway.discussions[0]["notes"].append({"id": 901, "body": legacy,
                  "author": {"id": 83}, "updated_at": "2026-10-29T11:00:00Z", "resolved": False})
        result = fixture.executor().reply_to_discussion(record["id"], 388, 6236)
        self.assertEqual(result, {"status": "ALREADY_REPLIED", "note_id": 901})
        self.assertEqual(fixture.gateway.replies, 0)

    def test_historical_state_and_publication_plan_keep_original_digests(self):
        legacy = json.loads((Path(__file__).parent / "fixtures/uer-f0001-legacy-plan.json").read_text())
        frozen = copy.deepcopy(legacy)
        validate_plan(legacy)
        self.assertEqual(legacy["plan_digest"], "c2f675317a3598a337ac74c07f791c58f93e0cfd6431fe3c4c1350cd597fbd3a")
        self.assertEqual(legacy["items"][0]["fingerprint"], "80dd4332883b66c61001182fed83342290313de37ecc025d099e1a6a756ee366")
        self.assertEqual(legacy, frozen)
        self.finding.pop("comment")
        self.fixture.repo.validate_snapshot(self.value)
        self.finding["discussion_id"] = "fad8a76cd161797aef2bb45b524ed3b7fe3cabd0"
        # Already published historical findings are skipped without reformatting.
        self.assertEqual(self.plan()["items"][0]["status"], "ALREADY_PUBLISHED")

    def test_publisher_rejects_rehashed_text_outside_validated_finding(self):
        fixture = test_publication.PublicationTests(); fixture.setUp()
        plan = fixture.plan()
        item = plan["items"][0]
        item["body"] = "Potential issue here."
        payload = {key: value for key, value in item.items() if key not in {
            "fingerprint", "status", "reason", "action", "existing_discussion_id", "approval_reference"}}
        payload.update({key: plan[key] for key in ("project_id", "mr_iid", "review_id", "git_snapshot")})
        item["fingerprint"] = hashlib.sha256(canonical_bytes(payload)).hexdigest()
        plan["plan_digest"] = hashlib.sha256(canonical_bytes({key: value for key, value in plan.items()
                                                            if key != "plan_digest"})).hexdigest()
        validate_plan(plan)
        self.assertEqual(fixture.publish(plan)[0]["status"], "FAILED")
        self.assertEqual(fixture.gateway.posts, 0)

    def test_changed_structured_finding_requires_a_new_plan(self):
        fixture = test_publication.PublicationTests(); fixture.setUp()
        plan = fixture.plan()
        value = copy.deepcopy(fixture.value)
        value.update(iteration=2, parent_snapshot_id=fixture.state.snapshot_id,
                     snapshot_id="updated-comment", review_id="updated-comment")
        value["findings"][0]["comment"]["impact"] += " Повторная оценка последствий."
        fixture.repo.save_snapshot(value)
        self.assertEqual(fixture.publish(plan)[0]["status"], "FAILED")
        self.assertEqual(fixture.gateway.posts, 0)
