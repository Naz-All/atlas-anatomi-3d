"""BodyParts3D parts that the female sources lack, chosen by rule and fitted into the female body.

The fit is a thin-plate spline from each male bone to its placed female counterpart, then (when the male skin is
given) a second spline that pulls the male skin onto the female skin; every vertex is finally kept inside the skin.
"""
from __future__ import annotations

import re
from dataclasses import replace

import numpy as np
import trimesh
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from .bonehub import bone_segment, bone_side
from .bp3d_tables import ElementConcepts
from .crosswalk import FIT_ONLY_BONES, andreassen_key_for, bonehub_stem_for, is_tooth
from .parts import Part
from .registration import Similarity, icp, umeyama
from .skeleton_fit import SEGMENT_FALLBACKS, rotation_between
from .skin_field import SkinField
from .warp import ThinPlateWarp, sample_control_points, sample_surface

_NO_CONCEPTS = ElementConcepts(frozenset(), frozenset())
_EYE_MUSCLE = re.compile(r"^(Left|Right) (medial|lateral|superior|inferior) (rectus|oblique)$")
_AIRWAY_KEPT = re.compile(r"cuneiform cartilage|conus elasticus|vocal ligament|epiglottic ligament|pharyngeal raphe",
                          re.I)
_DIGESTIVE_KEPT = {"Esophagus", "Stomach", "Lip"}
_TERRITORY = re.compile(
    r"aort|vena cava|pulmonary (trunk|artery|vein)|coronary|cardiac vein|coronary sinus|brachiocephalic trunk|"
    r"mesenteric|colic|renal (artery|vein)|hepatic|portal|splenic|celiac|rectal|sigmoid|cystic|ileocolic|"
    r"pancreaticoduodenal|ophthalmic|retinal|ciliary|uterine", re.I)
_MALE_ONLY = re.compile(r"testicular|cremaster|penis|penile|scrot|prostat|vesicul|deferen|epididym|testis", re.I)
_PNS = "FMA9903"
_CNS = {"FMA50801", "FMA7647"}
_NERVE = re.compile(r"nerve|ganglion|plexus|ramus", re.I)
_CNS_NAME = re.compile(r"ventricle|aqueduct|choroid plexus|tentorium|optic (nerve|chiasm|tract)", re.I)
_SENSORY_KEPT = re.compile(r"external ear|lacrimal|nasolacrimal|retinaculum|\bear\b|auricle|auditory|tympan", re.I)
_NOT_FITTED = {"integumentary": "hra-skin", "cardiac": "hra-heart", "lymphatic": "hra-lymphatic",
               "urinary": "hra-urinary", "reproductive": "male-only"}

CONTROLS_PER_BONE = 24
SKIN_SAMPLES = 4000
SKIN_PAIR_MAX_M = 0.03
# How far one bone may turn away from its segment's fit: female ribs slope up to ~40° more than the male ones and
# curled fingers ~95°, while an end-over-end flip of a near-symmetric bone is ~180°.
MAX_REFINE_DEGREES = 120.0
GROUP_SAMPLE = 5000
GAP_TIE = 1.1
# The male long bones are 9-45 mm longer than the female ones even at the global scale, so a rigid fit matches
# one end and overshoots at the other, and whatever attaches there lands past the female bone. These bones are
# also stretched along their length, end to end.
# Fingers count too: each finger is one long piece in BoneHub, straightened in the female hand, and the male
# finger is laid end to end on it so the tendons along it follow.
LONG_BONES = ("CLAVICLE", "HUMERUS", "RADIUS", "ULNA", "FEMUR", "TIBIA", "FIBULA",
              *(f"PHALANGE_HAND_{n}" for n in range(1, 6)), *(f"METACARPAL_{n}" for n in range(1, 6)))
# BoneHub's CT cuts some bone ends off (the right ulna lacks 85 mm). A bone this much shorter than its other
# side, at the same male length, is taken as cut and keeps the other side's proportions.
TRUNCATED_MIN_M = 0.005


