"""Command line entry: `python -m atlas_pipeline male` or `python -m atlas_pipeline female`."""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

from .fetch import ManualDownloadMissing, fetch_bodyparts3d, fetch_bonehub_female, fetch_hra_female, require_andreassen
from .package_body import build_male
from .package_female import build_female
from .wikidata import load_fma_labels, load_uberon_labels

REPO = Path(__file__).resolve().parents[2]
RAW = REPO / "data" / "raw"
RAW_BP3D = RAW / "bodyparts3d"
WORK = REPO / "data" / "work"
LABEL_CACHE = REPO / "pipeline" / "cache" / "wikidata-fma-labels.json"
UBERON_CACHE = REPO / "pipeline" / "cache" / "wikidata-uberon-labels.json"


def male() -> int:
    fetch_bodyparts3d(RAW_BP3D)
    labels = load_fma_labels(LABEL_CACHE)
    manifest = build_male(RAW_BP3D, WORK, labels)
    report = json.loads((WORK / "male" / "classification-report.json").read_text(encoding="utf-8"))
    print(json.dumps({"parts": len(manifest["parts"]), "bySystem": report["bySystem"],
                      "default": len(report["default"])}, indent=1))
    return 0


def female() -> int:
    logging.getLogger("trimesh").setLevel(logging.ERROR)  # "only got n/24 samples" is expected and handled
    fetch_hra_female(RAW)
    fetch_bonehub_female(RAW)
    fetch_bodyparts3d(RAW_BP3D)
    try:
        require_andreassen(RAW)
    except ManualDownloadMissing as missing:
        print(missing, file=sys.stderr)
        return 3
    manifest = build_female(RAW, WORK, load_fma_labels(LABEL_CACHE), load_uberon_labels(UBERON_CACHE))
    report = json.loads((WORK / "female" / "build-report.json").read_text(encoding="utf-8"))
    checks = report["checks"]
    print(json.dumps({"parts": len(manifest["parts"]), **report["counts"],
                      "lungsInRibCage": round(checks["lungsInRibCage"], 4),
                      "brainInSkull": round(checks["brainInSkull"], 4),
                      "largestVesselGaps": checks["vesselGaps"][:3]}, ensure_ascii=False, indent=1))
    return 0


def main(argv: list[str]) -> int:
    commands = {"male": male, "female": female}
    if len(argv) != 1 or argv[0] not in commands:
        print("usage: python -m atlas_pipeline male|female", file=sys.stderr)
        return 2
    return commands[argv[0]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
