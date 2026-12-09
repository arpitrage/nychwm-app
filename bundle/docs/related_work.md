# Related work (verified sources only)

Only sources opened and read on 2026-12-07 are listed. Nothing here was used to set a parameter value: every
simulator parameter is labeled *measured*, *estimated*, *calibrated* or *assumed* in `config/scenarios.yaml`, and
none is labeled *external*.

## UrbanSim (UDST)

* **UrbanSim documentation**, https://udst.github.io/urbansim/ (page for version 3.3, dated 2026-09-16; copyright
  UrbanSim Inc.). It describes a platform for statistical models of cities and regions, used for long-range forecasts
  of real-estate development and demographics under policy scenarios. Its Python library combines estimation and simulation tools,
  housing-market and relocation domain logic, and model-assembly utilities. The documentation has sections on core models,
  real-estate development models (square-foot pro forma, developer model) and a residential price hedonic example.
* **UrbanSim developer model / square-foot pro forma**, https://udst.github.io/urbansim/developer/. For each parcel
  and building form it computes buildable area from FAR and height limits. It then computes costs with height break points, parking
  configuration costs, land acquisition from current rents, and capitalized revenue with a required profit factor. The developer model
  sums the shortfall from a target vacancy, keeps the most profitable form per parcel, and samples buildings with
  probability weighted by profit.

### How this MVP relates
| UrbanSim element | This MVP | Difference that matters |
|---|---|---|
| Hedonic price / location-choice models estimated on cross-sections | Parcel permit hazard learned from four dated PLUTO vintages and evaluated on a sealed, later origin | Our core object is an *out-of-time predictive* score (log loss, calibration, transfer), not an in-sample fit |
| Pro forma feasibility per parcel × form, with explicit rents, costs and parking | One logistic feasibility multiplier on tract log rent minus log cost; land-cost share θ spreads land over added FAR | Much cruder, and every response parameter is assumed. UrbanSim's pro forma would replace this block if cost and rent data were added |
| Developer model selects to fill a target-vacancy shortfall | Hazard × feasibility multiplier; each parcel develops at most once; nested-logit demand with outside option clears rents | Supply is not targeted to vacancy, and rents adjust partially each year |
| Zoning inputs supplied as tables by the modeler | Zoning FAR extracted by an AI system from dated legal text, with excerpts, hashes and a provisional audit against PLUTO | This is the institutional-measurement experiment; UrbanSim takes zoning as given |

## Data documentation consulted (also sources)
* PLUTO README and data dictionary (DCP BYTES, current release): definitions of `ResidFAR` (maximum residential
  FAR from the zoning district, excluding bonuses), `APPBBL`, and the condo billing-lot convention.
* Housing Database data dictionary and Socrata metadata (dataset `br6q-ssj3`): job types, `ClassAProp`,
  `DatePermit`, inactive-job inclusion.

## Not reviewed in this pass
The economics literature on housing supply elasticities, land-use regulation and NYC-specific programs (421-a/485-x,
Mandatory Inclusionary Housing, City of Yes) was **not** reviewed or verified. No claims or parameter values from it
appear in this project. Reviewing it is listed as a follow-up for replacing *assumed* feasibility and demand parameters.
