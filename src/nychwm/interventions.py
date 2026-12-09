"""Single intervention schema for the integrated engine (and the public app's scenario export).

Every intervention: type, magnitude + units, geography, affected groups/sites, announcement/start year, phase-in,
duration, provenance. `validate()` checks ranges and unsupported combinations and returns readable errors.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

TYPES = {
    # type: (units, allowed range, what it changes)
    "zoning_capacity": ("proportional change in permitted residential floor area on targeted sites", (-0.5, 1.5),
                        "feasible project scale and (weakly) project hazard via the FAR channel"),
    "use_eligibility": ("1 = residential use newly allowed on targeted non-residential sites", (0.0, 1.0),
                        "makes sites eligible for housing projects (extensive margin)"),
    "construction_cost": ("proportional change in hard+soft (non-land) construction cost", (-0.3, 0.3),
                          "project profitability via the cost channel"),
    "office_days": ("absolute change in average weekly office days for the targeted worker groups", (-5.0, 5.0),
                    "weekly commuting cost in the location-choice equations"),
    "transit_network": ("name of a cached network configuration (graph change or service change)", None,
                        "travel times/fares from the transit graph"),
    "travel_time": ("multiplier on door-to-door travel time from targeted residence tracts (sensitivity, not transit modeling)",
                    (0.7, 1.3), "travel times in the location-choice equations"),
}
SITES = {"supported", "coy_unrestricted", "coy_uap", "coy_tod", "nonresidential_supported"}
GEO_KINDS = {"citywide", "borough", "cd", "tracts"}


@dataclass
class Intervention:
    type: str
    magnitude: float | str
    geography: dict = field(default_factory=lambda: {"kind": "citywide", "values": []})
    groups: list[str] | None = None          # office_days: group names (default: remote-capable worker groups)
    sites: str = "supported"                 # zoning: which parcels
    announce_year: int | None = None
    start_year: int = 2027
    phase_in_years: int = 0                  # linear ramp to full magnitude over this many years after start
    duration_years: int | None = None        # None = permanent
    provenance: str = "user scenario"
    id: str = ""

    @property
    def units(self) -> str:
        return TYPES[self.type][0]

    def share_active(self, year: int) -> float:
        """Fraction of the full magnitude in force during `year` (0..1)."""
        if year < self.start_year:
            return 0.0
        if self.duration_years is not None and year >= self.start_year + self.duration_years:
            return 0.0
        if self.phase_in_years <= 0:
            return 1.0
        return min(1.0, (year - self.start_year + 1) / (self.phase_in_years + 1))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["units"] = self.units
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Intervention":
        d = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**d)


def validate(ivs: list[Intervention], networks: list[str] | None = None, start_year: int = 2027, horizon: int = 10) -> list[str]:
    errs = []
    nets = [iv for iv in ivs if iv.type == "transit_network"]
    if len(nets) > 1:
        errs.append("only one transit network configuration per scenario (combined graph changes are not cached)")
    for iv in ivs:
        if iv.type not in TYPES:
            errs.append(f"unknown intervention type {iv.type!r}")
            continue
        rng = TYPES[iv.type][1]
        if iv.type == "transit_network":
            if networks is not None and iv.magnitude not in networks:
                errs.append(f"network {iv.magnitude!r} is not a cached configuration ({networks})")
        else:
            try:
                m = float(iv.magnitude)
            except (TypeError, ValueError):
                errs.append(f"{iv.type}: magnitude must be numeric")
                continue
            if not (rng[0] <= m <= rng[1]):
                errs.append(f"{iv.type}: magnitude {m} outside supported range {rng}")
        if iv.geography.get("kind", "citywide") not in GEO_KINDS:
            errs.append(f"{iv.type}: geography kind must be one of {sorted(GEO_KINDS)}")
        if iv.type in ("zoning_capacity", "use_eligibility") and iv.sites not in SITES:
            errs.append(f"{iv.type}: sites must be one of {sorted(SITES)}")
        if iv.type == "use_eligibility" and iv.sites != "nonresidential_supported":
            errs.append("use_eligibility applies only to sites='nonresidential_supported'")
        if iv.type == "transit_network" and iv.geography.get("kind", "citywide") != "citywide":
            errs.append("transit_network is defined by its graph; geography must be citywide")
        if iv.announce_year is not None and iv.announce_year > iv.start_year:
            errs.append(f"{iv.type}: announcement after start")
        if iv.start_year < start_year or iv.start_year >= start_year + horizon:
            errs.append(f"{iv.type}: start year {iv.start_year} outside the simulated years {start_year}-{start_year + horizon - 1}")
        if iv.phase_in_years < 0 or (iv.duration_years is not None and iv.duration_years <= 0):
            errs.append(f"{iv.type}: phase-in must be >= 0 and duration > 0")
    return errs
