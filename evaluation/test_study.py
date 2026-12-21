"""Protocol checks. No expectations depend on the packer's current score."""

import json
import unittest
from collections import Counter

from docket import evidence

from . import study
from .corpus import BUDGETS, build, cases


class FrozenInputs(unittest.TestCase):
    def test_digests(self):
        frozen = study.verify()
        self.assertEqual(frozen["cases"], 240)
        self.assertEqual(frozen["required_sentences"], 480)

    def test_initial_observations(self):
        path = study.LOCK.with_name("initial-misses.json")
        record = json.loads(path.read_text(encoding="utf8"))
        self.assertEqual(
            record["manifest"], json.loads(study.LOCK.read_text(encoding="utf8"))
        )
        missing = record["missing_by_budget"]
        self.assertEqual(set(missing), {str(b) for b in BUDGETS})
        for rows in missing.values():
            for name, labels in rows.items():
                family, lang, index = name.split("-")
                case = build(family, lang, int(index))
                self.assertEqual(name, case.name)
                self.assertTrue(labels)
                self.assertEqual(len(labels), len(set(labels)))
                self.assertLessEqual(set(labels), case.required.keys())

    def test_unique_sentences_and_working_set(self):
        names = set()
        for case in cases():
            with self.subTest(case=case.name):
                self.assertNotIn(case.name, names)
                names.add(case.name)
                text = "\n".join(
                    [
                        *case.docs.values(),
                        *(h.text for h in case.history),
                        *(t.content for t in case.conversation),
                    ]
                )
                self.assertGreater(len(text.encode("utf8")), max(BUDGETS))
                for label, fact in case.required.items():
                    self.assertEqual(text.count(fact), 1, label)
                    self.assertNotIn(fact, case.message)

    def test_paired_translations(self):
        en = build("ledger", "en", 11)
        zh = build("ledger", "zh", 11)

        def positions(case):
            return [
                (name, index, line.split(" | ")[0])
                for name, body in case.docs.items()
                for index, line in enumerate(body.splitlines())
                if line in case.required.values()
            ]

        self.assertEqual(len(positions(en)), 4)
        self.assertEqual(positions(en), positions(zh))
        self.assertNotEqual(en.message, zh.message)


class Protocol(unittest.TestCase):
    def test_bm25_prefers_rare_match_and_keeps_ties(self):
        def passage(key, text):
            return evidence.Block(
                key, "doc", text, Counter(evidence.tokens(text)), "file", 1, 1
            )

        frequent = passage("a", "copper pipe")
        rare = passage("b", "zinc pipe")
        tied = passage("c", "copper pipe")
        pool = [frequent, rare, tied]
        self.assertEqual(study.bm25(pool, "copper zinc"), [rare, frequent, tied])
        self.assertEqual(study.bm25(pool, "absent"), pool)
        room = len(rare.render().encode())
        self.assertEqual(study.fit(pool, room), rare.render())

    def test_multibyte_cut(self):
        raw = "甲乙丙丁戊己庚".encode()
        for budget in range(len(raw) + 1):
            for both in (True, False):
                text = study.clip(raw, budget, both=both)
                self.assertLessEqual(len(text.encode()), budget)
                self.assertNotIn("\ufffd", text)
        self.assertEqual(study.clip(raw, 7, both=True), "甲\n庚")

    def test_repeated_and_partial_evidence(self):
        facts = {"before": "One box.", "after": "Two boxes."}
        result = study.measure("One box. One box. Two box", facts, 50)
        self.assertEqual(result["missing"], ["after"])
        with self.assertRaises(ValueError):
            study.measure("甲乙", {}, 5)

    def test_paired_metric(self):
        hit, miss = {"missing": [], "bytes": 3}, {"missing": ["b"], "bytes": 2}
        rows = [
            {"required": 2, "methods": {"docket": d, "head": h}}
            for d, h in [
                (hit, hit),
                (miss, miss),
                (miss, hit),
                (hit, miss),
                (hit, miss),
            ]
        ]
        self.assertEqual(
            study.stats(rows, "head"),
            {
                "complete": 2,
                "cases": 5,
                "sentences": 7,
                "total": 10,
                "mean_bytes": 2.4,
                "docket_only": 2,
                "baseline_only": 1,
                "ties": 2,
            },
        )

    def test_all_methods_and_budgets(self):
        rows = list(study.evaluate(build("followup", "zh", 3)))
        self.assertEqual([r["budget"] for r in rows], list(BUDGETS))
        for row in rows:
            self.assertEqual(tuple(row["methods"]), study.METHODS)
            for method in row["methods"].values():
                self.assertGreater(method["bytes"], 0)
                self.assertLessEqual(method["bytes"], row["budget"])
                self.assertLessEqual(len(method["missing"]), row["required"])


if __name__ == "__main__":
    unittest.main()
