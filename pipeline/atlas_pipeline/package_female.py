"""The female body: HRA organs, BoneHub bones, Andreassen lower-limb tissue, TotalSegmentator back muscles, and
BodyParts3D parts fitted from the male body for whatever the female sources lack. Every part must pass the checks
before the body is written."""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import trimesh

from .andreassen import align_andreassen, read_andreassen, tissue_to_parts, warp_ct_tissue
from .bonehub import find_bonehub, load_bonehub
from .bp3d_fitted import fit_bp3d, select_fitted
from .checks import OUTSIDE_FRACTION, duplicate_names, hull_excess, outside_skin, side_mismatches, vessel_gaps
from .crosswalk import andreassen_key_for, bonehub_stem_for
from .tendons import leg_tendons
from .fetch import require_andreassen
from .hra_glb import read_hra_glb
from .hra_parts import hra_to_parts
from .package_body import read_bp3d_parts
from .parts import Part, write_body
from .skeleton_fit import bones_to_parts, fit_skeleton
from .skin_field import SkinField
from .totalseg import drop_covered, read_totalseg, totalseg_to_parts

ORIGINS = ("perempuan-asli", "dipasang-dari-laki-laki")
# Female parts allowed to poke a little out of the skin; each needs a reason in the plan's "Catatan keputusan".
# BoneHub's right first metacarpal keeps 2.7% of its vertices up to 5.9 mm out after the thumb turn.
ALLOWED_OUTSIDE: frozenset[str] = frozenset({"BH:METACARPAL_1_RIGHT"})
# Andreassen's soft tissue comes from the supine CT, where calves and hamstrings rest on the table and spread
# sideways (gastrocnemius medial: 32% of vertices > 5 mm outside the standing HRA skin, up to 41 mm). Vertices
# nearer the skin than this are moved this far under it; parts changed that way get the note below.
TISSUE_SKIN_MARGIN_M = 0.003
SHAPE_NOTE = "bentuk-disesuaikan"
SHAPE_NOTE_MIN_FRACTION = 0.02
SHAPE_NOTE_MIN_MOVE_M = 0.002
# CT soft tissue and fitted muscles are rough after being moved under the skin (2-5 times rougher than the source
# meshes); this many Taubin passes bring them back close to the source.
SMOOTH_ITERATIONS = 25
FITTED_SKIN_MARGIN_M = 0.001
# Bone vertices less than this far inside the skin are moved in to it, and the move fades out over this many
# rings of neighbours, so a finger or toe tip that pokes through is rounded in rather than cut flat. A bone that
# would have to move further than BONE_TUCK_MAX_M is left as it is (and stays in the outside check).
BONE_SKIN_MARGIN_M = 0.0005
BONE_TUCK_RINGS = 6
BONE_TUCK_MAX_M = 0.008
HRA_FILE = Path("hra") / "3d-vh-f-united.glb"
SKIN_ID = "HRA:VH_F_skin"
LUNGS_IN_CAGE_MIN = 0.98
BRAIN_IN_SKULL_MIN = 0.99
# Organs count as inside their bony container when within this distance of its convex hull. The bones come from CT
# and the organs from HRA (the brain is the Allen template), so a few millimetres of mismatch are expected; a
# wrong side, frame or scale moves organs by centimetres.
CONTAINMENT_TOLERANCE_M = 0.01
_BRAIN_SAMPLE = 20_000
_VESSELS = ("arterial", "venous")


def smooth_surface(vertices: np.ndarray, faces: np.ndarray, iterations: int = SMOOTH_ITERATIONS) -> np.ndarray:
    """Taubin smoothing, which irons out small ridges without shrinking the part."""
    mesh = trimesh.Trimesh(np.asarray(vertices, dtype=np.float64), np.asarray(faces), process=False)
    trimesh.smoothing.filter_taubin(mesh, lamb=0.5, nu=0.53, iterations=iterations)
    return np.asarray(mesh.vertices)


