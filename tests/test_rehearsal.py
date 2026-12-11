from unittest import TestCase

from app.domain.contracts import RECORDS, story_rehearsal_payload
from app.domain.rehearsal import (DEFAULT_PHONE_CAPACITY, NO_SLOT, Sheet, actual_bay, classify,
                                  parse_sheets, phone_checks_for, recommend, run_rehearsal)

BAYS = sorted((row for row in RECORDS if row.get("kind") == "bay" and row.get("state") == "open"),
              key=lambda row: row["id"])


class RehearsalDomainTests(TestCase):
    def test_story_90_sheets_reports_60_hits_and_15_pending_not_90(self):
        report = run_rehearsal(story_rehearsal_payload(), RECORDS)
        self.assertEqual(report["total"], 90)
        self.assertEqual(report["hits"], 60)              # 只有真正排进预期泊位才算命中
        self.assertEqual(report["pending_width"], 15)     # 漏填车宽的待补单不计命中
        self.assertEqual(report["non_hits"], 15)
        self.assertEqual(report["breakdown"]["too_wide"], 15)
        self.assertNotEqual(report["hits"], 90)

    def test_missing_width_is_always_pending_and_not_a_hit(self):
        sheet = Sheet("S-1", NO_SLOT, None)
        result = classify(sheet, BAYS)
        self.assertEqual(result["outcome"], "pending_width")
        self.assertFalse(result["hit"])
        self.assertIsNone(result["actual"])

    def test_supplied_narrow_width_places_but_mismatch_is_not_a_hit(self):
        # 预计无位，补的车宽够窄实际排进泊位：试过但与单上预计不符，不算命中。
        placed = classify(Sheet("S-2", NO_SLOT, 310), BAYS)
        self.assertEqual(placed["outcome"], "placed_after_width")
        self.assertFalse(placed["hit"])
        self.assertIn(placed["actual"], {"BAY-17", "BAY-22", "BAY-25"})
        # 补的车宽仍太宽、确实无位：与预计一致，算命中。
        no_slot = classify(Sheet("S-3", NO_SLOT, 400), BAYS)
        self.assertEqual(no_slot["outcome"], "hit")
        self.assertTrue(no_slot["hit"])
        self.assertEqual(no_slot["actual"], NO_SLOT)

    def test_too_wide_for_preferred_lands_elsewhere_or_nowhere_without_hit(self):
        different = classify(Sheet("S-4", "BAY-30", 310), BAYS)
        self.assertEqual(different["outcome"], "different_bay")
        self.assertNotEqual(different["actual"], "BAY-30")
        self.assertFalse(different["hit"])
        too_wide = classify(Sheet("S-5", "BAY-17", 345), BAYS)
        self.assertEqual(too_wide["outcome"], "too_wide")
        self.assertEqual(too_wide["actual"], NO_SLOT)

    def test_recommendation_prefers_new_table_when_duty_room_absorbs_calls(self):
        report = run_rehearsal(story_rehearsal_payload(), RECORDS)
        advice = recommend(report, DEFAULT_PHONE_CAPACITY)
        self.assertEqual(advice["table"], "new")
        self.assertEqual(advice["phone_checks"], 15)
        self.assertEqual(advice["early_start_minutes"], 30)
        # 接不下电话时退回旧表：零电话、放弃提前开工。
        fallback = recommend(report, 10)
        self.assertEqual(fallback["table"], "old")
        self.assertEqual(fallback["phone_checks"], 0)
        self.assertEqual(fallback["early_start_minutes"], 0)

    def test_phone_checks_follow_the_chosen_table(self):
        report = run_rehearsal(story_rehearsal_payload(), RECORDS)
        self.assertEqual(phone_checks_for("new", report), 15)
        self.assertEqual(phone_checks_for("old", report), 0)
        with self.assertRaises(ValueError):
            phone_checks_for("backup", report)

    def test_actual_bay_prefers_preferred_then_first_fitting(self):
        self.assertEqual(actual_bay(Sheet("S-6", "BAY-17", 310), BAYS), "BAY-17")
        self.assertEqual(actual_bay(Sheet("S-7", "BAY-30", 310), BAYS), "BAY-17")
        self.assertIsNone(actual_bay(Sheet("S-8", "BAY-17", None), BAYS))

    def test_parse_rejects_bad_sheets(self):
        with self.assertRaises(ValueError):
            parse_sheets({"sheets": []}, BAYS)
        with self.assertRaises(ValueError):
            parse_sheets({"sheets": [{"sheet_id": "S", "preferred": "BAY-999", "width_cm": 310}]}, BAYS)
        with self.assertRaises(ValueError):
            parse_sheets({"sheets": [{"sheet_id": "S", "preferred": "BAY-17", "width_cm": 99}]}, BAYS)
        with self.assertRaises(ValueError):
            parse_sheets({"sheets": [
                {"sheet_id": "DUP", "preferred": "BAY-17", "width_cm": 310},
                {"sheet_id": "DUP", "preferred": "BAY-17", "width_cm": 310}]}, BAYS)

    def test_unknown_preferred_bay_is_rejected(self):
        with self.assertRaises(ValueError):
            run_rehearsal({"sheets": [{"sheet_id": "S", "preferred": "GHOST"}]}, RECORDS)
