"""OPTIONAL budget-capped API runner for the zoning-rule extraction (implemented, NOT executed in this pass).

The extraction actually used in this MVP was produced in-session (see outputs/zoning/extractions/*_notes.md).
This runner reproduces it through the Claude Messages API for a second, independently logged pass.

Safety rails
* default is a DRY RUN: it builds every request, estimates tokens (chars/4) and cost, and calls nothing;
* `--execute` additionally requires `--max-usd`; before EACH request it counts input tokens with the API's
  count_tokens endpoint and refuses to send if (spent + projected worst case) would exceed the cap;
* `--max-requests` caps the request count; the SDK retries transient errors (max_retries) - no custom loop;
* every request/response is appended to outputs/zoning/api_runs/usage_ledger.csv (tokens, $ estimate, request id);
* credentials are read by the SDK from the environment (ANTHROPIC_API_KEY or an `ant auth login` profile) and are
  never printed or written.

    uv sync --extra api
    uv run python -m nychwm.api_extract                       # dry run: plan + cost estimate
    uv run python -m nychwm.api_extract --execute --max-usd 5 --regimes B_zr_2024_10_02
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
from typing import Literal, Optional, Union

from .paths import OUTPUTS

MODEL = "claude-opus-5-5"
PRICE_PER_MTOK = {"claude-opus-5-5": (4.00, 20.00)}  # USD input / output per 1M tokens (Anthropic first-party list price, 2026-11)
MAX_OUTPUT_TOKENS = 32000
PACKETS = OUTPUTS / "zoning" / "packets"
PROMPT = OUTPUTS / "zoning" / "prompts" / "extraction_prompt_v1.md"
RUNS = OUTPUTS / "zoning" / "api_runs"
LEDGER = RUNS / "usage_ledger.csv"


def schema():
    from pydantic import BaseModel

    class Rule(BaseModel):
        rule_id: str
        district_scope: str
        rule_name: Literal["far_base", "far_alternative", "far_affordable_max", "residential_equivalent_district", "unsupported_flag"]
        value: Optional[Union[float, str]]
        units: Optional[str]
        conditions: Optional[str]
        effective_date: Optional[str]
        document_version: str
        source_url: str
        section_or_page: str
        supporting_excerpt: Optional[str]
        source_hash: Optional[str]
        extraction_method: str
        model_if_known: str
        confidence: Literal["high", "medium", "low"]
        ambiguity_or_unsupported_reason: Optional[str]

    class Rules(BaseModel):
        rules: list[Rule]

    return Rules


def build_request(regime: str) -> dict:
    files = sorted((PACKETS / regime).glob("*.txt"))
    packets = "\n\n".join(f"===== PACKET {p.name} =====\n{p.read_text()}" for p in files)
    system = PROMPT.read_text() + (
        "\n\nReturn the records as the `rules` array of the response schema (instead of JSON Lines). "
        f"Use extraction_method = 'api_claude_messages_v1' and model_if_known = '{MODEL}'.")
    return dict(model=MODEL, max_tokens=MAX_OUTPUT_TOKENS, system=system,
                output_config={"effort": "high"},
                messages=[{"role": "user", "content": f"Packets for regime {regime}:\n\n{packets}"}])


def cost(model, tin, tout):
    pi, po = PRICE_PER_MTOK[model]
    return tin / 1e6 * pi + tout / 1e6 * po


def log(row):
    RUNS.mkdir(parents=True, exist_ok=True)
    new = not LEDGER.exists()
    with LEDGER.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--regimes", nargs="*", default=sorted(p.name for p in PACKETS.iterdir() if p.is_dir()))
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--max-usd", type=float)
    ap.add_argument("--max-requests", type=int, default=4)
    a = ap.parse_args(argv)
    reqs = [(r, build_request(r)) for r in a.regimes[: a.max_requests]]
    est = []
    for r, q in reqs:
        tin = (len(q["system"]) + len(q["messages"][0]["content"])) // 4
        est.append(dict(regime=r, est_input_tokens=tin, worst_case_usd=round(cost(MODEL, tin, MAX_OUTPUT_TOKENS), 3)))
    print(json.dumps(est, indent=2))
    print("worst-case total USD:", round(sum(e["worst_case_usd"] for e in est), 2))
    if not a.execute:
        print("DRY RUN - nothing sent. Re-run with --execute --max-usd <cap> to call the API.")
        return
    if a.max_usd is None:
        raise SystemExit("--execute requires --max-usd")
    import anthropic

    client = anthropic.Anthropic(max_retries=3)
    Rules = schema()
    spent = 0.0
    for r, q in reqs:
        tin = client.messages.count_tokens(model=q["model"], system=q["system"], messages=q["messages"]).input_tokens
        worst = cost(MODEL, tin, MAX_OUTPUT_TOKENS)
        if spent + worst > a.max_usd:
            print(f"STOP before {r}: spent ${spent:.2f} + worst case ${worst:.2f} > cap ${a.max_usd:.2f}")
            break
        try:
            resp = client.messages.parse(**q, output_format=Rules)
        except anthropic.APIStatusError as e:
            log(dict(at=dt.datetime.now().isoformat(timespec="seconds"), regime=r, model=MODEL, status=f"error {e.status_code}",
                     input_tokens=tin, output_tokens=0, usd=0.0, request_id=getattr(e, "request_id", "")))
            raise
        u = resp.usage
        usd = cost(MODEL, u.input_tokens, u.output_tokens)
        spent += usd
        log(dict(at=dt.datetime.now().isoformat(timespec="seconds"), regime=r, model=MODEL, status=resp.stop_reason,
                 input_tokens=u.input_tokens, output_tokens=u.output_tokens, usd=round(usd, 4), request_id=resp._request_id))
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            print(f"{r}: no parsed output (stop_reason={resp.stop_reason}); see ledger")
            continue
        out = RUNS / f"{r}.jsonl"
        out.write_text("\n".join(json.dumps(x.model_dump()) for x in resp.parsed_output.rules) + "\n")
        print(f"{r}: {len(resp.parsed_output.rules)} records -> {out.relative_to(OUTPUTS.parent)}  (${usd:.2f}; total ${spent:.2f})")


if __name__ == "__main__":
    main()
