# Unit-size fix: protocol (written 2026-12-07, before any candidate was fit)

## Why
On the sealed 2025 test, M2's expected units were 10,016 against 18,379 observed. The split (diagnosis only; no refit):
* event probabilities: Σp = 582 vs 748 events (ratio 0.78);
* size given an event: Σ E[units | event] on the realized events = 14,130 vs 18,379 (ratio 0.77). The shortfall
  concentrates in 50–199 (0.71) and 200+ (0.57) unit projects.

On the 2023 validation window the same M2 size model is unbiased overall (1.01) but still low for 200+ projects
(0.58; 13 events), so validation can detect tail shrinkage but only weakly.

This protocol changes **only the size model**. The event model, its frozen configuration and its probabilities are
untouched. The probability shortfall is a separate follow-up.

## Candidates (all fit on realized events of training origins 2020 and 2021; same feature set as M2 `base`)
| id | Model | Idea |
|---|---|---|
| S0 | current M2 size model: gradient boosting on log1p(units), Duan smearing | reference |
| S1 | gradient boosting on log1p(units) − log(capacity units), Duan smearing | log-offset by capacity: large lots extrapolate through the offset rather than the leaves |
| S2 | gradient boosting with Poisson loss on units | estimates the conditional *mean* directly; no retransformation bias |
| S3 | Poisson boosting on units / capacity units, weighted by capacity units | equivalent to a log-link capacity offset; mean-scale and capacity-anchored |
| S4 | S0 with smearing estimated separately in 5 quantile bins of predicted size | heteroskedastic retransformation |

Capacity units = max(ResidFAR × lot area, 1,000 sq ft) / 1,000, measured from origin-vintage PLUTO. The 1,000 sq ft
scale is absorbed by the model and does not matter. Booster settings for every candidate are the existing M2 size
settings (learning rate 0.05, 15 leaves, min leaf 20, L2 1, ≤300 iterations, early stopping on 15% of training rows).
No hyperparameter search is performed.

## Selection (decided now)
* Evaluation rows: realized events of the 2023 validation origin (748 lots, 15,399 units).
* **Primary:** mean Poisson deviance of predicted units on those events (a mean-scale loss that weights large projects).
* Tie-break (within 2% of the best primary): band-level sum ratio for ≥50-unit projects closest to 1.
* Reported but not used for choice: log1p MAE, sum ratio by band (1–9, 10–49, 50–199, 200+), total and borough unit
  bias of Σ p × E[units] with the frozen validation-fit event probabilities, and 2020-tract MAE.
* The selected candidate is frozen in `outputs/runs/sizefix/size_choice.json` before any confirmation run.

## Confirmation (not part of selection)
* The 2025 test has been opened and its large misses inspected, so any 2025 rescore is a **post-hoc** look and will be
  labeled so.
* A clean confirmation needs a window never scored by any model: origin 2024 (an embargo year), or origin 2026
  after its labels mature.

## Result of the validation step (appended after running)
| Candidate | Poisson deviance | log1p MAE | Size ratio (all) | ≥50 units | 200+ | Σ p×E[u] (obs. 15,399) | Tract MAE |
|---|---|---|---|---|---|---|---|
| S0 current | 11.78 | 0.366 | 1.01 | 0.86 | 0.58 | 12,746 | 8.72 |
| S1 capacity log-offset | 13.12 | 0.382 | 0.99 | 0.83 | 0.49 | 13,903 | 9.06 |
| S2 Poisson | **11.32** | 0.383 | 0.96 | 0.78 | 0.51 | 12,532 | 8.69 |
| S3 Poisson × capacity | 15.22 | 0.401 | 0.96 | 0.76 | 0.46 | 14,108 | 9.36 |
| **S4 binned smearing** | 11.48 | **0.365** | 1.05 | **0.90** | **0.61** | 13,386 | 8.86 |

Selected **S4**: it tied with S2 (within 2%) and won the tie-break. The gain over S0 is small (deviance −2.5%; ≥50-unit
ratio 0.86 → 0.90). Capacity anchoring does not help because large projects routinely exceed the origin lot's
base capacity (lot assemblage, bonus floor area). The next size improvement needs assemblage signals (adjacent
lots under common ownership, recent lot mergers) rather than a better transform of single-lot capacity.

## Confirmation on the 2024 holdout (docs/holdout_2024_protocol.md; opened once)
S4 − S0 Poisson deviance on 674 realized 2024 events: −0.15 [−0.55, +0.16] (S0 11.92, S4 11.78). **Not confirmed** under the
pre-set rule (interval must be entirely below 0). S4 moves every size band toward 1 (≥50 units 0.78 → 0.81, all events
0.92 → 0.96) and is kept as the operational size model, but the evidence is that it is a small improvement at best.
Size given an event is no longer the main source of the citywide unit gap at 2024 (0.96); event probabilities (0.91)
and Brooklyn (0.56 of observed units) are.
