"""Retrieve the dated Zoning Resolution provisions used by the bounded extraction experiment.

For each archived ZR snapshot we extract (with page numbers) the residential floor-area provisions and the
commercial-district residential-equivalent table, split them into sections, normalize whitespace and hash
each section. Identical section hashes across snapshots let one extraction be reused across vintages with
evidence that the governing text did not change.

Output: data/interim/zr/<snapshot>/sections.jsonl  and  data/interim/zr/section_hashes.csv
"""
from __future__ import annotations

import hashlib
import json
import re

import pandas as pd
import pymupdf

from .paths import INTERIM, RAW

SNAPSHOTS = ["zr_2019_12_23", "zr_2020_12_21", "zr_2021_11_29", "zr_2024_10_02", "zr_2025_03_21", "zr_2026_09_21"]
# (start heading regex, stop heading regex) spans to retrieve; first match wins per snapshot
SPANS = {
    "residential_far": [
        (r"^\s*23-14 - Open Space and Floor Area", r"^\s*23-156 - "),        # pre City of Yes
        (r"^\s*23-20 - FLOOR AREA REGULATIONS", r"^\s*23-23 - "),            # post City of Yes
    ],
    "commercial_res_equivalents": [
        (r"^\s*34-11 - General Provisions", r"^\s*34-113 - "),
    ],
}
HEAD = re.compile(r"(?m)^\s*(\d{2}-\d{2,4}) - ([^\n]+)")


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


def extract_snapshot(snap: str) -> list[dict]:
    pdf = next((RAW / snap).glob("*.pdf"))
    doc = pymupdf.open(pdf)
    pages = [doc[i].get_text() for i in range(doc.page_count)]
    recs = []
    for span_name, options in SPANS.items():
        for start_re, stop_re in options:
            s = next((i for i, t in enumerate(pages) if re.search(start_re, t, re.M)), None)
            if s is None:
                continue
            e = next((i for i in range(s, min(s + 40, len(pages))) if re.search(stop_re, pages[i], re.M)), None)
            if e is None:
                continue
            # concatenate pages with explicit page markers; cut at the stop heading
            chunks = []
            for i in range(s, e + 1):
                t = pages[i]
                if i == s:
                    t = t[re.search(start_re, t, re.M).start():]
                if i == e:
                    t = t[: re.search(stop_re, t, re.M).start()]
                chunks.append(f"\n[[PAGE {i + 1}]]\n" + t)
            text = "".join(chunks)
            heads = list(HEAD.finditer(text))
            for k, h in enumerate(heads):
                body = text[h.start(): heads[k + 1].start() if k + 1 < len(heads) else len(text)]
                pg = re.findall(r"\[\[PAGE (\d+)\]\]", text[: h.start()])
                page_start = int(pg[-1]) if pg else s + 1
                clean = re.sub(r"\[\[PAGE \d+\]\]", " ", body)
                la = re.search(r"LAST AMENDED\s*(\d{1,2}/\d{1,2}/\d{4})", clean)
                toks = sorted(re.findall(r"[A-Za-z0-9.#/-]+", clean))
                recs.append(dict(snapshot=snap, span=span_name, section=h.group(1), title=h.group(2).strip(),
                                 page_start=page_start, text=body, last_amended=la.group(1) if la else None,
                                 token_sha256=hashlib.sha256(" ".join(toks).encode()).hexdigest(),
                                 sha256=hashlib.sha256(_norm(re.sub(r"\[\[PAGE \d+\]\]", " ", body)).encode()).hexdigest(),
                                 pdf_file=pdf.name))
            break
    return recs


def main() -> None:
    allrecs = []
    for snap in SNAPSHOTS:
        out = INTERIM / "zr" / snap
        out.mkdir(parents=True, exist_ok=True)
        f = out / "sections.jsonl"
        if f.exists():
            recs = [json.loads(l) for l in f.read_text().splitlines()]
        else:
            recs = extract_snapshot(snap)
            f.write_text("\n".join(json.dumps(r) for r in recs))
        allrecs += recs
        print(snap, len(recs), [r["section"] for r in recs])
    df = pd.DataFrame(allrecs)[["snapshot", "span", "section", "title", "page_start", "last_amended", "token_sha256", "sha256"]]
    df.to_csv(INTERIM / "zr" / "section_hashes.csv", index=False)
    for col in ["token_sha256", "last_amended"]:
        piv = df.pivot_table(index="section", columns="snapshot", values=col, aggfunc="first")
        print(col); print(piv.apply(lambda r: r.astype(str).str[:10]).to_string())




# ----------------------------------------------------------------------------- extraction packets
# Packets are the ONLY text the extractor sees. Sections chosen for this pass: the residential FAR tables and the
# commercial-district residential-equivalence tables. 23-143, 23-144 and 23-155 were extracted to sections.jsonl but
# not included in the packets in this first pass.
PACKET_PLAN = {
    "A_zr_2019_12_23": ("zr_2019_12_23", ["23-14", "23-141", "23-142", "23-15", "23-151", "23-152", "23-153", "23-154", "34-11", "34-111", "34-112"]),
    "B_zr_2024_10_02": ("zr_2024_10_02", ["23-14", "23-141", "23-142", "23-15", "23-151", "23-152", "23-153", "23-154", "34-11", "34-111", "34-112"]),
    "C_zr_2025_03_21": ("zr_2025_03_21", ["23-20", "23-21", "23-22", "34-11", "34-111", "34-112"]),
    "D_zr_2026_09_21": ("zr_2026_09_21", ["23-20", "23-21", "23-22", "34-11", "34-111", "34-112"]),
}


def packets() -> None:
    import pandas as pd
    import yaml

    from .paths import CONFIG, OUTPUTS
    reg = {s["id"]: s for s in yaml.safe_load((CONFIG / "sources.yaml").read_text())["sources"]}
    root = OUTPUTS / "zoning" / "packets"
    idx = []
    for regime, (snap, secs) in PACKET_PLAN.items():
        recs = {r["section"]: r for r in map(json.loads, (INTERIM / "zr" / snap / "sections.jsonl").read_text().splitlines())}
        d = root / regime
        d.mkdir(parents=True, exist_ok=True)
        for s in secs:
            r = recs[s]
            hdr = (f"SNAPSHOT: {snap}\nSOURCE_URL: {reg[snap]['url']}\nPDF_FILE: {r['pdf_file']}\nSECTION: {s} - {r['title']}\n"
                   f"PDF_PAGE_START: {r['page_start']}\nLAST_AMENDED: {r['last_amended']}\nSOURCE_TOKEN_SHA256: {r['token_sha256']}\n"
                   "----- BEGIN VERBATIM TEXT (machine-extracted with PyMuPDF; [[PAGE n]] = PDF page break) -----\n")
            (d / f"{s}.txt").write_text(hdr + r["text"] + "\n----- END -----\n")
            idx.append(dict(regime=regime, snapshot=snap, section=s, chars=len(r["text"]), page_start=r["page_start"],
                            token_sha256=r["token_sha256"], last_amended=r["last_amended"]))
    pd.DataFrame(idx).to_csv(root / "index.csv", index=False)


if __name__ == "__main__":
    main()
    packets()