def tuck_into_skin(vertices: np.ndarray, faces: np.ndarray, skin: SkinField) -> np.ndarray | None:
    """The bone with the vertices that come within BONE_SKIN_MARGIN_M of the skin (or poke through it) moved in,
    the move spread over BONE_TUCK_RINGS rings of neighbours with fading weight. None when nothing has to move
    or the move would exceed BONE_TUCK_MAX_M."""
    from scipy.sparse import coo_matrix, diags
    vertices = np.asarray(vertices, dtype=np.float64)
    clamped = skin.clamp_inside(vertices, margin=BONE_SKIN_MARGIN_M)
    move = clamped - vertices
    size = np.linalg.norm(move, axis=1)
    if size.max() <= 1e-6 or size.max() > BONE_TUCK_MAX_M:
        return None
    n = len(vertices)
    edges = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    adjacency = coo_matrix((np.ones(2 * len(edges)), (np.r_[edges[:, 0], edges[:, 1]], np.r_[edges[:, 1], edges[:, 0]])),
                           shape=(n, n)).tocsr()
    adjacency.data[:] = 1.0
    average = diags(1.0 / np.maximum(np.asarray(adjacency.sum(axis=1)).ravel(), 1)) @ adjacency
    spread = move.copy()
    moved = size[:, None] > 0
    for _ in range(BONE_TUCK_RINGS):  # each pass carries the move one ring further, weaker
        spread = np.where(moved, move, average @ spread)
    return skin.clamp_inside(vertices + spread, margin=BONE_SKIN_MARGIN_M)


def _refined(part: Part, skin: SkinField) -> Part:
    return replace(part, vertices=skin.clamp_inside(smooth_surface(part.vertices, part.faces),
                                                    margin=FITTED_SKIN_MARGIN_M))


def _tucked(part: Part, skin: SkinField) -> Part:
    vertices = tuck_into_skin(part.vertices, part.faces, skin)
    if vertices is None:
        return part
    notes = part.notes if SHAPE_NOTE in part.notes else (*part.notes, SHAPE_NOTE)
    return replace(part, vertices=vertices, notes=notes)


def conform_to_skin(parts: list[Part], skin: SkinField, margin: float = TISSUE_SKIN_MARGIN_M,
                    smooth: int = SMOOTH_ITERATIONS) -> list[Part]:
    """Bring soft tissue under the skin; parts with a real share of moved vertices are noted as reshaped.

    Moving vertices one by one to the skin leaves small ridges where neighbours land on different skin points,
    so the surface is smoothed afterwards and kept under the skin."""
    out = []
    for part in parts:
        vertices = skin.clamp_inside(part.vertices, margin=margin)
        if smooth:
            vertices = skin.clamp_inside(smooth_surface(vertices, part.faces, smooth), margin=margin)
        moved = np.linalg.norm(vertices - part.vertices, axis=1) > SHAPE_NOTE_MIN_MOVE_M
        notes = part.notes
        if moved.mean() > SHAPE_NOTE_MIN_FRACTION and SHAPE_NOTE not in notes:
            notes = (*notes, SHAPE_NOTE)
        out.append(replace(part, vertices=vertices, notes=notes))
    return out


class AssemblyError(RuntimeError):
    pass


def _plain(name: str) -> str:
    return re.sub(r" \([^)]*\)$", "", name).strip().lower()


def assemble_female(groups: dict[str, list[Part]], work_dir: Path, outside: list[dict],
                    allowed_outside: frozenset[str]) -> dict:
    """Check the parts from every source together and write the female body; raise AssemblyError on any problem."""
    parts = [part for key in groups for part in groups[key]]
    problems = [f"id ganda: {part_id}" for part_id, n in Counter(p.id for p in parts).items() if n > 1]
    problems += [f"asal tidak dikenal ({p.origin}): {p.id}" for p in parts if p.origin not in ORIGINS]
    problems += [f"sisi salah: {part_id}" for part_id in side_mismatches(parts)]
    problems += [f"nama ganda: {a} / {b}" for a, b in duplicate_names(parts)]
    problems += [f"menembus kulit: {row['id']} ({row['fraction']:.1%}, maks {row['max_mm']:.1f} mm)"
                 for row in outside if row["fraction"] > OUTSIDE_FRACTION and row["id"] not in allowed_outside]
    if problems:
        raise AssemblyError("perakitan badan perempuan gagal:\n" + "\n".join(problems))
    return write_body(parts, work_dir, "female")


