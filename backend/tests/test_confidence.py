import itertools
import math
import random
import unittest

from app.modules.investigations.confidence import (
    ConfidenceDetail,
    _betainc,
    score_confidence,
)
from app.modules.investigations.verdict_policy import EvidenceSignal, assess_verdict


def sig(eid, stance, tier, group, *, fits=False, stale=None):
    return EvidenceSignal(eid, stance, tier, group, authority_fits_claim=fits, is_stale=stale)


def primary(eid, group, stance="SUPPORTS", **kw):
    return sig(eid, stance, "PRIMARY", group, fits=kw.pop("fits", True), **kw)


def news(eid, group, stance="SUPPORTS"):
    return sig(eid, stance, "REPUTABLE_REPORTING", group)


class WeightTests(unittest.TestCase):
    def test_single_fitting_primary_matches_contract_numbers(self) -> None:
        d = score_confidence("SETTLED_FACT", "SUPPORTED", [primary("a", "cbk.go.ke")])
        self.assertEqual(d.method, "logodds-v1")
        self.assertEqual(d.drivers[0]["weight"], 2.94)  # ln(0.95/0.05)
        self.assertEqual(d.p_true, 0.95)
        self.assertEqual((d.groups_for, d.groups_against), (1, 0))
        # one group: coverage 0.5 -> 50 + 45 * 0.5 = 72.5
        self.assertIn(d.score, (72, 73))

    def test_tier_weights(self) -> None:
        expected = {
            ("PRIMARY", True): 2.94,
            ("PRIMARY", False): 1.39,
            ("AUTHORITATIVE_REFERENCE", False): 2.20,
            ("REPUTABLE_REPORTING", False): 1.39,
            ("UNKNOWN", False): 0.41,
            ("SECONDARY_AGGREGATOR", False): 0.41,
        }
        for (tier, fits), weight in expected.items():
            d = score_confidence("X", "SUPPORTED", [sig("a", "SUPPORTS", tier, "g", fits=fits)])
            self.assertEqual(d.drivers[0]["weight"], weight, (tier, fits))

    def test_stale_statistic_halves_weight(self) -> None:
        fresh = score_confidence("STATISTICAL", "SUPPORTED", [primary("a", "g", stale=False)])
        stale = score_confidence("STATISTICAL", "SUPPORTED", [primary("a", "g", stale=True)])
        self.assertEqual(stale.drivers[0]["weight"], 1.47)
        self.assertLess(stale.p_true, fresh.p_true)
        self.assertIn("out of date", stale.drivers[0]["text"])

    def test_two_primary_groups_p_true(self) -> None:
        d = score_confidence(
            "SETTLED_FACT", "SUPPORTED", [primary("a", "g1"), primary("b", "g2")]
        )
        self.assertEqual(d.p_true, round(1 / (1 + math.exp(-2 * math.log(19))), 2))
        self.assertGreaterEqual(d.score, 80)

    def test_ineligible_items_are_ignored(self) -> None:
        noise = [
            sig("a", "SUPPORTS", "UNVERIFIED_SOCIAL", "s"),
            sig("b", "SUPPORTS", "FACT_CHECK", "f"),
            sig("c", "CONTEXT", "PRIMARY", "c", fits=True),
            sig("d", "UNRELATED", "PRIMARY", "d", fits=True),
            EvidenceSignal("e", "SUPPORTS", "PRIMARY", "e", retrieved=False),
            sig("f", "SUPPORTS", "PRIMARY", "unknown", fits=True),
            sig("g", "SUPPORTS", "PRIMARY", "", fits=True),
        ]
        d = score_confidence("SETTLED_FACT", "SUPPORTED", noise)
        self.assertIsNone(d.score)
        self.assertEqual((d.groups_for, d.groups_against, d.drivers), (0, 0, []))
        base = [primary("z", "real")]
        self.assertEqual(
            score_confidence("SETTLED_FACT", "SUPPORTED", base + noise),
            score_confidence("SETTLED_FACT", "SUPPORTED", base),
        )


