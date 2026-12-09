# Confidence calibration report

## Ground truth inventory

| set | cases | SUPPORTED | CONTRADICTED | PARTLY_TRUE | INSUFFICIENT | NOT_VERIFIABLE | CLARIFY | draft labels |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| golden_claims.json | 42 | 8 | 9 | 8 | 11 | 6 | 0 | 0 |
| kenya_claims.json | 35 | 12 | 11 | 1 | 6 | 3 | 2 | 35 |

Decided-direction labels available (SUPPORTED + CONTRADICTED, both sets): **40**.
Cases per bin for an 80% interval of +-10 points at worst: **42**; over 5 bins that is about 210 decided cases (MIN_DECIDED = 200).
Even if every labelled decided claim were captured and scored, 40 < 200: calibration cannot be established from these sets alone. Predictions on them can sanity-check the machinery, not calibrate it.

## Self-test of the metric code (synthetic draws, NOT model accuracy)

- outcomes drawn at the stated probability (calibrated by construction): n=5000, ECE=0.009, Brier=0.169
- true rate 0.15 below the stated probability (overconfident by construction): n=5000, ECE=0.152, Brier=0.242