def _rule(part: Part, concepts: ElementConcepts, hra_vessel_names: set[str]) -> tuple[bool, str]:
    """(fitted?, reason) for one male part."""
    name, system = part.names["en"], part.system
    if system == "muscular":
        if andreassen_key_for(name):
            return False, "andreassen-dup"
        if _EYE_MUSCLE.match(name):
            return False, "hra-eye"
        return True, "muscular"
    if system == "skeletal":
        stem = bonehub_stem_for(name)
        if name in FIT_ONLY_BONES:
            return True, "fit-only-bone"
        if is_tooth(name):
            return False, "hra-teeth"
        if stem in SEGMENT_FALLBACKS:
            return True, "segment-fallback"
        return False, "bonehub"
    if system == "connective":
        if name.startswith("Intervertebral disk"):
            return False, "hra-disk"
        return True, "connective"
    if system == "respiratory":
        return (True, "larynx-part") if _AIRWAY_KEPT.search(name) else (False, "hra-airway")
    if system == "digestive":
        return (True, "digestive-kept") if name in _DIGESTIVE_KEPT else (False, "hra-digestive")
    if system == "endocrine":
        return True, "endocrine"
    if system in ("arterial", "venous"):
        if re.sub(r" \([^)]*\)$", "", name).lower() in hra_vessel_names:
            return False, "hra-vessel"
        if _TERRITORY.search(name):
            return False, "hra-territory"
        if _MALE_ONLY.search(name):
            return False, "male-only"
        return True, system
    if system == "nervous":
        if concepts.partof & _CNS or _CNS_NAME.search(name):
            return False, "hra-cns"
        if _PNS in concepts.partof or _NERVE.search(name):
            return True, "peripheral-nerve"
        return False, "hra-cns"
    if system == "sensory":
        return (True, "sensory-kept") if _SENSORY_KEPT.search(name) else (False, "hra-eye")
    if system == "urinary" and name.lower().endswith("ureter"):
        return False, "hra-urinary"
    if system in _NOT_FITTED:
        return False, _NOT_FITTED[system]
    raise ValueError(f"sistem BodyParts3D tanpa aturan pemasangan: {system} ({name})")


def select_fitted(parts: list[Part], concepts: dict[str, ElementConcepts], hra_vessel_names: set[str]
                  ) -> tuple[list[Part], list[dict]]:
    selected, report = [], []
    for part in parts:
        kept, reason = _rule(part, concepts.get(part.id, _NO_CONCEPTS), hra_vessel_names)
        report.append({"id": part.id, "name": part.names["en"], "decision": "dipasang" if kept else "dilewati",
                       "reason": reason})
        if kept:
            selected.append(part)
    return selected, report


