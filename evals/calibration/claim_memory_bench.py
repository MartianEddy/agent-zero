#!/usr/bin/env python3
"""Small, hand-written benchmark for CLAIM MEMORY (near-duplicate claim retrieval).

Compares cheap lexical matchers on English, Kiswahili and Sheng/mixed claims. Each group is one
claim worded three ways plus one HARD NEGATIVE: a different claim that shares almost every word
(a changed number, name or direction). The data is synthetic and tiny (8 groups per language), so
the numbers show how the methods behave, they are not accuracy estimates for real traffic.

Methods: rapidfuzz token_set_ratio, rapidfuzz token_sort_ratio, MinHash over character 4-grams
(stdlib, 128 permutations), TF-IDF character n-gram cosine (scikit-learn). Optional
multilingual-e5-small through fastembed with --e5 (downloads the model on first use, about 0.5 GB of
disk and a few hundred MB of RAM; not run by default).

    python3 evals/calibration/claim_memory_bench.py [--e5] [--json out.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from itertools import combinations

# (language, [paraphrase a, b, c], hard negative)
DATA: list[tuple[str, list[str], str]] = [
    # ---- English
    ("en", ["The Central Bank of Kenya cut its benchmark rate to 9.25 percent",
            "CBK has lowered the central bank rate to 9.25%",
            "Kenya's central bank reduced its key rate to 9.25 per cent"],
     "The Central Bank of Kenya cut its benchmark rate to 10.25 percent"),
    ("en", ["Kenya's population is about 55 million people",
            "There are roughly 55 million people living in Kenya",
            "About 55 million people live in Kenya"],
     "Kenya's population is about 35 million people"),
    ("en", ["The government has banned plastic bags in national parks",
            "Plastic bags are now banned inside all national parks by the government",
            "Government bans plastic bags in the national parks"],
     "The government has lifted the ban on plastic bags in national parks"),
    ("en", ["Safaricom's M-Pesa processed 30 trillion shillings last year",
            "M-Pesa from Safaricom handled KSh 30 trillion in the past year",
            "Last year Safaricom M-Pesa moved 30 trillion shillings"],
     "Safaricom's M-Pesa processed 3 trillion shillings last year"),
    ("en", ["Drinking hot water with lemon cures COVID-19",
            "Hot lemon water is a cure for COVID-19",
            "You can cure COVID-19 by drinking hot water and lemon"],
     "Drinking hot water with lemon prevents COVID-19"),
    ("en", ["The IEBC announced the election will be held on 9 August 2022",
            "IEBC says the general election date is 9 August 2022",
            "The 2022 election date set by the IEBC is 9 August"],
     "The IEBC announced the election will be held on 8 August 2022"),
    ("en", ["Nairobi is the capital city of Kenya",
            "The capital of Kenya is Nairobi",
            "Kenya's capital city is Nairobi"],
     "Mombasa is the capital city of Kenya"),
    ("en", ["The minimum wage in Kenya was raised by 6 percent in 2024",
            "Kenya raised the minimum wage by 6% in 2024",
            "In 2024 the minimum wage in Kenya went up 6 percent"],
     "The minimum wage in Kenya was raised by 16 percent in 2024"),
    # ---- Kiswahili
    ("sw", ["Benki Kuu ya Kenya imepunguza kiwango cha riba hadi asilimia 9.25",
            "Riba ya Benki Kuu ya Kenya imeshushwa hadi asilimia 9.25",
            "CBK imepunguza riba ya msingi kufikia 9.25%"],
     "Benki Kuu ya Kenya imepunguza kiwango cha riba hadi asilimia 10.25"),
    ("sw", ["Idadi ya watu nchini Kenya ni takriban milioni 55",
            "Kenya ina watu wapatao milioni 55",
            "Watu milioni 55 hivi wanaishi nchini Kenya"],
     "Idadi ya watu nchini Kenya ni takriban milioni 35"),
    ("sw", ["Serikali imepiga marufuku mifuko ya plastiki katika mbuga za kitaifa",
            "Mifuko ya plastiki imepigwa marufuku na serikali kwenye mbuga zote za kitaifa",
            "Marufuku ya mifuko ya plastiki katika mbuga za kitaifa imetangazwa na serikali"],
     "Serikali imeondoa marufuku ya mifuko ya plastiki katika mbuga za kitaifa"),
    ("sw", ["Kunywa maji moto na limau huponya COVID-19",
            "Maji moto yenye limau ni tiba ya COVID-19",
            "Unaweza kuponya COVID-19 kwa kunywa maji moto na limau"],
     "Kunywa maji moto na limau huzuia COVID-19"),
    ("sw", ["IEBC imetangaza uchaguzi mkuu utafanyika tarehe 9 Agosti 2022",
            "Tarehe ya uchaguzi mkuu kulingana na IEBC ni 9 Agosti 2022",
            "Uchaguzi mkuu wa 2022 utafanyika tarehe 9 Agosti kwa mujibu wa IEBC"],
     "IEBC imetangaza uchaguzi mkuu utafanyika tarehe 8 Agosti 2022"),
    ("sw", ["Nairobi ni mji mkuu wa Kenya",
            "Mji mkuu wa Kenya ni Nairobi",
            "Kenya ina mji mkuu uitwao Nairobi"],
     "Mombasa ni mji mkuu wa Kenya"),
    ("sw", ["Bei ya unga wa mahindi imepanda hadi shilingi 200 kwa pakiti ya kilo mbili",
            "Unga wa mahindi sasa unauzwa shilingi 200 kwa pakiti ya kilo mbili",
            "Pakiti ya kilo mbili ya unga wa mahindi sasa ni shilingi 200"],
     "Bei ya unga wa mahindi imeshuka hadi shilingi 200 kwa pakiti ya kilo mbili"),
    ("sw", ["Mshahara wa chini nchini Kenya uliongezwa kwa asilimia 6 mwaka 2024",
            "Kenya iliongeza mshahara wa chini kwa asilimia 6 mwaka 2024",
            "Mwaka 2024 mshahara wa chini Kenya ulipanda asilimia 6"],
     "Mshahara wa chini nchini Kenya uliongezwa kwa asilimia 16 mwaka 2024"),
    # ---- Sheng / mixed
    ("sheng", ["Bro serikali imeban mifuko ya plastiki kwa parks zote, ni true?",
               "Eti serikali imeban plastic bags kwa parks zote, kweli?",
               "Serikali imeban plastic kwa national parks zote, ni kweli bro?"],
     "Bro serikali imeruhusu mifuko ya plastiki kwa parks zote, ni true?"),
    ("sheng", ["Unga imepanda to 200 bob na ni 2kg tu, wueh!",
               "Wueh unga ya 2kg sasa ni 200 bob",
               "Unga ya 2kg imepanda hadi 200 bob, ni kweli?"],
     "Unga imepanda to 120 bob na ni 2kg tu, wueh!"),
    ("sheng", ["Eti Safaricom wameongeza bei ya bundles by 20 percent kuanzia Jumatatu",
               "Safaricom wameongeza bei ya bundles 20% kuanzia Monday, kweli?",
               "Bei ya bundles za Safaricom imepanda 20 percent kuanzia Jumatatu"],
     "Eti Safaricom wameongeza bei ya bundles by 2 percent kuanzia Jumatatu"),
    ("sheng", ["Niliskia kuna strike ya matatu kesho Nairobi, ni true?",
               "Kuna strike ya matatu kesho Nairobi eti, kweli?",
               "Matatu wanaenda strike kesho Nairobi, ni kweli?"],
     "Niliskia kuna strike ya matatu Jumamosi Mombasa, ni true?"),
    ("sheng", ["Hii message inasema NHIF imeongeza contribution to 1,700 bob monthly",
               "NHIF eti wameongeza contribution hadi 1,700 bob kila mwezi",
               "Message inasema contribution ya NHIF sasa ni 1,700 bob kwa mwezi"],
     "Hii message inasema NHIF imeongeza contribution to 700 bob monthly"),
    ("sheng", ["Eti ukinywa maji ya moto na limao unaponya COVID, true?",
               "Maji moto na limao eti ni dawa ya COVID, ni kweli?",
               "Kunywa hot water na limao ni cure ya COVID, kweli bro?"],
     "Eti ukinywa maji ya moto na limao unazuia COVID, true?"),
    ("sheng", ["Kenya ina watu 55 million, ni sawa?",
               "Eti Kenya population ni 55 million, ni true?",
               "Watu wa Kenya ni 55 million hivi, kweli?"],
     "Kenya ina watu 35 million, ni sawa?"),
    ("sheng", ["Eti KRA wameanza kukata tax kwa M-Pesa transactions zote",
               "KRA wameanza kukata tax kwa transactions zote za M-Pesa, kweli?",
               "Ni true KRA wanakata tax kwa kila M-Pesa transaction?"],
     "Eti KRA wameacha kukata tax kwa M-Pesa transactions zote"),
]

NUM = re.compile(r"\d[\d,.]*")
WORD = re.compile(r"[\w']+", re.UNICODE)


def norm(text: str) -> str:
    return " ".join(WORD.findall(text.lower().replace("%", " percent ").replace("per cent", "percent")))


def numbers(text: str) -> tuple[str, ...]:
    return tuple(sorted(n.strip(".,").replace(",", "") for n in NUM.findall(text)))


# ---- methods: each returns a similarity function over normalised strings in [0, 1]
def make_rapidfuzz(kind: str):
    from rapidfuzz import fuzz

    fn = fuzz.token_set_ratio if kind == "token_set" else fuzz.token_sort_ratio
    return lambda a, b: fn(a, b) / 100.0


def shingles4(text: str) -> set[str]:
    t = f" {text} "
    return {t[i:i + 4] for i in range(max(1, len(t) - 3))}


_P = (1 << 61) - 1


def _h(s: str, seed: int) -> int:
    return int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8, salt=seed.to_bytes(8, "little")).digest(), "little")


def minhash_sig(text: str, perms: int = 128) -> tuple[int, ...]:
    sh = shingles4(text)
    return tuple(min(_h(s, k) for s in sh) for k in range(perms))


def minhash_sim(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    return sum(x == y for x, y in zip(a, b)) / len(a)


def evaluate(items: list[dict], sim, prep) -> dict:
    """items: {id, lang, group, text, hard_neg}. prep(text) -> object passed to sim."""
    t0 = time.perf_counter()
    prepared = [prep(i["norm"]) for i in items]
    prep_s = time.perf_counter() - t0
    n = len(items)
    t1 = time.perf_counter()
    matrix = [[0.0] * n for _ in range(n)]
    for i, j in combinations(range(n), 2):
        matrix[i][j] = matrix[j][i] = sim(prepared[i], prepared[j])
    pair_s = time.perf_counter() - t1
    pairs = n * (n - 1) // 2
    out: dict[str, dict] = {}
    for lang in ("en", "sw", "sheng", "all"):
        idx = [k for k, i in enumerate(items) if lang == "all" or i["lang"] == lang]
        queries = [k for k in idx if not items[k]["hard_neg"]]
        hit = hit_guard = 0
        for q in queries:
            cands = [k for k in idx if k != q]
            best = max(cands, key=lambda k: matrix[q][k])
            hit += items[best]["group"] == items[q]["group"] and not items[best]["hard_neg"]
            # same retrieval but with the number guard: candidates must have the same numbers
            guarded = [k for k in cands if numbers(items[k]["text"]) == numbers(items[q]["text"])]
            if guarded:
                b2 = max(guarded, key=lambda k: matrix[q][k])
                hit_guard += items[b2]["group"] == items[q]["group"] and not items[b2]["hard_neg"]
        # duplicate decision: positive pair = same group (not hard neg); best-F1 threshold
        pos, neg_hard, neg_other = [], [], []
        for a, b in combinations(idx, 2):
            s = matrix[a][b]
            ia, ib = items[a], items[b]
            if ia["group"] == ib["group"]:
                (neg_hard if (ia["hard_neg"] or ib["hard_neg"]) else pos).append(s)
            else:
                neg_other.append(s)
        negs = neg_hard + neg_other
        best = (0.0, 0.0, 0.0, 0.0)
        for thr in sorted({round(x, 3) for x in pos + negs}):
            tp = sum(s >= thr for s in pos)
            fp = sum(s >= thr for s in negs)
            fn = len(pos) - tp
            p = tp / (tp + fp) if tp + fp else 0.0
            r = tp / (tp + fn) if tp + fn else 0.0
            f = 2 * p * r / (p + r) if p + r else 0.0
            if f > best[0]:
                best = (f, thr, p, r)
        hard_over = sum(s >= best[1] for s in neg_hard)
        out[lang] = {
            "queries": len(queries),
            "top1_correct": round(hit / len(queries), 3),
            "top1_correct_with_number_guard": round(hit_guard / len(queries), 3),
            "best_f1": round(best[0], 3), "threshold": best[1],
            "precision": round(best[2], 3), "recall": round(best[3], 3),
            "hard_negatives_above_threshold": f"{hard_over}/{len(neg_hard)}",
        }
    out["cost"] = {"prepare_ms_per_text": round(1000 * prep_s / n, 3),
                   "us_per_pair": round(1e6 * pair_s / pairs, 2), "pairs": pairs}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--e5", action="store_true", help="also run multilingual-e5-small via fastembed (custom model)")
    ap.add_argument("--minilm", action="store_true",
                    help="also run paraphrase-multilingual-MiniLM-L12-v2 (in the fastembed registry, no Swahili in its training list)")
    ap.add_argument("--json")
    args = ap.parse_args()
    items = []
    for g, (lang, paras, neg) in enumerate(DATA):
        for k, t in enumerate(paras):
            items.append({"id": f"{lang}{g}.{k}", "lang": lang, "group": g, "text": t, "hard_neg": False})
        items.append({"id": f"{lang}{g}.neg", "lang": lang, "group": g, "text": neg, "hard_neg": True})
    for i in items:
        i["norm"] = norm(i["text"])
    results = {
        "rapidfuzz_token_set": evaluate(items, make_rapidfuzz("token_set"), lambda t: t),
        "rapidfuzz_token_sort": evaluate(items, make_rapidfuzz("token_sort"), lambda t: t),
        "minhash_char4_128": evaluate(items, minhash_sim, minhash_sig),
    }
    from sklearn.feature_extraction.text import TfidfVectorizer

    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
    vec.fit([i["norm"] for i in items])
    results["tfidf_char3-5_cosine"] = evaluate(
        items, lambda a, b: float((a @ b.T).toarray()[0][0]), lambda t: vec.transform([t]))
    if args.e5 or args.minilm:
        from fastembed import TextEmbedding
        import numpy as np

        def run_model(label: str, model, prefix: str) -> None:
            t0 = time.perf_counter()
            vecs = {i["norm"]: v for i, v in zip(items, model.embed([prefix + i["norm"] for i in items]))}
            embed_s = time.perf_counter() - t0
            res = evaluate(items, lambda a, b: float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))),
                           lambda t: vecs[t])
            res["cost"]["embed_ms_per_text"] = round(1000 * embed_s / len(items), 1)
            results[label] = res

        if args.minilm:
            run_model("paraphrase-multilingual-MiniLM-L12-v2",
                      TextEmbedding("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"), "")
        if args.e5:
            from fastembed.common.model_description import ModelSource, PoolingType

            TextEmbedding.add_custom_model(
                model="intfloat/multilingual-e5-small", pooling=PoolingType.MEAN, normalization=True,
                sources=ModelSource(hf="intfloat/multilingual-e5-small"), dim=384,
                model_file="onnx/model.onnx")
            run_model("multilingual-e5-small", TextEmbedding("intfloat/multilingual-e5-small"), "query: ")
    print(f"items={len(items)} groups={len(DATA)} (8 per language, 3 paraphrases + 1 hard negative each)")
    for name, r in results.items():
        print(f"\n{name}  cost={r['cost']}")
        for lang in ("en", "sw", "sheng", "all"):
            print(f"  {lang:5s} {r[lang]}")
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(results, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
