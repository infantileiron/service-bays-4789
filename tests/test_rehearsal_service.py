from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter

from app.domain.contracts import story_rehearsal_payload
from app.errors import Conflict, Forbidden
from tests.support import EDITOR, PUBLISHER, VIEWER, CatalogCase

OUTAGE_BAY_25 = {"command": "confirm_outage",
                 "payload": {"id": "OUT-200", "bay": "BAY-25", "start": 420, "end": 600,
                             "reason": "Pump deck closed for inspection walk-through"}}


class RehearsalServiceTests(CatalogCase):
    def setUp(self):
        super().setUp()
        self.generation = self.seed()

    def rehearse(self, actor=EDITOR):
        return self.catalog.rehearsal(actor, story_rehearsal_payload())

    def test_rehearsal_reports_accurate_hits_and_pending(self):
        report = self.rehearse()
        self.assertEqual(report["total"], 90)
        self.assertEqual(report["hits"], 60)
        self.assertEqual(report["pending_width"], 15)
        self.assertEqual(report["non_hits"], 15)
        self.assertEqual(report["recommendation"]["table"], "new")
        self.assertEqual(report["recommendation"]["phone_checks"], 15)
        self.assertEqual(len(report["cases"]), 90)

    def test_viewer_cannot_rehearse_and_editor_cannot_activate(self):
        with self.assertRaises(Forbidden):
            self.catalog.rehearsal(VIEWER, story_rehearsal_payload())
        rehearsal = self.rehearse()
        with self.assertRaises(Forbidden):
            self.catalog.activate_table(
                EDITOR, {"rehearsal_id": rehearsal["rehearsal_id"], "table": "new"}, "key-1")

    def test_activate_new_table_records_15_phone_checks(self):
        rehearsal = self.rehearse()
        result = self.catalog.activate_table(
            PUBLISHER, {"rehearsal_id": rehearsal["rehearsal_id"], "table": "new"}, "enable-new")
        self.assertEqual(result["active_table"], "new")
        self.assertEqual(result["phone_checks"], 15)
        # 值班室仍能查到当时实际采用的班表和电话核位车数。
        decision = self.catalog.schedule(PUBLISHER)
        self.assertEqual(decision["active_table"], "new")
        self.assertEqual(decision["phone_checks"], 15)

    def test_old_table_activation_needs_zero_phone_checks(self):
        rehearsal = self.rehearse()
        result = self.catalog.activate_table(
            PUBLISHER, {"rehearsal_id": rehearsal["rehearsal_id"], "table": "old"}, "keep-old")
        self.assertEqual(result["active_table"], "old")
        self.assertEqual(result["phone_checks"], 0)

    def test_retry_after_disconnect_does_not_add_a_second_switch(self):
        rehearsal = self.rehearse()
        body = {"rehearsal_id": rehearsal["rehearsal_id"], "table": "new"}
        first = self.catalog.activate_table(PUBLISHER, body, "retry-key")
        # 断线后原单重试：幂等回读同一结果，不新增一次换表。
        second = self.catalog.activate_table(PUBLISHER, body, "retry-key")
        self.assertEqual(second, first)
        self.assertEqual(second["active_table"], "new")
        self.assertEqual(second["phone_checks"], 15)
        events = [event for event in self.catalog.events(PUBLISHER)
                  if event["action"] == "activate_table"]
        self.assertEqual(len(events), 1)
        # 换内容必须换键。
        with self.assertRaises(Conflict):
            self.catalog.activate_table(
                PUBLISHER, {"rehearsal_id": rehearsal["rehearsal_id"], "table": "old"}, "retry-key")
        # 换键再启也被拒绝：一个班只能换一次表。
        with self.assertRaises(Conflict):
            self.catalog.activate_table(PUBLISHER, body, "another-key")

    def test_concurrent_identical_activations_switch_only_once(self):
        rehearsal = self.rehearse()
        body = {"rehearsal_id": rehearsal["rehearsal_id"], "table": "new"}
        gate = Barrier(4)

        def activate(_):
            gate.wait(timeout=5)
            return self.catalog.activate_table(PUBLISHER, body, "shared-enable")

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(activate, range(4)))
        # 相同原单并发：共享同一次换表，所有调用读回同一班表，不产生重复切换。
        self.assertEqual({row["active_table"] for row in results}, {"new"})
        self.assertEqual(results, [results[0]] * 4)
        events = [event for event in self.catalog.events(PUBLISHER)
                  if event["action"] == "activate_table"]
        self.assertEqual(len(events), 1)
        self.assertEqual(self.catalog.schedule(PUBLISHER)["phone_checks"], 15)

    def test_outage_before_activation_invalidates_rehearsal_even_if_hits_unchanged(self):
        rehearsal = self.rehearse()
        before_hits = rehearsal["hits"]
        outage = {**OUTAGE_BAY_25, "expected_generation": self.generation}
        self.edit("operate", outage, "outage-25")
        # BAY-25 不是任何试车单的首选，命中张数不变，但发布已变化，旧预演必须失效。
        fresh = self.rehearse()
        self.assertEqual(fresh["hits"], before_hits)
        with self.assertRaisesRegex(Conflict, "stale"):
            self.catalog.activate_table(
                PUBLISHER, {"rehearsal_id": rehearsal["rehearsal_id"], "table": "new"}, "late-enable")
        # 重新预演后启用成功。
        activated = self.catalog.activate_table(
            PUBLISHER, {"rehearsal_id": fresh["rehearsal_id"], "table": "new"}, "fresh-enable")
        self.assertEqual(activated["active_table"], "new")

    def test_five_dispatchers_concurrent_rehearsal_p95_under_120ms(self):
        payload = story_rehearsal_payload()
        workers, per_worker = 5, 18  # 五名调度员并发分掉 90 张单的预演
        gate = Barrier(workers)
        timings = []

        def dispatch(_):
            gate.wait(timeout=5)
            local = []
            for _ in range(per_worker):
                start = perf_counter()
                self.catalog.rehearsal(EDITOR, payload)
                local.append(perf_counter() - start)
            return local

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for batch in pool.map(dispatch, range(workers)):
                timings.extend(batch)
        self.assertEqual(len(timings), 90)
        ordered = sorted(timings)
        p95 = ordered[round(0.95 * len(ordered)) - 1]
        self.assertLess(p95, 0.12)

    def test_activation_requires_known_rehearsal(self):
        with self.assertRaises(Exception):
            self.catalog.activate_table(PUBLISHER, {"rehearsal_id": 999, "table": "new"}, "missing")