def fma_crosswalk(male_parts: list[Part]) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """FMA ids for BoneHub stems and Andreassen keys, taken only when exactly one male part stands for them."""
    stems: dict[str, list[str | None]] = {}
    keys: dict[tuple[str, str], list[str | None]] = {}
    for part in male_parts:
        if part.system == "skeletal":
            stem = bonehub_stem_for(part.names["en"])
            if stem:
                stems.setdefault(stem, []).append(part.fma)
        elif part.system == "muscular":
            key = andreassen_key_for(part.names["en"])
            if key:
                keys.setdefault(key, []).append(part.fma)
    return ({stem: fmas[0] for stem, fmas in stems.items() if len(fmas) == 1 and fmas[0]},
            {key: fmas[0] for key, fmas in keys.items() if len(fmas) == 1 and fmas[0]})


def with_labels(part: Part, labels_fma: dict[str, dict[str, str]], labels_uberon: dict[str, dict[str, str]]) -> Part:
    """Indonesian/Latin names from FMA first; UBERON fills what FMA lacks."""
    found = {**labels_uberon.get(part.uberon or "", {}), **labels_fma.get(part.fma or "", {})}
    return replace(part, names={**found, "en": part.names["en"]}) if found else part


def _placed(bones, fit, stems) -> np.ndarray:
    return np.concatenate([fit.placement[s].apply(np.asarray(bones[s].vertices)) for s in stems])


