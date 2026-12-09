# Results ledger, ratio bridge and contract v1.1 (2026-12-08)

`outputs/phase2/ledger/results_ledger.csv` (71 rows, built by `python -m nychwm.ledger`) records every phase-1
number that later documents quote. Each row records the model, the fitting sample, the forecast origin, the
information cutoff, the outcome vintage, the population, the quantity definition, the calibration target, the
size model, the evaluation status, the evidence class (A/E/P/U/F, see `evaluation_registry.md`), the borough
ratios and the code version. The repository has no VCS, so the code version is the module SHA when the ledger was
built.

## 1. Why the predicted/observed unit ratios disagreed

Each ratio is the city's expected permitted units divided by observed units in the same window. Phase-1 documents
quoted ratios from 0.54 to 1.04 for what readers took to be "the" model. They are different experiments.

| Window | Number quoted | Event model | Size model | Fit origins | Recalibration | Class | City | Brooklyn |
|---|---|---|---|---|---|---|---|---|
| 2025 test | 0.54 | M2 | S0 (its own hurdle) | 2020+21+23 | none | **A** (single opening) | 0.54 | 0.53 |
| 2025 | 0.59 | M2 | S4 (chosen later) | 2020+21+23 | none | E | 0.59 | 0.53 |
| 2025 | 0.71 | M2a | S4 | 2020+21+23 | none | E | 0.71 | 0.53 |
| 2025 | 0.62 | M2a | S4 | 2020+21 (2023 held back to calibrate) | none | E | 0.62 | 0.62 |
| 2025 | 0.73 | M2a | S4 | 2020+21 | city/borough intercepts on 2023 | E | 0.73 | 0.69–0.73 |
| 2024 holdout | 0.82 | M2 | S4 | 2020+21 | none | **A** (single opening) | 0.82 | 0.56 |
| 2024 | 0.81 | M2a | S4 | 2020+21 | none | E | 0.81 | 0.57 |
| 2024 | 0.75 | M2a | S4 | 2020 only | none | E | 0.75 | 0.41 |
| 2024 | 0.99 / 1.04 | M2a | S4 (× borough multipliers) | 2020 | intercepts (+ size) on 2021 | E | 0.99–1.04 | 0.59–0.70 |
| 2024 secondary | 0.76 | M2 | S4 | 2020+21 | none; ACS year-built as stored | A (sensitivity) | 0.76 | — |

Four things drive the spread:
1. **The size model.** S0 (sealed test) versus S4 (chosen afterwards on 2023): about +0.05 city in 2025.
2. **Assemblage features.** M2a versus M2: +0.12 city in 2025, about 0 in 2024. Section 2 shows most of the 2025
   gap is an artifact.
3. **Fitting sample.** Recalibration recipes hold back a calibration year, so their base fit is weaker.
4. **Recalibration.** Intercepts re-estimated on a later year raise the level toward 1.0. These are post-hoc (E).

No ratio from an opened window is prospective evidence. The only class-A ratios are **0.54 (2025, M2+S0)** and
**0.82 (2024, M2+S4)**. Both under-predict, and both are far below 1 in Brooklyn (0.53, 0.56). WS1's
`outputs/phase2/projects/ratio_bridge.csv` reaches the same table independently, from the same files.

## 2. ACS year-built coding: contract v1.1

The ACS 5-year "built 1939 or earlier" bin carries different codes in different years. The 2017–21 vintage used
by origins 2020, 2021 and 2023 codes it as `0`; the 2019–23 vintage used by origins 2024 and 2025 codes it as
`1938`. In phase 1 the 2024 primary harmonized these codes, but the training panels for the 2025 test did not.
The model therefore learned "0 = oldest stock" and met a different value at test time.

**Contract v1.1** (`src/nychwm/contract11.py::harmonize`) recodes 0 and 1938 to 1939 and sets values in (0, 1900)
to missing. Counts per origin are in `contract11_coding_counts.json`: 280k–313k tract-lots per origin are recoded,
and none are left behind. v1.1 is a new contract version. It does not reopen any window. Each rescore below is
class **E**.

`python -m nychwm.contract11 run` refit M2 and M2a with S4 under both codings. First the as-stored v1.0
coding was checked to reproduce every archived number, to the printed precision.

| Window | Model | Log loss v1.0 → v1.1 | City ratio v1.0 → v1.1 | Brooklyn v1.0 → v1.1 |
|---|---|---|---|---|
| 2023 validation | M2+S4 | 0.005097 → 0.005111 | 0.869 → 0.831 | 0.879 → 0.852 |
| 2023 validation | M2a+S4 | 0.004850 → 0.004840 | 0.843 → 0.843 | 0.801 → 0.793 |
| 2024 holdout | M2+S4 | 0.004716 → 0.004748 | 0.822 → 0.783 | 0.563 → 0.557 |
| 2024 holdout | M2a+S4 | 0.004607 → 0.004586 | 0.812 → 0.808 | 0.573 → 0.562 |
| 2025 test | M2+S4 | 0.005111 → 0.005092 | 0.587 → 0.657 | 0.535 → 0.591 |
| 2025 test | M2a+S4 | 0.004978 → 0.004986 | 0.710 → 0.657 | 0.526 → 0.529 |

**Reading.**
* The fix leaves ranking accuracy unchanged: log-loss changes are at most 3×10⁻⁵, well inside the bootstrap
  intervals quoted in phase 1.
* It changes levels. Under consistent coding, M2 and M2a give **the same 2025 city ratio, 0.66**. The 0.59-vs-0.71
  gap that phase 1 credited to the assemblage features came mostly from the coding mismatch.
* M2a still has the lower log loss in 2023 and 2024, so the case for the assemblage features rests on ranking, not
  on level.
* Brooklyn stays far below 1 under both codings (0.53–0.59 in 2025, 0.56 in 2024). The Brooklyn shortfall is not an
  ACS artifact. WS1's waterfall (`projects.md`) traces where it comes from.

The frozen R9/R10 forecasts use v1.1 coding. `forecast_protocol.md` lists this as a stated deviation from phase 1.