def _bones_by_stem(bp3d_bones: list[Part], female_bones: dict[str, np.ndarray]
                   ) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Stem → (vertices, faces) of the male bones that stand for one placed female bone (skull pieces merged)."""
    grouped: dict[str, list[Part]] = {}
    for bone in bp3d_bones:
        stem = bonehub_stem_for(bone.names["en"])
        if stem is not None and stem in female_bones:
            grouped.setdefault(stem, []).append(bone)
    merged = {}
    for stem, bones in sorted(grouped.items()):
        mesh = trimesh.util.concatenate([trimesh.Trimesh(b.vertices, b.faces, process=False) for b in bones])
        merged[stem] = (np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces))
    return merged


def _global_start(male: dict[str, tuple[np.ndarray, np.ndarray]], female_bones: dict[str, np.ndarray]) -> Similarity:
    """Similarity from male to female bone centroids. Trunk bones only when there are enough of them: the limbs
    are posed differently in the two bodies and would bias the scale."""
    trunk = sorted(s for s in male if bone_segment(s) == "trunk")
    stems = trunk if len(trunk) >= 3 else sorted(male)
    src = np.array([male[s][0].mean(axis=0) for s in stems])
    dst = np.array([np.asarray(female_bones[s], float).mean(axis=0) for s in stems])
    if len(stems) >= 3:
        return umeyama(src, dst, with_scale=True)
    return Similarity(1.0, np.eye(3), (dst - src).mean(axis=0))


def _group_of(stem: str) -> str:
    segment = bone_segment(stem)
    return segment if segment == "trunk" else f"{segment}-{bone_side(stem)}"


def _mean_gap(source: np.ndarray, target_tree: cKDTree, transform: Similarity) -> float:
    return float(target_tree.query(transform.apply(source))[0].mean())


def _two_way_gap(source: np.ndarray, target: np.ndarray, transform: Similarity) -> float:
    moved = transform.apply(source)
    return float(cKDTree(target).query(moved)[0].mean() + cKDTree(moved).query(target)[0].mean())


def _main_axis(points: np.ndarray) -> np.ndarray:
    return np.linalg.svd(points - points.mean(axis=0), full_matrices=False)[2][0]


def _group_transform(source: np.ndarray, target: np.ndarray, start: Similarity) -> Similarity:
    """Rigid fit of one skeleton segment at the global scale. ICP starts from the global rotation and from the
    male segment's main axis laid on the female one (both ways, four rolls about it), each with matched centroids;
    the fit with the smallest two-way gap wins. One start is not enough: a hand can be turned 90° between the
    two bodies, and ICP from the wrong start settles with bones slid onto their neighbours."""
    rng = np.random.default_rng(37)
    src = source if len(source) <= GROUP_SAMPLE else source[rng.choice(len(source), GROUP_SAMPLE, replace=False)]
    dst = target if len(target) <= GROUP_SAMPLE else target[rng.choice(len(target), GROUP_SAMPLE, replace=False)]
    turned = start.rotation @ _main_axis(src)
    axis = _main_axis(dst)
    rotations = [start.rotation]
    for sign in (1.0, -1.0):
        align = rotation_between(turned, sign * axis) @ start.rotation
        for degrees in (0, 90, 180, 270):
            rotations.append(Rotation.from_rotvec(axis * np.radians(degrees)).as_matrix() @ align)
    fits = []
    for rotation in rotations:
        init = Similarity(start.scale, rotation, dst.mean(axis=0) - start.scale * rotation @ src.mean(axis=0))
        found = icp(src, dst, init, with_scale=False)
        turn = np.linalg.norm(Rotation.from_matrix(found.rotation @ start.rotation.T).as_rotvec())
        fits.append((_two_way_gap(src, dst, found), turn, found))
    # Near-symmetric bones (a phalanx, a long bone) fit almost as well upside down; among fits within 10% of the
    # best gap, the one turned least from the global rotation is the anatomical one.
    best_gap = min(gap for gap, _, _ in fits)
    return min((f for f in fits if f[0] <= best_gap * GAP_TIE + 1e-4), key=lambda f: f[1])[2]


def stem_transforms(male: dict[str, tuple[np.ndarray, np.ndarray]], female_bones: dict[str, np.ndarray]
                    ) -> dict[str, Similarity]:
    """Male bone → placed female bone, one rigid transform per stem at the global scale.

    Each skeleton segment (trunk, or e.g. the left hand) is first matched as a whole, so differently posed limbs
    and small look-alike bones cannot flip or swap; each bone then refines from its segment's transform and
    keeps the refinement only if it fits better and turns less than MAX_REFINE_DEGREES away from it. A free
    per-bone scale is not allowed: ICP with scale inflates small bones until every target point has a neighbour
    (scales up to 22 were seen on real hand bones)."""
    start = _global_start(male, female_bones)
    groups: dict[str, list[str]] = {}
    for stem in sorted(male):
        groups.setdefault(_group_of(stem), []).append(stem)
    transforms: dict[str, Similarity] = {}
    for stems in groups.values():
        source = np.concatenate([male[s][0] for s in stems])
        target = np.concatenate([np.asarray(female_bones[s], float) for s in stems])
        group = _group_transform(source, target, start)
        for stem in stems:
            vertices, target_stem = male[stem][0], np.asarray(female_bones[stem], float)
            tree = cKDTree(target_stem)
            # From the segment's fit as it is, and with the bone's centroid moved onto its counterpart's (a male
            # rib can land between two female ribs).
            shifted = Similarity(group.scale, group.rotation,
                                 group.translation + target_stem.mean(axis=0) - group.apply(vertices).mean(axis=0))
            best, best_gap = group, _mean_gap(vertices, tree, group)
            for init in (group, shifted):
                refined = icp(vertices, target_stem, init, with_scale=False)
                turn = np.degrees(np.linalg.norm(Rotation.from_matrix(refined.rotation @ group.rotation.T).as_rotvec()))
                gap = _mean_gap(vertices, tree, refined)
                if turn < MAX_REFINE_DEGREES and gap < best_gap:
                    best, best_gap = refined, gap
            transforms[stem] = best
    return transforms


class AxisStretch:
    """Moves points along one axis so that the span starting at `source_low` starts at `target_low` and is
    `ratio` times as long."""

    def __init__(self, axis: np.ndarray, source_low: float, target_low: float, ratio: float):
        self.axis, self.source_low, self.target_low, self.ratio = axis, source_low, target_low, ratio

    def apply(self, points: np.ndarray) -> np.ndarray:
        along = points @ self.axis
        return points + (self.target_low + (along - self.source_low) * self.ratio - along)[:, None] * self.axis


def long_bone_stretches(male: dict[str, tuple[np.ndarray, np.ndarray]], female_bones: dict[str, np.ndarray],
                        transforms: dict[str, Similarity]) -> dict[str, AxisStretch]:
    """For each long bone, the stretch that lays the rigidly placed male bone end to end on the female one."""
    spans = {}
    for stem in male:
        base = stem.rsplit("_", 1)[0]
        if base not in LONG_BONES:
            continue
        target = np.asarray(female_bones[stem], float)
        axis = _main_axis(target)
        placed, along = transforms[stem].apply(male[stem][0]) @ axis, target @ axis
        spans[stem] = (base, axis, placed.min(), placed.max(), along.min(), along.max())
    stretches = {}
    for stem, (base, axis, m_lo, m_hi, f_lo, f_hi) in spans.items():
        own = (f_hi - f_lo) / (m_hi - m_lo)
        ratio = max((s[5] - s[4]) / (s[3] - s[2]) for s in spans.values() if s[0] == base)
        length = ratio * (m_hi - m_lo)
        if length - (f_hi - f_lo) <= TRUNCATED_MIN_M:
            stretches[stem] = AxisStretch(axis, m_lo, f_lo, own)
        elif m_hi - f_hi >= f_lo - m_lo:  # the far end is the cut one
            stretches[stem] = AxisStretch(axis, m_lo, f_lo, ratio)
        else:
            stretches[stem] = AxisStretch(axis, m_lo, f_hi - length, ratio)
    return stretches


def _skin_pairs(bp3d_skin: Part, warp1: ThinPlateWarp, skin: SkinField) -> tuple[np.ndarray, np.ndarray]:
    mesh = trimesh.Trimesh(bp3d_skin.vertices, bp3d_skin.faces, process=False)
    points, face_index = sample_surface(mesh, SKIN_SAMPLES, seed=33)
    moved = warp1(points)
    normals = np.asarray(mesh.face_normals[face_index], dtype=np.float64)
    distance, index = cKDTree(skin.points).query(moved)
    keep = (distance < SKIN_PAIR_MAX_M) & (np.einsum("ij,ij->i", normals, skin.normals[index]) > 0.5)
    return moved[keep], skin.points[index[keep]]


def fit_bp3d(selected: list[Part], bp3d_bones: list[Part], bp3d_skin: Part | None,
             female_bones: dict[str, np.ndarray], skin: SkinField, clamp_report: list[dict] | None = None) -> list[Part]:
    male = _bones_by_stem(bp3d_bones, female_bones)
    if not male:
        raise ValueError("tidak ada tulang BodyParts3D yang berpadanan dengan tulang perempuan")
    transforms = stem_transforms(male, female_bones)
    stretches = long_bone_stretches(male, female_bones, transforms)
    sources, targets = [], []
    for stem, (vertices, faces) in male.items():
        controls = sample_control_points(vertices, faces, CONTROLS_PER_BONE, seed=31)
        sources.append(controls)
        placed = transforms[stem].apply(controls)
        targets.append(stretches[stem].apply(placed) if stem in stretches else placed)
    sources, targets = np.concatenate(sources), np.concatenate(targets)
    warp1 = ThinPlateWarp.fit(sources, targets)
    warp2 = None
    if bp3d_skin is not None:
        moved, matched = _skin_pairs(bp3d_skin, warp1, skin)
        warp2 = ThinPlateWarp.fit(np.concatenate([moved, targets]), np.concatenate([matched, targets]),
                                  smoothing=1e-3)
    fitted = []
    for part in selected:
        vertices = warp1(part.vertices)
        if warp2 is not None:
            vertices = warp2(vertices)
        clamped = skin.clamp_inside(skin.settle_inside(vertices, margin=0.001), margin=0.001)
        if clamp_report is not None:
            moved = np.linalg.norm(clamped - vertices, axis=1)
            clamp_report.append({"id": part.id, "fraction": float(np.mean(moved > 0.005)),
                                 "max_mm": float(moved.max() * 1000)})
        fitted.append(replace(part, origin="dipasang-dari-laki-laki", source="bodyparts3d", vertices=clamped))
    return fitted