def build_female(raw_dir: Path, work_dir: Path, labels_fma: dict[str, dict[str, str]],
                 labels_uberon: dict[str, dict[str, str]]) -> dict:
    meshes = read_hra_glb(raw_dir / HRA_FILE)
    hra, excluded_hra = hra_to_parts(meshes)
    skin_part = next(p for p in hra if p.id == SKIN_ID)
    skin = SkinField(skin_part.vertices, skin_part.faces)

    bones = load_bonehub(find_bonehub(raw_dir))
    fit = fit_skeleton(bones, {m.node: m for m in meshes}, skin)
    male, _, concepts = read_bp3d_parts(raw_dir / "bodyparts3d", labels_fma)
    fma_by_stem, fma_by_key = fma_crosswalk(male)
    bone_parts = bones_to_parts(bones, fit, fma_by_stem)

    items = read_andreassen(require_andreassen(raw_dir))
    items, offset_mm = align_andreassen(items, bones)
    items = warp_ct_tissue(items, bones, fit)
    tissue = conform_to_skin(tissue_to_parts(items, fma_by_key), skin)
    back = conform_to_skin(totalseg_to_parts(warp_ct_tissue(read_totalseg(), bones, fit)), skin)

    vessel_names = {_plain(p.names["en"]) for p in hra if p.system in _VESSELS}
    selected, selection = select_fitted(male, concepts, vessel_names)
    male_bones = [p for p in male if p.system == "skeletal" and bonehub_stem_for(p.names["en"])]
    male_skin = next((p for p in male if p.names["en"] == "Skin"), None)
    female_bones = {stem: fit.placement[stem].apply(np.asarray(bones[stem].vertices))
                    for stem in fit.placement if stem not in fit.fallback}
    pressed: list[dict] = []
    # The male lower-limb muscles that Andreassen also has are fitted too, only to take their tendons from.
    dups = [p for p in male if p.system == "muscular" and andreassen_key_for(p.names["en"])]
    dup_ids = {p.id for p in dups}
    fitted = fit_bp3d(selected + dups, male_bones, male_skin, female_bones, skin, clamp_report=pressed)
    tendons = leg_tendons([p for p in fitted if p.id in dup_ids], tissue)
    fitted = [p for p in fitted if p.id not in dup_ids] + tendons
    pressed = [r for r in pressed if r["id"] not in dup_ids]
    fitted, covered = drop_covered(fitted, back)
    fitted = [_refined(p, skin) if p.system == "muscular" else p for p in fitted]
    bone_parts = [_tucked(p, skin) for p in bone_parts]

    groups = {"hra": [with_labels(p, labels_fma, labels_uberon) for p in hra],
              "bonehub": [with_labels(p, labels_fma, labels_uberon) for p in bone_parts],
              "andreassen": [with_labels(p, labels_fma, labels_uberon) for p in tissue],
              "totalsegmentator": back,
              "bodyparts3d": fitted}
    everything = [p for group in groups.values() for p in group]

    outside = outside_skin(everything, skin)
    # The thoracic cage: BoneHub ribs, sternum and thoracic vertebrae, plus the fitted costal cartilages that
    # BoneHub lacks (without them the hull cuts behind the front of the chest wall).
    lungs = np.concatenate([p.vertices for p in hra if "bronchopulmonary segment" in p.names["en"].lower()])
    cage = np.concatenate([_placed(bones, fit, [s for s in fit.placement if s.startswith(("RIB_", "VERTEBRA_T"))
                                                or s == "STERNUM"])]
                          + [p.vertices for p in fitted if "costal cartilage" in p.names["en"].lower()])
    brain = np.concatenate([p.vertices for p in hra if p.source_ref.startswith("Allen_")])
    brain = brain[np.random.default_rng(43).choice(len(brain), min(len(brain), _BRAIN_SAMPLE), replace=False)]
    skull = _placed(bones, fit, ["SKULL_CRANIAL_MAXILLA"])
    lung_excess, brain_excess = hull_excess(lungs, cage), hull_excess(brain, skull)
    lungs_in_cage = float(np.mean(lung_excess <= CONTAINMENT_TOLERANCE_M))
    brain_in_skull = float(np.mean(brain_excess <= CONTAINMENT_TOLERANCE_M))
    gaps = vessel_gaps(fitted, hra)

    report = {
        "skeleton": fit.report,
        "andreassen": {"offsetMm": offset_mm, "kinds": dict(Counter(item.kind for item in items))},
        "selection": selection,
        "fittedCoveredByOriginal": covered,
        "legTendons": sorted(p.names["en"] for p in tendons),
        "excludedHra": excluded_hra,
        "checks": {
            "outside": sorted((row for row in outside if row["fraction"] > 0), key=lambda row: -row["fraction"]),
            "fittedPressedIntoSkin": sorted((r for r in pressed if r["fraction"] > 0.02),
                                            key=lambda r: -r["fraction"]),
            "lungsInRibCage": lungs_in_cage,
            "lungsStrictlyInside": float(np.mean(lung_excess <= 0)),
            "lungsMaxOutsideMm": float(lung_excess.max() * 1000),
            "brainInSkull": brain_in_skull,
            "brainStrictlyInside": float(np.mean(brain_excess <= 0)),
            "brainMaxOutsideMm": float(brain_excess.max() * 1000),
            "containmentToleranceMm": CONTAINMENT_TOLERANCE_M * 1000,
            "vesselGaps": gaps,
        },
        "counts": {
            "bySource": dict(sorted(Counter(p.source for p in everything).items())),
            "byOrigin": dict(sorted(Counter(p.origin for p in everything).items())),
            "bySystem": dict(sorted(Counter(p.system for p in everything).items())),
        },
    }
    out = work_dir / "female"
    out.mkdir(parents=True, exist_ok=True)
    (out / "build-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    problems = []
    if lungs_in_cage < LUNGS_IN_CAGE_MIN:
        problems.append(f"paru di dalam rongga rusuk hanya {lungs_in_cage:.1%} (minimal {LUNGS_IN_CAGE_MIN:.0%})")
    if brain_in_skull < BRAIN_IN_SKULL_MIN:
        problems.append(f"otak di dalam tengkorak hanya {brain_in_skull:.1%} (minimal {BRAIN_IN_SKULL_MIN:.0%})")
    if problems:
        raise AssemblyError("perakitan badan perempuan gagal:\n" + "\n".join(problems))
    return assemble_female(groups, work_dir, outside, ALLOWED_OUTSIDE)
