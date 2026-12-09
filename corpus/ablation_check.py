"""Which of the flat channel's rules pay for themselves - measured, per rule.

Every blank-detection decision in flat.py is a named rule in
`forma.channels.flat_rules`. This switches each one off in turn, re-reads the
REAL-FORM corpus, and attributes the difference to that rule alone.

Two measurements, both on real published documents, neither a self-twin:

  LABELLED  the three real CRA forms published twice - flat and fillable -
            where the fillable twin's widgets are the CRA's own statement of
            where a person writes (rc1-e, t1044-e, t2-e: 450 author boxes).
            For each rule:
              boxes    real author boxes the rule is responsible for finding
                       (+) or for deleting (-)
              phantoms blanks the rule introduces (+) or removes (-) that
                       the author never boxed AND that are not the author's
                       own silence - a column boxed on another row, or a
                       signature line no AcroForm can carry. The same
                       discount every headline precision in this project
                       uses; judging a rule by the raw count would condemn
                       it for finding real blanks the fillable twin simply
                       stops carrying widgets for.
  FOOTPRINT every real PDF the flat channel reads as published (20), with no
            labels: how many blanks the rule adds or removes across them.

A rule's contribution is (all rules on) minus (this rule off). The verdict:

  PAYS      finds real boxes and/or removes phantoms, costs nothing
  TRADE     buys one at the price of the other - `net` says which way
  COSTS     deletes real boxes or introduces phantoms for nothing
  SILENT    no effect on the labelled forms; its footprint is shown, and
            nothing on the real-form corpus can yet say if it is right

    .venv/bin/python corpus/ablation_check.py            # report
    .venv/bin/python corpus/ablation_check.py --freeze   # commit as baseline

Nothing here touches the network.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT))

PDFS = ROOT / "pdf"
BASELINE = ROOT / "ablation-baseline.json"

# Real CRA forms that exist twice in the corpus, flat and fillable. The only
# real-form ground truth there is for the flat channel.
TWINS = {"rc1-e": "rc1-fill", "t1044-e": "t1044-fill", "t2-e": "t2-fill"}


def _flat_real_pdfs() -> list[Path]:
    """Every corpus PDF the flat channel reads AS PUBLISHED: no widgets."""
    import pymupdf
    out = []
    for p in sorted(PDFS.glob("*.pdf")):
        d = pymupdf.open(str(p))
        try:
            if not any(True for pg in d for _ in (pg.widgets() or [])):
                out.append(p)
        finally:
            d.close()
    return out


def measure(off: str | None = None, footprint: bool = True) -> dict:
    """The real-form corpus read with every rule on, or with one switched off."""
    from forma.channels import flat_rules
    from forma.channels.flat import FlatPdfChannel
    from forma.model import FieldKind
    from twin_check import author_boxes, forma_blanks, pair, why_extra

    ctx = flat_rules.disabled(off) if off else _null()
    with ctx:
        boxes = offered = matched = silent = 0
        for flat_name, fill_name in TWINS.items():
            a = author_boxes(PDFS / f"{fill_name}.pdf")
            b = forma_blanks(PDFS / f"{flat_name}.pdf")
            hit, _missed, extra = pair(a, b)
            causes = why_extra(PDFS / f"{flat_name}.pdf", a, extra)
            silent += sum(v for k, v in causes.items()
                          if k.startswith("author's silence"))
            boxes += len(a)
            offered += len(b)
            matched += hit
        blanks = 0
        per_form: dict[str, int] = {}
        if footprint:
            for p in _flat_real_pdfs():
                ch = FlatPdfChannel(prose_ok=True)
                try:
                    ch.open(str(p))
                    n = sum(1 for f in ch.resolve().fields
                            if f.kind is not FieldKind.CHECKBOX)
                except Exception:
                    n = 0
                finally:
                    try:
                        ch.close()
                    except Exception:
                        pass
                per_form[p.stem] = n
                blanks += n
    return {"off": off, "boxes": boxes, "offered": offered, "matched": matched,
            "silent": silent,
            "phantoms": offered - matched - silent,
            "raw_phantoms": offered - matched,
            "blanks": blanks, "per_form": per_form}


class _null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _one(args):
    off, footprint = args
    return measure(off, footprint)


def ablate(footprint: bool = True, workers: int | None = None) -> dict:
    """Baseline plus every rule switched off in turn, in parallel."""
    from forma.channels import flat_rules
    jobs = [(None, footprint)] + [(n, footprint) for n in flat_rules.names()]
    workers = workers or min(len(jobs), os.cpu_count() or 4)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_one, jobs))
    base = results[0]
    rows = {}
    for r in results[1:]:
        rule = flat_rules.RULES[r["off"]]
        d_boxes = base["matched"] - r["matched"]
        d_phantoms = base["phantoms"] - r["phantoms"]
        rows[r["off"]] = {
            "stage": rule.stage, "effect": rule.effect,
            "boxes": d_boxes, "phantoms": d_phantoms,
            "raw_phantoms": base["raw_phantoms"] - r["raw_phantoms"],
            "net": d_boxes - d_phantoms,
            "footprint": base["blanks"] - r["blanks"],
            "verdict": _verdict(d_boxes, d_phantoms),
        }
    return {"base": {k: base[k] for k in
                     ("boxes", "offered", "matched", "silent", "phantoms",
                      "raw_phantoms", "blanks")},
            "rules": rows}


def _verdict(d_boxes: int, d_phantoms: int) -> str:
    if d_boxes == 0 and d_phantoms == 0:
        return "SILENT"
    good = d_boxes > 0 or d_phantoms < 0
    bad = d_boxes < 0 or d_phantoms > 0
    if good and not bad:
        return "PAYS"
    if bad and not good:
        return "COSTS"
    return "TRADE"


def regressions(frozen: dict, now: dict) -> list[str]:
    """Every way a rule's measured contribution has got WORSE.

    Worse is fewer real author boxes found, or more (honest) phantoms. An
    improvement is not a failure - it is a reason to re-freeze - and neither
    is footprint drift on the unlabelled forms, which nothing here can call
    good or bad.
    """
    out: list[str] = []
    fb, nb = frozen["base"], now["base"]
    if nb["matched"] < fb["matched"]:
        out.append(f"ALL RULES: real boxes found {fb['matched']} -> {nb['matched']}")
    if nb["phantoms"] > fb["phantoms"]:
        out.append(f"ALL RULES: phantoms {fb['phantoms']} -> {nb['phantoms']}")
    for name, f in frozen["rules"].items():
        n = now["rules"].get(name)
        if n is None:
            out.append(f"{name}: no longer measured")
            continue
        if n["boxes"] < f["boxes"]:
            out.append(f"{name}: real boxes it accounts for {f['boxes']:+d} -> "
                       f"{n['boxes']:+d}")
        if n["phantoms"] > f["phantoms"]:
            out.append(f"{name}: phantoms it accounts for {f['phantoms']:+d} -> "
                       f"{n['phantoms']:+d}")
    for name in now["rules"]:
        if name not in frozen["rules"]:
            out.append(f"{name}: a rule nobody has measured - re-freeze")
    return out


def corpus_digest() -> dict[str, str]:
    """What the frozen table was measured on: every real flat PDF and twin."""
    files = {p for p in _flat_real_pdfs()}
    files |= {PDFS / f"{f}.pdf" for f in TWINS.values()}
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            for p in sorted(files)}


def load() -> dict:
    return json.loads(BASELINE.read_text()) if BASELINE.exists() else {}


def report(table: dict) -> None:
    from forma.channels import flat_rules
    b = table["base"]
    print(f"real-form corpus, every rule on: {b['matched']}/{b['boxes']} real "
          f"author boxes found on the 3 labelled twins "
          f"(recall {b['matched'] / b['boxes']:.3f}, "
          f"precision {b['matched'] / b['offered']:.3f}, "
          f"{b['matched'] / (b['offered'] - b['silent']):.3f} once the "
          f"author's own silence stops counting); "
          f"{b['blanks']} blanks over the 20 real flat PDFs\n")
    print(f"{'rule':<20}{'stage':<11}{'effect':<7}{'boxes':>6}{'phantoms':>9}"
          f"{'(raw)':>7}{'net':>5}{'footprint':>10}  verdict")
    for name in flat_rules.names():
        r = table["rules"][name]
        print(f"{name:<20}{r['stage']:<11}{r['effect']:<7}{r['boxes']:>+6}"
              f"{r['phantoms']:>+9}{r['raw_phantoms']:>+7}{r['net']:>+5}"
              f"{r['footprint']:>+10}  {r['verdict']}")
    from collections import Counter
    c = Counter(r["verdict"] for r in table["rules"].values())
    print(f"\n{len(table['rules'])} rules: " +
          ", ".join(f"{c[v]} {v}" for v in ("PAYS", "TRADE", "COSTS", "SILENT")))


def main(argv: list[str]) -> int:
    t0 = time.time()
    table = ablate(footprint=True)
    report(table)
    print(f"\n({time.time() - t0:.0f}s, {len(table['rules']) + 1} configurations)")
    if "--freeze" in argv:
        table["corpus"] = corpus_digest()
        BASELINE.write_text(json.dumps(table, indent=2, sort_keys=True) + "\n")
        print(f"frozen to {BASELINE.name}")
    with (ROOT / "history.jsonl").open("a") as fh:
        fh.write(json.dumps({
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": "ablation",
            "base": table["base"],
            "verdicts": {k: v["verdict"] for k, v in table["rules"].items()},
        }) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