class IndependenceTests(unittest.TestCase):
    def test_group_keeps_only_strongest_item(self) -> None:
        strong = primary("a", "agency")
        weak = news("b", "agency")
        d = score_confidence("SETTLED_FACT", "SUPPORTED", [weak, strong])
        self.assertEqual(d.groups_for, 1)
        self.assertEqual(len(d.drivers), 1)
        self.assertEqual(d.drivers[0]["tier"], "PRIMARY")
        self.assertEqual(d, score_confidence("SETTLED_FACT", "SUPPORTED", [strong]))

    def test_correlated_duplicates_change_nothing(self) -> None:
        base = [primary("a", "g1"), news("b", "g2")]
        reference = score_confidence("CHECKABLE_EVENT", "SUPPORTED", base)
        for n in (1, 5, 50):
            dupes = [news(f"dup{i}", "g2") for i in range(n)]
            dupes += [sig(f"w{i}", "SUPPORTS", "UNKNOWN", "g1") for i in range(n)]
            self.assertEqual(
                score_confidence("CHECKABLE_EVENT", "SUPPORTED", base + dupes), reference
            )

    def test_many_copies_never_beat_one_independent_source(self) -> None:
        copies = [news(f"c{i}", "wire") for i in range(20)]
        d = score_confidence("CHECKABLE_EVENT", "SUPPORTED", copies)
        self.assertEqual(d.groups_for, 1)
        self.assertEqual(d.p_true, 0.8)

    def test_independent_groups_do_add(self) -> None:
        one = score_confidence("X", "SUPPORTED", [news("a", "g1")])
        two = score_confidence("X", "SUPPORTED", [news("a", "g1"), news("b", "g2")])
        self.assertGreater(two.p_true, one.p_true)
        self.assertEqual(two.groups_for, 2)

    def test_tie_between_opposite_stances_in_a_group_is_order_independent(self) -> None:
        items = [news("a", "g", "SUPPORTS"), news("b", "g", "CONTRADICTS")]
        forward = score_confidence("X", "CONTRADICTED", items)
        backward = score_confidence("X", "CONTRADICTED", items[::-1])
        self.assertEqual(forward, backward)
        self.assertEqual((forward.groups_for, forward.groups_against), (0, 1))

    def test_order_does_not_matter(self) -> None:
        items = [
            primary("a", "g1"),
            news("b", "g2"),
            news("c", "g3", "CONTRADICTS"),
            sig("d", "SUPPORTS", "UNKNOWN", "g4"),
        ]
        rng = random.Random(7)
        reference = score_confidence("CONTESTED", "PARTLY_TRUE", items)
        for _ in range(20):
            shuffled = items[:]
            rng.shuffle(shuffled)
            self.assertEqual(score_confidence("CONTESTED", "PARTLY_TRUE", shuffled), reference)


class MonotonicityTests(unittest.TestCase):
    TIERS = [
        ("PRIMARY", True),
        ("PRIMARY", False),
        ("AUTHORITATIVE_REFERENCE", False),
        ("REPUTABLE_REPORTING", False),
        ("UNKNOWN", False),
    ]

    def test_adding_support_never_lowers_p_true(self) -> None:
        base = [news("a", "g1"), news("b", "g2", "CONTRADICTS")]
        before = score_confidence("X", "PARTLY_TRUE", base)
        for i, (tier, fits) in enumerate(self.TIERS):
            after = score_confidence(
                "X", "PARTLY_TRUE", base + [sig(f"n{i}", "SUPPORTS", tier, f"n{i}", fits=fits)]
            )
            self.assertGreater(after.p_true, before.p_true, tier)
            self.assertGreaterEqual(after.interval[0], before.interval[0])
            self.assertGreaterEqual(after.interval[1], before.interval[1])

    def test_adding_contradiction_never_raises_p_true(self) -> None:
        base = [news("a", "g1"), news("b", "g2")]
        before = score_confidence("X", "PARTLY_TRUE", base)
        for i, (tier, fits) in enumerate(self.TIERS):
            after = score_confidence(
                "X", "PARTLY_TRUE", base + [sig(f"n{i}", "CONTRADICTS", tier, f"n{i}", fits=fits)]
            )
            self.assertLess(after.p_true, before.p_true, tier)
            self.assertLessEqual(after.interval[1], before.interval[1])

    def test_supported_score_rises_with_more_independent_support(self) -> None:
        # label fixed so the band does not mask the trend
        scores = []
        items = []
        for i in range(5):
            items.append(news(f"e{i}", f"g{i}"))
            scores.append(
                score_confidence("X", "SUPPORTED", items, confidence_label="MEDIUM").score
            )
        self.assertEqual(scores, sorted(scores))
        self.assertGreater(scores[-1], scores[0])

    def test_contradicted_score_rises_with_more_independent_contradiction(self) -> None:
        scores = []
        items = []
        for i in range(4):
            items.append(news(f"e{i}", f"g{i}", "CONTRADICTS"))
            scores.append(
                score_confidence("X", "CONTRADICTED", items, confidence_label="MEDIUM").score
            )
        self.assertEqual(scores, sorted(scores))

    def test_opposition_lowers_supported_score(self) -> None:
        clean = [primary("a", "g1"), primary("b", "g2")]
        mixed = clean + [news("c", "g3", "CONTRADICTS")]
        self.assertLessEqual(
            score_confidence("X", "SUPPORTED", mixed, confidence_label="MEDIUM").score,
            score_confidence("X", "SUPPORTED", clean, confidence_label="MEDIUM").score,
        )

    def test_stronger_tier_never_gives_lower_p_true(self) -> None:
        order = [("UNKNOWN", False), ("PRIMARY", False), ("AUTHORITATIVE_REFERENCE", False),
                 ("PRIMARY", True)]
        previous = 0.0
        for tier, fits in order:
            d = score_confidence("X", "SUPPORTED", [sig("a", "SUPPORTS", tier, "g", fits=fits)])
            self.assertGreaterEqual(d.p_true, previous)
            previous = d.p_true


class NullAndBandTests(unittest.TestCase):
    def test_null_score_for_unresolved_verdicts(self) -> None:
        items = [primary("a", "g1"), primary("b", "g2")]
        for verdict in ("INSUFFICIENT_EVIDENCE", "NOT_VERIFIABLE"):
            d = score_confidence("X", verdict, items)
            self.assertIsNone(d.score)
            self.assertIsNone(d.p_true)
            self.assertIsNone(d.interval)
            self.assertEqual(d.groups_for, 2)  # still auditable
            self.assertEqual(len(d.drivers), 2)

    def test_null_without_evidence_even_if_decided(self) -> None:
        d = score_confidence("X", "SUPPORTED", [])
        self.assertIsNone(d.score)
        self.assertEqual(d.method, "logodds-v1")

    def test_high_label_is_at_least_80(self) -> None:
        for verdict, stance in (("SUPPORTED", "SUPPORTS"), ("CONTRADICTED", "CONTRADICTS")):
            items = [primary("a", "g1", stance), primary("b", "g2", stance)]
            label = assess_verdict("SETTLED_FACT", verdict, items).confidence
            self.assertEqual(label, "HIGH")
            self.assertGreaterEqual(score_confidence("SETTLED_FACT", verdict, items).score, 80)

    def test_high_minimum_case_reference_pair(self) -> None:
        items = [sig("a", "SUPPORTS", "AUTHORITATIVE_REFERENCE", "g1"),
                 sig("b", "SUPPORTS", "AUTHORITATIVE_REFERENCE", "g2")]
        d = score_confidence("SETTLED_FACT", "SUPPORTED", items)
        self.assertGreaterEqual(d.score, 80)

    def test_score_always_in_band_of_label(self) -> None:
        bands = {"HIGH": (80, 100), "MEDIUM": (60, 79), "LOW": (0, 59)}
        tiers = [("PRIMARY", True), ("PRIMARY", False), ("AUTHORITATIVE_REFERENCE", False),
                 ("REPUTABLE_REPORTING", False), ("UNKNOWN", False)]
        stances = ["SUPPORTS", "CONTRADICTS"]
        proposals = ["SUPPORTED", "CONTRADICTED", "PARTLY_TRUE"]
        claim_types = ["SETTLED_FACT", "STATISTICAL", "CHECKABLE_EVENT", "CONTESTED"]
        rng = random.Random(1234)
        checked = 0
        for _ in range(600):
            items = []
            for i in range(rng.randint(0, 6)):
                tier, fits = rng.choice(tiers)
                items.append(
                    sig(f"e{i}", rng.choice(stances), tier, f"g{rng.randint(0, 3)}",
                        fits=fits, stale=rng.choice([None, True, False]))
                )
            claim_type = rng.choice(claim_types)
            proposal = rng.choice(proposals)
            assessment = assess_verdict(claim_type, proposal, items)
            detail = score_confidence(claim_type, assessment.verdict, items)
            if detail.score is None:
                continue
            checked += 1
            low, high = bands[assessment.confidence]
            self.assertTrue(low <= detail.score <= high, (assessment, detail))
            self.assertTrue(0 <= detail.score <= 100)
        self.assertGreater(checked, 50)

    def test_label_defaults_to_policy_label_and_override_is_respected(self) -> None:
        items = [primary("a", "g1")]
        derived = score_confidence("SETTLED_FACT", "SUPPORTED", items)
        explicit = score_confidence(
            "SETTLED_FACT", "SUPPORTED", items, confidence_label="MEDIUM"
        )
        self.assertEqual(derived, explicit)
        low = score_confidence("SETTLED_FACT", "SUPPORTED", items, confidence_label="LOW")
        self.assertLessEqual(low.score, 59)

    def test_score_never_contradicts_verdict_direction(self) -> None:
        # support is outweighed by opposition but the verdict is SUPPORTED: no high number
        items = [primary("a", "g1"), news("b", "g2", "CONTRADICTS"),
                 news("c", "g3", "CONTRADICTS"), news("d", "g4", "CONTRADICTS")]
        d = score_confidence("SETTLED_FACT", "SUPPORTED", items, confidence_label="LOW")
        self.assertLess(d.p_true, 0.5)
        self.assertLessEqual(d.score, 59)

    def test_media_only_finding_has_no_number(self) -> None:
        self.assertIsNone(score_confidence("MEDIA", "SUPPORTED", [], confidence_label="LOW").score)


class IntervalAndDriverTests(unittest.TestCase):
    def test_interval_is_valid_and_narrows_with_evidence(self) -> None:
        one = score_confidence("X", "SUPPORTED", [primary("a", "g1")])
        three = score_confidence(
            "X", "SUPPORTED", [primary(f"a{i}", f"g{i}") for i in range(3)]
        )
        for d in (one, three):
            low, high = d.interval
            self.assertTrue(0 <= low <= d.interval[1] <= 1)
        self.assertGreater(three.interval[0], one.interval[0])

    def test_interval_known_value(self) -> None:
        # one top group: Beta(2, 1), CDF x^2 -> 10% at 0.316, 90% at 0.949
        d = score_confidence("X", "SUPPORTED", [primary("a", "g1")])
        self.assertEqual(d.interval, (0.32, 0.95))

    def test_conflict_gives_wide_interval(self) -> None:
        d = score_confidence(
            "X", "PARTLY_TRUE", [primary("a", "g1"), primary("b", "g2", "CONTRADICTS")]
        )
        self.assertEqual(d.p_true, 0.5)
        self.assertGreater(d.interval[1] - d.interval[0], 0.4)

    def test_betainc_against_closed_forms(self) -> None:
        self.assertAlmostEqual(_betainc(2, 1, 0.5), 0.25, places=9)
        self.assertAlmostEqual(_betainc(1, 3, 0.5), 1 - 0.5**3, places=9)
        self.assertAlmostEqual(_betainc(2.5, 2.5, 0.5), 0.5, places=9)

    def test_drivers_sorted_capped_and_plain(self) -> None:
        items = [news(f"n{i}", f"site{i}.example") for i in range(8)]
        items.append(primary("p", "cbk.go.ke"))
        d = score_confidence("X", "SUPPORTED", items)
        self.assertEqual(len(d.drivers), 5)
        self.assertEqual(d.drivers[0]["group"], "cbk.go.ke")
        weights = [x["weight"] for x in d.drivers]
        self.assertEqual(weights, sorted(weights, reverse=True))
        for driver in d.drivers:
            self.assertEqual(
                set(driver), {"group", "direction", "weight", "tier", "text"}
            )
            text = driver["text"]
            self.assertIn(driver["group"], text)
            for jargon in ("log", "PRIMARY", "SUPPORTS", "REPUTABLE", "ln(", "_"):
                self.assertNotIn(jargon, text)
        self.assertEqual(
            d.drivers[0]["text"],
            "cbk.go.ke, an official source on this topic, strongly supports the claim.",
        )

    def test_driver_direction_words(self) -> None:
        d = score_confidence("X", "CONTRADICTED", [news("a", "g1", "CONTRADICTS")])
        self.assertIn("contradicts", d.drivers[0]["text"])
        self.assertEqual(d.drivers[0]["direction"], "CONTRADICTS")


class ShapeAndDeterminismTests(unittest.TestCase):
    def test_deterministic(self) -> None:
        items = [primary("a", "g1"), news("b", "g2"), news("c", "g3", "CONTRADICTS")]
        runs = {repr(score_confidence("X", "PARTLY_TRUE", items)) for _ in range(25)}
        self.assertEqual(len(runs), 1)

    def test_does_not_mutate_input(self) -> None:
        items = [primary("a", "g1"), news("b", "g1")]
        snapshot = list(items)
        score_confidence("X", "SUPPORTED", items)
        self.assertEqual(items, snapshot)

    def test_to_dict_is_json_safe_and_matches_contract_keys(self) -> None:
        import json

        d = score_confidence("X", "SUPPORTED", [primary("a", "g1"), primary("b", "g2")])
        payload = d.to_dict()
        self.assertEqual(
            set(payload),
            {"score", "interval", "p_true", "groups_for", "groups_against", "drivers", "method"},
        )
        self.assertIsInstance(payload["interval"], list)
        self.assertEqual(json.loads(json.dumps(payload)), payload)
        self.assertIsInstance(d, ConfidenceDetail)
        null = score_confidence("X", "INSUFFICIENT_EVIDENCE", []).to_dict()
        self.assertIsNone(null["score"])
        self.assertIsNone(null["interval"])
        json.dumps(null)

    def test_all_permutations_agree_for_small_sets(self) -> None:
        items = [primary("a", "g1"), news("b", "g1"), news("c", "g2", "CONTRADICTS")]
        results = {
            repr(score_confidence("X", "PARTLY_TRUE", list(p)))
            for p in itertools.permutations(items)
        }
        self.assertEqual(len(results), 1)


if __name__ == "__main__":
    unittest.main()
