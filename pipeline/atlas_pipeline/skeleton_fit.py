"""Place the BoneHub (CT) bones in the HRA female frame.

The trunk gets one similarity transform. Thigh, kneecap and shank are matched bone by bone to HRA's own leg bones.
Arms, hands and feet have no HRA bones, and the HRA skin stands in a different pose than the lying CT body, so
those segments are turned at their joints to follow the skin (see the plan, Task 6).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np
import trimesh
from scipy.optimize import minimize
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from .bonehub import bone_name_en, bone_segment, bone_side
from .checks import signed_surface_distance
from .finger_pose import StraightDigit, centerline as digit_centerline, skin_fingers
from .hra_glb import HraMesh
from .parts import Part
from .registration import Similarity, mean_distance_mm, rigid_with_scale, umeyama
from .skin_field import SkinField

TRUNK_PAIRS: dict[str, tuple[str, ...]] = {
    **{f"VERTEBRA_C{i}": (f"VH_F_cervical_vertebra_{i}",) for i in range(1, 8)},
    **{f"VERTEBRA_T{i}": (f"VH_F_thoracic_vertebra_{i}",) for i in range(1, 13)},
    **{f"VERTEBRA_L{i}": (f"VH_F_lumbar_vertebra_{i}",) for i in range(1, 7)},
    "SACRUM": ("VH_F_sacrum", "VH_F_coccyx"),
    "STERNUM": ("VH_F_sternum", "VH_F_manubrium"),
    "HIP_LEFT": ("VH_F_ilium_compact_bone_L",),
    "HIP_RIGHT": ("VH_F_ilium_compact_bone_R",),
}
LEG_PAIRS: dict[str, dict[str, tuple[str, ...]]] = {
    "thigh": {"FEMUR_LEFT": ("VH_F_femur_L",), "FEMUR_RIGHT": ("VH_F_femur_R",)},
    "patella": {"PATELLA_LEFT": ("VH_F_patella_L",), "PATELLA_RIGHT": ("VH_F_patella_R",)},
    "shank": {"TIBIA_LEFT": ("VH_F_tibia_L",), "FIBULA_LEFT": ("VH_F_fibula_L",),
              "TIBIA_RIGHT": ("VH_F_tibia_R",), "FIBULA_RIGHT": ("VH_F_fibula_R",)},
}
# Stems whose reposed segment could not be placed inside the skin; they are replaced by fitted BodyParts3D bones.
SEGMENT_FALLBACKS: frozenset[str] = frozenset()

# Long bones the CT may have cut short at the elbow; one shorter than this share of its partner is replaced by
# the partner, mirrored.
MIRROR_STEMS = ("HUMERUS", "RADIUS", "ULNA")
MIRROR_SHORT = 0.95
# The intact neighbour next to the end of each bone that the CT kept.
MIRROR_ANCHOR = {"HUMERUS": "SCAPULA", "RADIUS": "LUNATE", "ULNA": "LUNATE"}
ARM_SEGMENTS = ("girdle", "upperarm", "forearm", "hand")
# Overlap allowed where two bones meet (the CT surfaces of neighbouring bones touch, and cartilage is thin).
JOINT_OVERLAP_M = 0.001
FOOT_TURN_DEGREES = 20.0
# The right shoulder girdle and humerus are fitted onto the left ones, mirrored (the skin is nearly symmetric).
MIRROR_SHOULDERS = True
# How far an arm segment may shift off its joint to stay inside the skin (a joint gap this wide stays hidden).
ARM_JOINT_SLACK_M = 0.005
FOOT_SHIFT_M = 0.006
JAW_STEP_DEGREES = 0.5
# Soft tissue over the bony chin in adults is about 10-12 mm.
CHIN_SOFT_TISSUE_M = 0.010
MARGINS = {"girdle": 0.003, "upperarm": 0.008, "forearm": 0.005, "hand": 0.002, "foot": 0.002}
OUTSIDE_MM = 2.0
_ARM_X = 0.15
_SLICE_STEP = 0.01
_SLICE_HALF = 0.003
_LINK = 0.015
# A finger bone wider than the skin finger around it is slimmed step by step until it is covered.
THIN_STEPS = (1.0, 0.95, 0.9, 0.85, 0.8, 0.75)
THIN_MARGIN = 0.0005
DIGIT_SCALE = (0.8, 1.1)
ARM_SHRINK = 0.9
ARM_GROW = 1.04
# An arm hanging at rest is not fully straight: the elbow keeps this share of the full reach.
ARM_BENT = 0.97
# The forearm meets the hand (_meet_wrist): humerus points this close to the elbow show the hinge, radius points
# this close to the wrist are matched to the hand, and the weights of staying inside the skin and of turning the
# humerus against reaching the hand (squared metres; squared radians).
ELBOW_HINGE_RADIUS_M = 0.035
HINGE_TEST_DEGREES = 25.0
WRIST_MATCH_RADIUS_M = 0.02
ARM_SKIN_WEIGHT = 4.0
ARM_TURN_WEIGHT = 1e-4
WRIST_ANGLE_WEIGHT = 0.01
ARM_GROW_WEIGHT = 0.01
THUMB_SHRINK = 0.85


@dataclass
class SkeletonFit:
    trunk: Similarity
    placement: dict[str, Similarity | StraightDigit]
    segment_of: dict[str, str]
    report: dict = field(default_factory=dict)
    fallback: frozenset[str] = frozenset()
    mirrored: frozenset[str] = frozenset()


# --- helpers --------------------------------------------------------------------------------------------------

def _sample(points: np.ndarray, count: int, seed: int) -> np.ndarray:
    points = np.asarray(points, dtype=np.float64)
    if len(points) <= count:
        return points
    return points[np.random.default_rng(seed).choice(len(points), count, replace=False)]


def rotation_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Smallest rotation taking direction a to direction b."""
    a = np.asarray(a, float) / np.linalg.norm(a)
    b = np.asarray(b, float) / np.linalg.norm(b)
    axis = np.cross(a, b)
    sin, cos = np.linalg.norm(axis), float(np.dot(a, b))
    if sin < 1e-12:
        if cos > 0:
            return np.eye(3)
        helper = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
        axis = np.cross(a, helper)
        return Rotation.from_rotvec(np.pi * axis / np.linalg.norm(axis)).as_matrix()
    return Rotation.from_rotvec(axis / sin * np.arctan2(sin, cos)).as_matrix()


def about(pivot: np.ndarray, rotation: np.ndarray, shift: np.ndarray | None = None) -> Similarity:
    """Rotation about a pivot point, then an optional shift."""
    pivot = np.asarray(pivot, float)
    translation = pivot - rotation @ pivot + (np.zeros(3) if shift is None else shift)
    return Similarity(1.0, rotation, translation)


def _main_axis(points: np.ndarray) -> np.ndarray:
    centred = points - points.mean(axis=0)
    return np.linalg.svd(centred, full_matrices=False)[2][0]


def _smallest_axis(points: np.ndarray) -> np.ndarray:
    centred = points - points.mean(axis=0)
    return np.linalg.svd(centred, full_matrices=False)[2][2]


def _ends(points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(projection on the main axis, vertex at the low end, vertex at the high end)."""
    axis = _main_axis(points)
    projection = points @ axis
    return projection, points[projection.argmin()], points[projection.argmax()]


def _end_near(points: np.ndarray, near: np.ndarray, length: float) -> np.ndarray:
    """Centroid of the vertices within `length` of the bone end closest to `near`."""
    projection, low, high = _ends(points)
    if np.linalg.norm(low - near) <= np.linalg.norm(high - near):
        return points[projection <= projection.min() + length].mean(axis=0)
    return points[projection >= projection.max() - length].mean(axis=0)


def _end_far(points: np.ndarray, near: np.ndarray, length: float) -> np.ndarray:
    projection, low, high = _ends(points)
    if np.linalg.norm(low - near) > np.linalg.norm(high - near):
        return points[projection <= projection.min() + length].mean(axis=0)
    return points[projection >= projection.max() - length].mean(axis=0)


def _extreme_near(points: np.ndarray, near: np.ndarray) -> np.ndarray:
    _, low, high = _ends(points)
    return low if np.linalg.norm(low - near) <= np.linalg.norm(high - near) else high


def point_along(polyline: np.ndarray, origin: np.ndarray, distance: float) -> np.ndarray:
    """First point on the polyline (walked from its start) at `distance` from `origin`; the last point if none."""
    d = np.linalg.norm(polyline - origin, axis=1)
    for i in range(1, len(polyline)):
        if d[i - 1] <= distance <= d[i]:
            a, b = polyline[i - 1], polyline[i]
            # Solve |a + u (b - a) - origin| = distance for u in [0, 1].
            ab, ao = b - a, a - origin
            qa, qb, qc = ab @ ab, 2 * ab @ ao, ao @ ao - distance ** 2
            disc = max(qb * qb - 4 * qa * qc, 0.0)
            u = (-qb + np.sqrt(disc)) / (2 * qa) if qa > 0 else 0.0
            return a + np.clip(u, 0.0, 1.0) * ab
    return polyline[-1]


def _outside_cost(points: np.ndarray, skin: SkinField, margin: float) -> float:
    excess = np.maximum(skin.signed(points) + margin, 0.0)
    return float(np.mean(excess ** 2))


def _refine(points: np.ndarray, pivot: np.ndarray, skin: SkinField, margin: float,
            max_degrees: float, max_shift: float) -> Similarity:
    """Small rotation about `pivot` plus shift that pushes `points` inside the skin by `margin`."""
    if _outside_cost(points, skin, margin) == 0.0:
        return Similarity.identity()
    limit = np.radians(max_degrees)

    def transform(x: np.ndarray) -> Similarity:
        return about(pivot, Rotation.from_rotvec(x[:3]).as_matrix(), x[3:] if len(x) > 3 else None)

    def cost(x: np.ndarray) -> float:
        return _outside_cost(transform(x).apply(points), skin, margin)

    size = 6 if max_shift > 0 else 3
    bounds = [(-limit, limit)] * 3 + [(-max_shift, max_shift)] * (size - 3)
    result = minimize(cost, np.zeros(size), method="Powell", bounds=bounds,
                      options={"xtol": 1e-4, "ftol": 1e-12, "maxfev": 4000})
    best = transform(result.x)
    return best if cost(result.x) < _outside_cost(points, skin, margin) else Similarity.identity()


def _search_then_refine(points: np.ndarray, pivot: np.ndarray, skin: SkinField, margin: float,
                        grid_degrees: Sequence[float], max_degrees: float) -> Similarity:
    """Best turn about `pivot` from a coarse grid of rotation vectors, then a local refinement around it. Powell
    alone stalls in local minima when the CT pose is far from the skin's (curled fingers, shrugged shoulders)."""
    if _outside_cost(points, skin, margin) == 0.0:
        return Similarity.identity()
    best, best_cost = Similarity.identity(), _outside_cost(points, skin, margin)
    angles = np.radians(np.asarray(grid_degrees, dtype=np.float64))
    for x in angles:
        for y in angles:
            for z in angles:
                turn = about(pivot, Rotation.from_rotvec([x, y, z]).as_matrix())
                cost = _outside_cost(turn.apply(points), skin, margin)
                if cost < best_cost - 1e-12:
                    best, best_cost = turn, cost
    return _refine(best.apply(points), pivot, skin, margin, max_degrees, 0.0).compose(best)


# --- pairs ----------------------------------------------------------------------------------------------------

def fit_pairs(bones: dict[str, trimesh.Trimesh], targets: dict[str, np.ndarray], stems: Sequence[str],
              init: Similarity, with_scale: bool, recenter: bool = True, iterations: int = 60) -> Similarity:
    """ICP over several bones at once; each target point is matched only to points of its own bone.
    `recenter` first moves the transformed bones' centroid onto the targets' centroid (for complete targets)."""
    stems = [s for s in stems if s in bones and s in targets]
    src = {s: _sample(bones[s].vertices, 20_000, seed=5) for s in stems}
    dst = {s: _sample(targets[s], 6_000, seed=6) for s in stems}
    trees = {s: cKDTree(src[s]) for s in stems}
    transform = init
    if recenter:
        moved = np.concatenate([transform.apply(src[s]) for s in stems])
        wanted = np.concatenate([dst[s] for s in stems])
        transform = Similarity(transform.scale, transform.rotation,
                               transform.translation + wanted.mean(axis=0) - moved.mean(axis=0))
    for fraction in (1.0, 0.9):
        previous = np.inf
        for _ in range(iterations):
            inverse = transform.inverse()
            pairs_src, pairs_dst = [], []
            for s in stems:
                _, idx = trees[s].query(inverse.apply(dst[s]))
                pairs_src.append(src[s][idx])
                pairs_dst.append(dst[s])
            a, b = np.concatenate(pairs_src), np.concatenate(pairs_dst)
            distance = np.linalg.norm(transform.apply(a) - b, axis=1)
            keep = distance <= np.quantile(distance, fraction)
            transform = umeyama(a[keep], b[keep]) if with_scale else rigid_with_scale(a[keep], b[keep], init.scale)
            error = float(distance[keep].mean())
            if abs(previous - error) < 1e-9:
                break
            previous = error
    return transform


# --- limbs ----------------------------------------------------------------------------------------------------

def _components(points: np.ndarray) -> list[np.ndarray]:
    if len(points) == 0:
        return []
    pairs = cKDTree(points).query_pairs(_LINK, output_type="ndarray")
    graph = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(points), len(points)))
    count, labels = connected_components(graph, directed=False)
    return [points[labels == k] for k in range(count) if (labels == k).sum() >= 20]


def limb_centerline(skin: SkinField, side: str, below_y: float) -> np.ndarray:
    """Centres of the arm's skin cross-sections every 1 cm below `below_y`, top to bottom. Slices where the arm
    is not yet separate from the trunk are skipped; the line ends at the first slice without the arm."""
    sign = 1.0 if side == "left" else -1.0
    points = skin.points
    line: list[np.ndarray] = []
    y = below_y
    lowest = points[:, 1].min()
    while y > lowest:
        slab = points[np.abs(points[:, 1] - y) < _SLICE_HALF]
        # The bounding-box centre of a cross-section is its centre even where the skin samples are uneven.
        candidates = [(c.min(axis=0) + c.max(axis=0)) / 2 for c in _components(slab)
                      if sign * c.mean(axis=0)[0] > _ARM_X]
        if candidates:
            if line:
                previous = line[-1]
                centre = min(candidates, key=lambda c: np.linalg.norm(c[[0, 2]] - previous[[0, 2]]))
                if np.linalg.norm(centre[[0, 2]] - previous[[0, 2]]) > 0.06:
                    break
            else:
                centre = max(candidates, key=lambda c: sign * c[0])
            line.append(np.array([centre[0], y, centre[2]]))
        elif line:
            break
        y -= _SLICE_STEP
    line_array = np.array(line)
    if len(line_array) >= 3:  # light smoothing of sampling noise; keep the two ends
        smooth = line_array.copy()
        smooth[1:-1, [0, 2]] = (line_array[:-2, [0, 2]] + line_array[1:-1, [0, 2]] + line_array[2:, [0, 2]]) / 3
        line_array = smooth
    return line_array


def _fit_onto(points_ct: np.ndarray, target: np.ndarray, start: Similarity) -> Similarity:
    """Rigid fit (keeping `start`'s scale) of bones onto target points, by ICP from `start`."""
    placed = start.apply(_sample(np.asarray(points_ct, dtype=np.float64), 3000, seed=27))
    found, _, _ = trimesh.registration.icp(placed, np.asarray(target, dtype=np.float64), max_iterations=60,
                                           reflection=False, scale=False)
    turn = Similarity(1.0, found[:3, :3], found[:3, 3])
    return turn.compose(start)


def repose_arm(bones: dict[str, np.ndarray], parent: Similarity, centerline: np.ndarray, skin: SkinField,
               side: str, faces: dict[str, np.ndarray] | None = None,
               mirror_of: dict[str, np.ndarray] | None = None,
               wrist_shift: Similarity | None = None) -> dict[str, Similarity]:
    """Place one arm from the shoulder girdle to the fingertips. `mirror_of` holds, for "girdle" and "upperarm",
    the other arm's placed bones mirrored across the midline: the skin is nearly symmetric, so when they are
    given this arm's girdle and humerus are fitted onto them, which keeps the two shoulders alike."""
    s = side.upper()
    get = lambda name: np.asarray(bones[f"{name}_{s}"], dtype=np.float64)  # noqa: E731
    clavicle, scapula, humerus = get("CLAVICLE"), get("SCAPULA"), get("HUMERUS")
    forearm_ct = np.concatenate([get("RADIUS"), get("ULNA")])
    hand_stems = [k for k in bones if k.endswith(f"_{s}") and bone_segment(k) == "hand"]
    hand_ct = np.concatenate([np.asarray(bones[k], float) for k in hand_stems])

    # Joint centres in the CT frame. The sternoclavicular joint is the clavicle's end nearest the midline, judged
    # in the trunk's (atlas) frame: the CT frame's midline is not at x = 0.
    sc_joint = clavicle[np.abs(parent.apply(clavicle)[:, 0]).argmin()]
    projection, low, high = _ends(humerus)
    top_is_high = high[1] >= low[1]
    shoulder = humerus[projection >= projection.max() - 0.025].mean(axis=0) if top_is_high \
        else humerus[projection <= projection.min() + 0.025].mean(axis=0)
    humerus_distal = low if top_is_high else high
    elbow = (humerus_distal + 0.5 * (_extreme_near(get("RADIUS"), humerus_distal)
                                     + _extreme_near(get("ULNA"), humerus_distal))) / 2
    wrist = _end_far(get("RADIUS"), elbow, 0.015)
    tip_bone = bones.get(f"PHALANGE_HAND_3_{s}")
    hand_tip = _end_far(np.asarray(tip_bone, float), wrist, 0.010) if tip_bone is not None \
        else hand_ct[np.linalg.norm(hand_ct - wrist, axis=1).argmax()]

    # 1. Shoulder girdle: turn at the sternoclavicular joint until it sits inside the skin. A coarse grid over
    #    elevation (about the front-back axis) and protraction (about the vertical) comes first, because Powell
    #    alone stops in a local minimum when the CT shoulder is shrugged. The humeral head counts too: it moves
    #    with the girdle, and the upper arm hangs from it.
    head = humerus[np.linalg.norm(humerus - shoulder, axis=1) < 0.025]
    girdle_points = parent.apply(np.concatenate([_sample(np.concatenate([clavicle, scapula]), 1500, seed=8),
                                                 _sample(head, 300, seed=13)]))
    sc_f = parent.apply(sc_joint)
    best_grid, best_cost = Similarity.identity(), _outside_cost(girdle_points, skin, MARGINS["girdle"])
    for elevation in np.radians(np.arange(-25, 26, 5)):
        for protraction in np.radians(np.arange(-25, 26, 5)):
            turn = about(sc_f, Rotation.from_euler("zy", [elevation, protraction]).as_matrix())
            cost = _outside_cost(turn.apply(girdle_points), skin, MARGINS["girdle"])
            if cost < best_cost - 1e-12:
                best_grid, best_cost = turn, cost
    refined = _refine(best_grid.apply(girdle_points), sc_f, skin, MARGINS["girdle"], 10.0, 0.0)
    girdle = refined.compose(best_grid).compose(parent)
    if mirror_of and "girdle" in mirror_of:
        girdle = _fit_onto(np.concatenate([clavicle, scapula]), mirror_of["girdle"], girdle)

    # 2-4. Upper arm, forearm and hand follow the arm's centreline.
    scale = parent.scale
    shoulder_f = girdle.apply(shoulder)
    elbow_target = point_along(centerline, shoulder_f, scale * np.linalg.norm(elbow - shoulder))
    upper = about(shoulder_f, rotation_between(girdle.rotation @ (elbow - shoulder), elbow_target - shoulder_f)) \
        .compose(girdle)
    if mirror_of and "upperarm" in mirror_of:
        upper = _fit_onto(humerus, mirror_of["upperarm"], upper)
    elbow_f = upper.apply(elbow)
    wrist_target = point_along(centerline, elbow_f, scale * np.linalg.norm(wrist - elbow))
    fore = about(elbow_f, rotation_between(upper.rotation @ (wrist - elbow), wrist_target - elbow_f)).compose(upper)
    wrist_f = fore.apply(wrist)
    tip_target = centerline[-1]
    hand = about(wrist_f, rotation_between(fore.rotation @ (hand_tip - wrist), tip_target - wrist_f)).compose(fore)

    # Roll hand and forearm about their axes so the palm faces the way the skin's hand does.
    palm_stems = [f"METACARPAL_{i}_{s}" for i in (2, 3, 4, 5) if f"METACARPAL_{i}_{s}" in bones]
    below = centerline[centerline[:, 1] < wrist_f[1]]
    if palm_stems and len(below):
        near_hand = cKDTree(below).query(skin.points, distance_upper_bound=0.05)[0] < np.inf
        hand_skin = skin.points[near_hand & (skin.points[:, 1] < wrist_f[1])]
        if len(hand_skin) > 50:
            axis = (tip_target - wrist_f) / np.linalg.norm(tip_target - wrist_f)
            current = hand.rotation @ _smallest_axis(np.concatenate([np.asarray(bones[k], float) for k in palm_stems]))
            wanted = _smallest_axis(hand_skin)
            flat = lambda v: v - (v @ axis) * axis  # noqa: E731
            c, w = flat(current), flat(wanted)
            if np.linalg.norm(c) > 1e-6 and np.linalg.norm(w) > 1e-6:
                angles = []
                for candidate in (w, -w):
                    angle = np.arctan2(np.cross(c, candidate) @ axis, c @ candidate)
                    angles.append(angle)
                angle = min(angles, key=abs)
                hand = about(wrist_f, Rotation.from_rotvec(axis * angle).as_matrix()).compose(hand)
                fore_axis = (wrist_f - elbow_f) / np.linalg.norm(wrist_f - elbow_f)
                fore = about(elbow_f, Rotation.from_rotvec(fore_axis * angle).as_matrix()).compose(fore)

    # 5. Refine each segment a little by turning it at its joint, with at most ARM_JOINT_SLACK_M of shift so the
    #    joints stay together;
    #    children follow their parent's correction.
    placed = {"girdle": girdle, "upperarm": upper, "forearm": fore, "hand": hand}
    pieces = {"upperarm": humerus, "forearm": forearm_ct, "hand": hand_ct}
    pivots = {"upperarm": shoulder, "forearm": elbow, "hand": wrist}
    for index, segment in enumerate(ARM_SEGMENTS[1:3], start=1):
        if mirror_of and segment in mirror_of:
            continue
        points = placed[segment].apply(_sample(pieces[segment], 1500, seed=9 + index))
        delta = _refine(points, placed[segment].apply(pivots[segment]), skin, MARGINS[segment], 10.0, ARM_JOINT_SLACK_M)
        for child in ARM_SEGMENTS[index:]:
            placed[child] = delta.compose(placed[child])

    # 6. Hand: the CT fingers are curled differently from the skin's hand, so the palm (carpals and metacarpals)
    #    is placed first — best roll about the hand axis, then a wider refinement — and each digit then turns
    #    at its own knuckle (the thumb, with its metacarpal, at its base).
    palm_stems = [k for k in hand_stems if "PHALANGE" not in k and not k.startswith("METACARPAL_1_")]
    palm_ct = np.concatenate([np.asarray(bones[k], float) for k in palm_stems])
    hand = placed["hand"]
    wrist_f = hand.apply(wrist)
    axis = hand.apply(palm_ct).mean(axis=0) - wrist_f
    axis /= np.linalg.norm(axis)
    palm_points = _sample(palm_ct, 1500, seed=14)
    best_roll, best_cost = Similarity.identity(), np.inf
    for degrees in range(-60, 61, 10):
        roll = about(wrist_f, Rotation.from_rotvec(axis * np.radians(degrees)).as_matrix())
        cost = _outside_cost(roll.compose(hand).apply(palm_points), skin, MARGINS["hand"])
        if cost < best_cost - 1e-12:
            best_roll, best_cost = roll, cost
    hand = best_roll.compose(hand)
    turn = _refine(hand.apply(_sample(palm_ct, 2500, seed=15)), wrist_f, skin, MARGINS["hand"], 25.0, 0.015)
    hand = turn.compose(hand)
    placed["hand"] = hand
    straight = _straight_fingers(bones, faces or {}, placed, skin, s, shoulder, elbow, wrist,
                                 wrist_shift or Similarity.identity())
    if straight is not None:
        placed.update(straight)
        return placed
    for n in range(1, 6):
        phalanges, metacarpal = f"PHALANGE_HAND_{n}_{s}", f"METACARPAL_{n}_{s}"
        if phalanges not in bones or metacarpal not in bones:
            continue
        metacarpal_f = hand.apply(np.asarray(bones[metacarpal], float))
        group = [phalanges]
        if n == 1:
            if f"TRAPEZIUM_{s}" not in bones:
                continue
            pivot = _end_near(metacarpal_f, hand.apply(np.asarray(bones[f"TRAPEZIUM_{s}"], float)).mean(axis=0), 0.008)
            group.append(metacarpal)
        else:
            pivot = _end_near(metacarpal_f, hand.apply(np.asarray(bones[phalanges], float)).mean(axis=0), 0.008)
        points = hand.apply(_sample(np.concatenate([np.asarray(bones[g], float) for g in group]), 1500, seed=16 + n))
        turn = _search_then_refine(points, pivot, skin, 0.0015, (-80, -40, 0, 40, 80), 25.0)
        placed[f"digit{n}"] = turn.compose(hand)
    return placed


def _straight_fingers(bones: dict[str, np.ndarray], faces: dict[str, np.ndarray], placed: dict[str, Similarity],
                      skin: SkinField, s: str, shoulder: np.ndarray, elbow: np.ndarray,
                      wrist: np.ndarray, wrist_shift: Similarity | None = None) -> dict | None:
    """Anchor the hand on the skin's fingers and lay each finger, unbent, from its knuckle to its tip.

    The CT arm is a little longer than the room inside the skin's arm (or, where the CT cut the forearm short,
    shorter). Placing the arm from the shoulder down therefore left the hand a few centimetres off, with the
    fingers curled up inside the palm. Here the hand is placed first, from the skin's fingers, and the arm is
    made to meet it. Returns None when the five fingers or the finger meshes cannot be found, so the caller can
    fall back to turning the fingers rigidly."""
    names = {n: (f"PHALANGE_HAND_{n}_{s}", f"METACARPAL_{n}_{s}") for n in range(1, 6)}
    if f"TRAPEZIUM_{s}" not in bones or any(p not in faces or p not in bones or m not in bones
                                             for p, m in names.values()):
        return None
    hand, fore = placed["hand"], placed["forearm"]
    shoulder_f, elbow_f, wrist_f = placed["upperarm"].apply(shoulder), fore.apply(elbow), fore.apply(wrist)
    fingers = skin_fingers(skin.points, wrist_f, elbow_f)
    if len(fingers) != 5:
        return None
    get = lambda name: np.asarray(bones[name], dtype=np.float64)  # noqa: E731
    lines, heads = {}, {}
    for n, (phalanges, metacarpal) in names.items():
        heads[n] = _end_near(get(metacarpal), get(phalanges).mean(axis=0), 0.008)
        lines[n] = digit_centerline(get(phalanges), faces[phalanges], heads[n])
    # Which tip is whose: the thumb's is nearest the wrist, the rest follow the order of the knuckles.
    fingers.sort(key=lambda finger: np.linalg.norm(finger[0] - wrist_f))
    across = hand.apply(heads[5]) - hand.apply(heads[2])
    order = {1: fingers[0], **dict(zip((2, 3, 4, 5), sorted(fingers[1:], key=lambda finger: finger[0] @ across)))}
    target = {n: finger[0] for n, finger in order.items()}
    axis = {n: finger[1] for n, finger in order.items()}
    # How far each finger reaches past the start of its line once straightened (the line itself stops short of
    # the bone's ends), and from its knuckle.
    reach = {}
    for n, (phalanges, _) in names.items():
        straight = StraightDigit(lines[n], Similarity.identity())
        reach[n] = float(((straight.straighten(get(phalanges)) - lines[n][0]) @ straight.direction).max())
    span = {n: float(np.linalg.norm(lines[n][0] - heads[n])) + reach[n]
            for n in names}

    # The hand goes where the skin's fingers put it: each knuckle on the line of its skin finger, a finger's
    # length back from the tip. That leaves the roll about the row of knuckles open; the carpals settle it by
    # going to the middle of the skin's wrist, the ring of skin as far behind the knuckles as they are.
    carpals = np.concatenate([get(k) for k in bones if k.endswith(f"_{s}") and bone_segment(k) == "hand"
                              and "PHALANGE" not in k and "METACARPAL" not in k])
    wanted = np.array([target[n] - hand.scale * span[n] * axis[n] for n in (2, 3, 4, 5)])
    middle, back = wanted.mean(axis=0), -np.mean([axis[n] for n in (2, 3, 4, 5)], axis=0)
    behind = hand.scale * float(np.linalg.norm(carpals.mean(axis=0) - np.mean([heads[n] for n in (2, 3, 4, 5)],
                                                                             axis=0)))
    offset = skin.points - middle
    gap = np.linalg.norm(offset, axis=1)
    ring = skin.points[(np.abs(gap - behind) < 0.006) & (offset @ back > 0.6 * behind * np.linalg.norm(back))]
    if len(ring) < 30:
        return None
    knuckles = np.array([hand.apply(heads[n]) for n in (2, 3, 4, 5)] + [hand.apply(carpals.mean(axis=0))])
    hand = _weighted_rigid(knuckles, np.vstack([wanted, ring.mean(axis=0)]),
                           np.array([1.0, 1.0, 1.0, 1.0, 0.25])).compose(hand)
    palm = np.concatenate([get(k) for k in bones if k.endswith(f"_{s}") and bone_segment(k) == "hand"
                           and "PHALANGE" not in k and not k.startswith("METACARPAL_1_")])
    hand = _refine(hand.apply(_sample(palm, 2500, seed=21)), hand.apply(wrist), skin, MARGINS["hand"], 10.0,
                   0.005).compose(hand)
    # The arm then has to end at that wrist, with shoulder and elbow kept together: the elbow bends (or opens)
    # so upper arm and forearm reach it. Only when the wrist is out of reach is the arm stretched or shrunk a
    # little about the shoulder, and whatever is still left over stays as a gap at the wrist.
    wrist_shift = wrist_shift or Similarity.identity()
    meet = hand.apply(wrist_shift.apply(wrist[None])[0])
    upper_len = placed["upperarm"].scale * float(np.linalg.norm(elbow - shoulder))
    fore_len = fore.scale * float(np.linalg.norm(wrist - elbow))
    span_now = float(np.linalg.norm(meet - shoulder_f))
    k = float(np.clip(span_now / (upper_len + fore_len), 1.0, ARM_GROW)) if span_now > upper_len + fore_len \
        else float(np.clip(span_now / (upper_len + fore_len) / ARM_BENT, ARM_SHRINK, 1.0))
    resize = Similarity(k, np.eye(3), (1 - k) * shoulder_f)
    upper, fore = resize.compose(placed["upperarm"]), resize.compose(fore)
    elbow_now = upper.apply(elbow)
    joint = _two_link(shoulder_f, k * upper_len, k * fore_len, meet, elbow_now)
    bend = about(shoulder_f, rotation_between(elbow_now - shoulder_f, joint - shoulder_f))
    upper = bend.compose(upper)
    upper, fore, radius = _meet_wrist(get(f"HUMERUS_{s}"), get(f"RADIUS_{s}"), get(f"ULNA_{s}"), upper, hand,
                                      shoulder, elbow, wrist, skin, wrist_shift)
    out: dict = {"upperarm": upper, "forearm": fore, "radius": radius, "hand": hand}
    for n, (phalanges, metacarpal) in names.items():
        length = hand.scale * reach[n]
        if n == 1:
            # The thumb ends at the skin thumb's tip and turns at its base. The skin's thumb sits nearer the
            # wrist than the bones are long, so metacarpal and phalanges shrink a little together and the rest
            # is taken up by bending at the joint between them, towards the skin thumb's own line.
            pivot = hand.apply(_end_near(get(metacarpal), get(f"TRAPEZIUM_{s}").mean(axis=0), 0.008))
            head = hand.apply(heads[1])
            first, second = float(np.linalg.norm(head - pivot)), hand.scale * span[1]
            fit = float(np.clip(np.linalg.norm(target[1] - pivot) / (first + second), THUMB_SHRINK, 1.0))
            joint = _two_link(pivot, fit * first, fit * second, target[1], target[1] - fit * second * axis[1])
            out["digit1-base"] = Similarity(fit, np.eye(3), (1 - fit) * pivot) \
                .compose(about(pivot, rotation_between(head - pivot, joint - pivot))).compose(hand)
            along = (target[1] - joint) / np.linalg.norm(target[1] - joint)
            base = joint + fit * (second - length) * along
            after = Similarity(fit, np.eye(3), base - fit * hand.apply(lines[n][0])).compose(hand)
        else:
            # A finger starts at its knuckle and ends at the skin's fingertip; the skin's fingers are not all as
            # long as the bones', so it may stretch or shrink a little as a whole.
            base = hand.apply(lines[n][0])
            fit = float(np.clip(np.linalg.norm(target[n] - base) / length, *DIGIT_SCALE))
            after = Similarity(fit, np.eye(3), (1 - fit) * base).compose(hand)
        turn = about(base, rotation_between(after.rotation @ StraightDigit(lines[n], after).direction,
                                            target[n] - base))
        sample = _sample(get(phalanges), 1500, seed=30 + n)
        for thin in THIN_STEPS:
            digit = StraightDigit(lines[n], turn.compose(after), thin)
            if np.mean(skin.signed(digit.apply(sample)) > THIN_MARGIN) <= 0.03:
                break
        out[f"digit{n}"] = digit
    return out


def _meet_wrist(humerus: np.ndarray, radius: np.ndarray, ulna: np.ndarray, upper: Similarity, hand: Similarity,
                shoulder: np.ndarray, elbow: np.ndarray, wrist: np.ndarray, skin: SkinField,
                wrist_shift: Similarity | None = None
                ) -> tuple[Similarity, Similarity, Similarity]:
    """Bring the forearm to the hand the way an arm moves: the humerus turns in the shoulder (including about its
    own length), the ulna follows it through the elbow hinge, and the radius turns about the ulna (pronation),
    carrying the end that meets the hand. The CT elbow and radio-ulnar joints are kept as they are; what the
    three angles cannot reach is left as a gap at the wrist.

    Turning the whole forearm about its length instead (as an earlier version did, to face the palm and keep it
    inside the skin) tears the elbow apart: the radius head ends up centimetres from the humerus.

    Returns the placements of the humerus, the ulna and the radius."""
    shaft = (shoulder - elbow) / np.linalg.norm(shoulder - elbow)
    near_elbow = humerus[np.linalg.norm(humerus - elbow, axis=1) < ELBOW_HINGE_RADIUS_M]
    flat = (near_elbow - near_elbow.mean(axis=0)) - np.outer((near_elbow - near_elbow.mean(axis=0)) @ shaft, shaft)
    hinge = np.linalg.svd(flat, full_matrices=False)[2][0]  # the condyles lie across the hinge
    hinge, elbow = _hinge_line(humerus, ulna, elbow, hinge)
    # An axis from an SVD has either sign, and the bounds below let the elbow bend one way only. The top of the
    # ulna (the end of the olecranon in the CT's arms) sits off the humerus shaft on the side the forearm swings
    # towards when the elbow bends, so turn the axis until a positive angle swings it that way.
    top = ulna[(ulna - elbow) @ shaft >= ((ulna - elbow) @ shaft).max() - 0.005].mean(axis=0)
    side = (top - elbow) - ((top - elbow) @ shaft) * shaft  # only its offset from the shaft
    if np.cross(hinge, wrist - elbow) @ side < 0:
        hinge = -hinge
    radial_head = _end_near(radius, elbow, 0.010)
    ulnar_head = _end_far(ulna, elbow, 0.010)
    pronation = (ulnar_head - radial_head) / np.linalg.norm(ulnar_head - radial_head)
    at_wrist = _sample(radius[np.linalg.norm(radius - wrist, axis=1) < WRIST_MATCH_RADIUS_M], 200, seed=24)
    # Where the hand, in the CT relation, wants the end of the radius. `wrist_shift` carries a radius placed for
    # its elbow to where it sat against this hand in the CT (a mirrored replacement, see _elbow_from_mirror).
    shift = wrist_shift or Similarity.identity()
    wanted = hand.apply(shift.apply(at_wrist))
    wanted_end = hand.apply(shift.apply(wrist[None]))[0]
    humerus_points, ulna_points = _sample(humerus, 300, seed=25), _sample(ulna, 200, seed=27)
    radius_points = _sample(radius, 200, seed=26)
    shoulder_f = upper.apply(shoulder)
    # Bend is counted from the CT's own elbow, which is already a little bent; the arm may also grow a little
    # about the shoulder (up to ARM_GROW) when the hand is just out of reach of the straight arm.
    bounds = [(-1.2, 1.2)] * 3 + [(np.radians(-45), np.radians(150)), (np.radians(-160), np.radians(160)),
                                  (1.0, ARM_GROW)]

    def place(x: np.ndarray) -> tuple[Similarity, Similarity, Similarity]:
        grow = Similarity(float(x[5]), np.eye(3), (1 - float(x[5])) * shoulder_f)
        u = grow.compose(about(shoulder_f, Rotation.from_rotvec(x[:3]).as_matrix())).compose(upper)
        f = u.compose(about(elbow, Rotation.from_rotvec(hinge * x[3]).as_matrix()))
        r = f.compose(about(radial_head, Rotation.from_rotvec(pronation * x[4]).as_matrix()))
        return u, f, r

    def reach(x: np.ndarray) -> float:
        # The end of the radius has to meet the hand; its angle against the hand only should, since the wrist
        # itself bends and tilts.
        r = place(x)[2]
        return (float(np.sum((r.apply(wrist[None])[0] - wanted_end) ** 2))
                + WRIST_ANGLE_WEIGHT * float(np.mean(np.sum((r.apply(at_wrist) - wanted) ** 2, axis=1)))
                + ARM_TURN_WEIGHT * float(x[:3] @ x[:3]) + ARM_GROW_WEIGHT * float(x[5] - 1.0) ** 2)

    def cost(x: np.ndarray) -> float:
        u, f, r = place(x)
        outside = _outside_cost(np.vstack([u.apply(humerus_points), f.apply(ulna_points), r.apply(radius_points)]),
                                skin, MARGINS["forearm"])
        return reach(x) + ARM_SKIN_WEIGHT * outside

    # First reach the hand from several starts (cheap), then let the skin have its say from the best two.
    starts = []
    for flex in np.radians(np.arange(0, 91, 30)):
        for turn in np.radians(np.arange(-90, 91, 45)):
            found = minimize(reach, np.array([0.0, 0.0, 0.0, flex, turn, 1.0]), method="Powell", bounds=bounds,
                             options={"maxiter": 3000, "xtol": 1e-4, "ftol": 1e-12})
            starts.append(found)
    starts.sort(key=lambda found: found.fun)
    best = min((minimize(cost, found.x, method="Powell", bounds=bounds,
                         options={"maxiter": 600, "xtol": 1e-3, "ftol": 1e-10}) for found in starts[:2]),
               key=lambda found: found.fun)
    return place(best.x)


def _hinge_line(humerus: np.ndarray, ulna: np.ndarray, elbow: np.ndarray, guess: np.ndarray
                ) -> tuple[np.ndarray, np.ndarray]:
    """The elbow's hinge: the line about which the ulna turns while its trochlear notch keeps sliding on the
    humerus. Among axes tilted a little from `guess` and through points near `elbow` (across the axis), the one
    that best keeps each point of the upper ulna as far from the humerus as it was, when the ulna is turned
    HINGE_TEST_DEGREES either way. Returns the axis and a point on it."""
    tree = cKDTree(humerus[np.linalg.norm(humerus - elbow, axis=1) < 0.05])
    notch = _sample(ulna[np.linalg.norm(ulna - elbow, axis=1) < 0.03], 300, seed=31)
    before = tree.query(notch)[0]
    a = np.cross(guess, [1.0, 0.0, 0.0])
    a = a / np.linalg.norm(a) if np.linalg.norm(a) > 1e-6 else np.cross(guess, [0.0, 1.0, 0.0])
    b = np.cross(guess, a)
    best = (np.inf, guess, elbow)
    for ta in np.radians(np.arange(-12, 13, 4)):
        for tb in np.radians(np.arange(-12, 13, 4)):
            axis = guess + np.tan(ta) * a + np.tan(tb) * b
            axis /= np.linalg.norm(axis)
            u = np.cross(axis, a)
            u /= np.linalg.norm(u)
            v = np.cross(axis, u)
            turns = [Rotation.from_rotvec(axis * np.radians(d)).as_matrix() for d in (-HINGE_TEST_DEGREES, HINGE_TEST_DEGREES)]
            for du in np.arange(-0.015, 0.0151, 0.003):
                for dv in np.arange(-0.015, 0.0151, 0.003):
                    centre = elbow + du * u + dv * v
                    change = sum(np.abs(tree.query((notch - centre) @ m.T + centre)[0] - before).mean() for m in turns)
                    if change < best[0]:
                        best = (change, axis, centre)
    return best[1], best[2]


def _two_link(pivot: np.ndarray, first: float, second: float, target: np.ndarray, toward: np.ndarray) -> np.ndarray:
    """Where the joint between two links (lengths `first` from `pivot`, then `second`) goes so the chain ends at
    `target`: on the circle of possible places, the one nearest `toward`. Straight at the target when the chain
    cannot bend to reach it."""
    line = target - pivot
    reach = np.linalg.norm(line)
    line = line / reach
    if reach >= first + second or reach <= abs(first - second):
        return pivot + first * line
    along = (first ** 2 - second ** 2 + reach ** 2) / (2 * reach)
    centre = pivot + along * line
    side = (toward - centre) - ((toward - centre) @ line) * line
    norm = np.linalg.norm(side)
    return centre if norm < 1e-9 else centre + np.sqrt(max(first ** 2 - along ** 2, 0.0)) * side / norm


def _weighted_rigid(source: np.ndarray, target: np.ndarray, weight: np.ndarray) -> Similarity:
    """Rotation and shift that best carry `source` onto `target`, each pair counted by its weight."""
    weight = weight / weight.sum()
    a, b = weight @ source, weight @ target
    u, _, vt = np.linalg.svd((target - b).T @ ((source - a) * weight[:, None]))
    rotation = u @ np.diag([1.0, 1.0, np.sign(np.linalg.det(u @ vt))]) @ vt
    return Similarity(1.0, rotation, b - rotation @ a)


def _far_tip(points: np.ndarray, reference: np.ndarray, length: float = 0.01) -> np.ndarray:
    """Centroid of the points within `length` of the farthest point from `reference`."""
    distance = np.linalg.norm(points - reference, axis=1)
    return points[distance >= distance.max() - length].mean(axis=0)


def repose_foot(bones: dict[str, np.ndarray], parent: Similarity, skin: SkinField, side: str) -> Similarity:
    s = side.upper()
    stems = [k for k in bones if k.endswith(f"_{s}") and bone_segment(k) == "foot"]
    foot_ct = np.concatenate([np.asarray(bones[k], float) for k in stems])
    ankle = parent.apply(np.asarray(bones[f"TALUS_{s}"], float).mean(axis=0))
    calcaneus = parent.apply(np.asarray(bones[f"CALCANEUS_{s}"], float))
    heel_ct = calcaneus[calcaneus[:, 2] < calcaneus[:, 2].min() + 0.01].mean(axis=0)
    toe_ct = _far_tip(parent.apply(np.asarray(bones[f"METATARSAL_2_{s}"], float)), ankle)

    points = skin.points
    foot_skin = points[(points[:, 1] < ankle[1] - 0.03) & (np.abs(points[:, 0] - ankle[0]) < 0.08)]
    z = foot_skin[:, 2]
    heel = foot_skin[z < z.min() + 0.01].mean(axis=0)
    toe = foot_skin[z > z.max() - 0.01].mean(axis=0)
    wanted = toe - heel
    turn = rotation_between(toe_ct - heel_ct, wanted)
    foot = about(ankle, turn).compose(parent)

    # Roll about the foot axis so the sole faces down: "up" is perpendicular to the foot axis and to the line
    # across the heads of the first and fifth metatarsals.
    if f"METATARSAL_1_{s}" in bones and f"METATARSAL_5_{s}" in bones:
        axis = wanted / np.linalg.norm(wanted)
        first = foot.apply(_far_tip(np.asarray(bones[f"METATARSAL_1_{s}"], float), parent.inverse().apply(ankle)))
        fifth = foot.apply(_far_tip(np.asarray(bones[f"METATARSAL_5_{s}"], float), parent.inverse().apply(ankle)))
        up = np.cross(axis, fifth - first)
        if up[1] < 0:
            up = -up
        flat_up = up - (up @ axis) * axis
        target = np.array([0.0, 1.0, 0.0]) - axis[1] * axis
        if np.linalg.norm(flat_up) > 1e-6 and np.linalg.norm(target) > 1e-6:
            angle = np.arctan2(np.cross(flat_up, target) @ axis, flat_up @ target)
            foot = about(ankle, Rotation.from_rotvec(axis * angle).as_matrix()).compose(foot)

    # The foot keeps to the skin mostly by turning at the ankle. Every millimetre it shifts runs the talus that
    # far into the tibia (in the CT the two sit together), while the CT heel sits lower than the standing skin's
    # heel: FOOT_SHIFT_M is the compromise that keeps the foot inside the skin.
    points_f = foot.apply(_sample(foot_ct, 1500, seed=12))
    return _refine(points_f, ankle, skin, MARGINS["foot"], FOOT_TURN_DEGREES, FOOT_SHIFT_M).compose(foot)


# --- whole skeleton -------------------------------------------------------------------------------------------

def penetration(points: np.ndarray, mesh: trimesh.Trimesh, near: float = 0.015) -> float:
    """How deep (m) the points reach into a closed mesh. Exact signed distance: bones from CT are thin shells in
    places (the skull, the ends of long bones), where the nearest surface normal says nothing about inside or
    outside. Points farther than `near` from the mesh's vertices are not counted."""
    distance, _ = cKDTree(mesh.vertices).query(points)
    close = points[distance < near]
    if not len(close):
        return 0.0
    signed = signed_surface_distance(close, np.asarray(mesh.vertices), np.asarray(mesh.faces))
    return float(max(-signed.min(), 0.0))


def _outside_fraction(points: np.ndarray, skin: SkinField) -> float:
    return float(np.mean(skin.signed(_sample(points, 3000, seed=13)) > OUTSIDE_MM / 1000))


def _length(points: np.ndarray) -> float:
    return float(np.ptp(_ends(points)[0]))


def complete_from_mirror(bones: dict[str, trimesh.Trimesh], trunk: Similarity, wrist_shift: dict | None = None,
                         stems: Sequence[str] = MIRROR_STEMS, short: float = MIRROR_SHORT) -> set[str]:
    """Replace, in place, a long bone that the CT cut short by its partner from the other side, mirrored across
    the body's midline and fitted onto what is left of it. A bone counts as cut short when it is less than
    `short` of its partner's length. Returns the replaced stems."""
    def mirror(points: np.ndarray) -> np.ndarray:
        atlas = trunk.apply(points)
        atlas[:, 0] *= -1
        return trunk.inverse().apply(atlas)

    replaced = set()
    for stem in stems:
        left, right = f"{stem}_LEFT", f"{stem}_RIGHT"
        anchor = MIRROR_ANCHOR[stem]
        if any(k not in bones for k in (left, right, f"{anchor}_LEFT", f"{anchor}_RIGHT")):
            continue
        lengths = {left: _length(np.asarray(bones[left].vertices)), right: _length(np.asarray(bones[right].vertices))}
        cut, whole = sorted(lengths, key=lengths.get)
        if lengths[cut] >= short * lengths[whole]:
            continue
        mesh = trimesh.Trimesh(mirror(np.asarray(bones[whole].vertices)), np.asarray(bones[whole].faces)[:, ::-1],
                               process=False)
        kept = np.asarray(bones[cut].vertices)
        # Start from the two bones lined up end to end, the end the CT kept (the one next to the intact neighbour
        # bone) on the same end of the mirrored bone, then let ICP fit the remaining piece onto it.
        near_cut = np.asarray(bones[f"{anchor}_{cut.rsplit('_', 1)[1]}"].vertices).mean(axis=0)
        near_whole = mirror(np.asarray(bones[f"{anchor}_{whole.rsplit('_', 1)[1]}"].vertices).mean(axis=0)[None])[0]
        _, lo, hi = _ends(kept)
        a = (lo, hi) if np.linalg.norm(lo - near_cut) < np.linalg.norm(hi - near_cut) else (hi, lo)
        _, lo, hi = _ends(np.asarray(mesh.vertices))
        b = (lo, hi) if np.linalg.norm(lo - near_whole) < np.linalg.norm(hi - near_whole) else (hi, lo)
        start = about(np.zeros(3), rotation_between(a[1] - a[0], b[1] - b[0]))
        start = Similarity(1.0, np.eye(3), b[0] - start.apply(a[0][None])[0]).compose(start)
        matrix = np.eye(4)
        matrix[:3, :3], matrix[:3, 3] = start.rotation, start.translation
        surface, _ = trimesh.sample.sample_surface(mesh, 40000, seed=20)  # points: no triangle tree needed
        found, _, _ = trimesh.registration.icp(_sample(kept, 3000, seed=19), np.asarray(surface), initial=matrix,
                                               max_iterations=80, reflection=False, scale=False)
        inverse = np.linalg.inv(found)
        bones[cut] = trimesh.Trimesh(mesh.vertices @ inverse[:3, :3].T + inverse[:3, 3], mesh.faces, process=False)
        replaced.add(cut)
    _elbow_from_mirror(bones, mirror, replaced, wrist_shift)
    return replaced


def _elbow_from_mirror(bones: dict[str, trimesh.Trimesh], mirror, replaced: set[str],
                       wrist_shift: dict | None = None) -> None:
    """A forearm bone replaced by its mirrored partner was fitted onto what the CT kept of it, which keeps its
    place at the wrist but not at the elbow. Replace that side's humerus by the mirrored other humerus too, fitted
    onto this one, and carry the mirrored forearm with it: this elbow is then the mirror of the intact one.

    A humerus is nearly a cylinder, so the fit is started from four turns about its length and the closest one
    wins; started from one, it can settle half a turn off and take the forearm round with it."""
    for side, other in (("LEFT", "RIGHT"), ("RIGHT", "LEFT")):
        if not any(f"{stem}_{side}" in replaced for stem in ("RADIUS", "ULNA")) or f"HUMERUS_{side}" in replaced:
            continue
        if any(f"{stem}_{n}" not in bones for stem in ("HUMERUS", "RADIUS", "ULNA") for n in (side, other)):
            continue
        source = mirror(np.asarray(bones[f"HUMERUS_{other}"].vertices))
        target = np.asarray(bones[f"HUMERUS_{side}"].vertices)
        surface, points = _sample(target, 40000, seed=28), _sample(source, 3000, seed=29)
        axis, centre = _main_axis(source), source.mean(axis=0)
        best = None
        for degrees in (0, 90, 180, 270):
            spin = about(centre, Rotation.from_rotvec(axis * np.radians(degrees)).as_matrix())
            matrix = np.eye(4)
            matrix[:3, :3] = spin.rotation
            matrix[:3, 3] = spin.translation + target.mean(axis=0) - centre
            found, _, cost = trimesh.registration.icp(points, surface, initial=matrix, max_iterations=80,
                                                      reflection=False, scale=False)
            if best is None or cost < best[1]:
                best = (found, cost)
        found = best[0]
        # A radius already replaced was fitted onto what the CT kept at the wrist: remember where it sat there.
        at_hand = np.asarray(bones[f"RADIUS_{side}"].vertices) if f"RADIUS_{side}" in replaced else None
        for stem in ("HUMERUS", "RADIUS", "ULNA"):
            mesh = bones[f"{stem}_{other}"]
            moved = mirror(np.asarray(mesh.vertices)) @ found[:3, :3].T + found[:3, 3]
            bones[f"{stem}_{side}"] = trimesh.Trimesh(moved, np.asarray(mesh.faces)[:, ::-1], process=False)
            replaced.add(f"{stem}_{side}")
        moved = np.asarray(bones[f"RADIUS_{side}"].vertices)
        if wrist_shift is not None and at_hand is not None and len(at_hand) == len(moved):
            # The same mirrored mesh in both places: how to carry the one at the elbow to the one at the wrist.
            wrist_shift[side] = umeyama(moved, at_hand, with_scale=False)


def close_jaw(mandible_ct: np.ndarray, skull: trimesh.Trimesh, trunk: Similarity, skin: SkinField,
              tolerance: float = JOINT_OVERLAP_M, limit_degrees: float = 30.0) -> tuple[Similarity, float]:
    """The CT was taken with the mouth open, the skin's face has it closed. Turn the mandible about the line
    through its two condyles (the jaw joints), chin upward, until the chin lies CHIN_SOFT_TISSUE_M under the
    skin of the chin, or it would run into the skull by more than `tolerance`. The teeth are not in the CT
    segmentation, so they cannot tell when the mouth is shut."""
    placed = trunk.apply(mandible_ct)
    top = placed[placed[:, 1] > np.percentile(placed[:, 1], 92)]
    left, right = top[top[:, 0] > placed[:, 0].mean()], top[top[:, 0] <= placed[:, 0].mean()]
    if len(left) < 10 or len(right) < 10:
        return trunk, 0.0
    a, b = left.mean(axis=0), right.mean(axis=0)
    axis = (a - b) / np.linalg.norm(a - b)
    pivot = (a + b) / 2
    chin = placed[placed[:, 1] < np.percentile(placed[:, 1], 3)].mean(axis=0)
    # The condyles sit in their sockets in the skull; only the rest of the mandible (the teeth) may not run in.
    sample = _sample(placed[np.linalg.norm(placed - pivot, axis=1) > 0.03], 3000, seed=23)
    # The chin: the front of the mandible (the atlas faces +z).
    front = placed[placed[:, 2] > np.percentile(placed[:, 2], 92)]
    up = about(pivot, Rotation.from_rotvec(axis * np.radians(1.0)).as_matrix()).apply(chin[None])[0]
    sign = 1.0 if up[1] > chin[1] else -1.0

    def turn(deg: float) -> Similarity:
        return about(pivot, Rotation.from_rotvec(sign * axis * np.radians(deg)).as_matrix())

    # Step towards closed rather than halving the range: a tooth can pass right through a thin wall of bone
    # between two tries, after which the test reads outside again.
    reached = 0.0
    for deg in np.arange(JAW_STEP_DEGREES, limit_degrees + 1e-9, JAW_STEP_DEGREES):
        moved = turn(float(deg)).apply(sample)
        if skin.signed(turn(float(deg)).apply(front)).max() > -CHIN_SOFT_TISSUE_M or penetration(moved, skull) > tolerance:
            break
        reached = float(deg)
    return turn(reached).compose(trunk), reached


def fit_skeleton(bones: dict[str, trimesh.Trimesh], hra: dict[str, HraMesh], skin: SkinField) -> SkeletonFit:
    def targets_for(pairs: dict[str, tuple[str, ...]]) -> dict[str, np.ndarray]:
        return {stem: np.concatenate([hra[n].vertices for n in nodes]) for stem, nodes in pairs.items()
                if stem in bones and all(n in hra for n in nodes)}

    report: dict = {"bones": {}, "segments": {}}
    trunk_targets = targets_for(TRUNK_PAIRS)
    stems = sorted(trunk_targets)
    init = umeyama(np.array([bones[s].vertices.mean(axis=0) for s in stems]),
                   np.array([trunk_targets[s].mean(axis=0) for s in stems]))
    trunk = fit_pairs(bones, trunk_targets, stems, init, with_scale=True, recenter=False)
    placement: dict[str, Similarity] = {}
    segment_of: dict[str, str] = {}
    for stem in bones:
        if bone_segment(stem) == "trunk":
            placement[stem], segment_of[stem] = trunk, "trunk"
    for stem in stems:
        report["bones"][stem] = dict(zip(("meanMm", "p95Mm"), mean_distance_mm(bones[stem].vertices,
                                                                              trunk_targets[stem], trunk)))
    report["trunk"] = {"scale": trunk.scale}
    wrist_shift: dict[str, Similarity] = {}
    mirrored = complete_from_mirror(bones, trunk, wrist_shift)
    if "SKULL_MANDIBLE" in bones and "SKULL_CRANIAL_MAXILLA" in bones:
        jaw, degrees = close_jaw(np.asarray(bones["SKULL_MANDIBLE"].vertices),
                                 trimesh.Trimesh(trunk.apply(bones["SKULL_CRANIAL_MAXILLA"].vertices),
                                                 bones["SKULL_CRANIAL_MAXILLA"].faces, process=False), trunk, skin)
        placement["SKULL_MANDIBLE"], segment_of["SKULL_MANDIBLE"] = jaw, "jaw"
        report["jawClosedDegrees"] = round(degrees, 1)
    report["mirrored"] = sorted(mirrored)

    mirrored_arm: dict[str, np.ndarray] | None = None
    for side in ("left", "right"):
        s = side.upper()
        shank = trunk
        for segment, pairs in LEG_PAIRS.items():
            side_pairs = {k: v for k, v in pairs.items() if k.endswith(f"_{s}")}
            targets = targets_for(side_pairs)
            if not targets:
                continue
            found = fit_pairs(bones, targets, sorted(targets), trunk, with_scale=False)
            for stem in targets:
                placement[stem], segment_of[stem] = found, f"{segment}-{side}"
                report["bones"][stem] = dict(zip(("meanMm", "p95Mm"), mean_distance_mm(bones[stem].vertices,
                                                                                      targets[stem], found)))
            if segment == "shank":
                shank = found

        verts = {k: bones[k].vertices for k in bones if k.endswith(f"_{s}")}
        if all(f"{n}_{s}" in bones for n in ("CLAVICLE", "SCAPULA", "HUMERUS", "RADIUS", "ULNA")):
            shoulder_y = trunk.apply(bones[f"HUMERUS_{s}"].vertices)[:, 1].max()
            line = limb_centerline(skin, side, below_y=shoulder_y)
            report["segments"][f"centerline-{side}"] = len(line)
            arm = repose_arm(verts, trunk, line, skin, side,
                             {k: np.asarray(bones[k].faces) for k in verts if k.startswith("PHALANGE_HAND_")},
                             mirrored_arm, wrist_shift.get(s))
            if side == "left" and MIRROR_SHOULDERS:
                midline = float(np.median(skin.points[:, 0]))

                def flip(points: np.ndarray) -> np.ndarray:
                    return points * np.array([-1.0, 1.0, 1.0]) + np.array([2 * midline, 0.0, 0.0])

                mirrored_arm = {
                    "girdle": flip(np.concatenate([arm["girdle"].apply(np.asarray(bones[f"{n}_{s}"].vertices))
                                                   for n in ("CLAVICLE", "SCAPULA")])),
                    "upperarm": flip(arm["upperarm"].apply(np.asarray(bones[f"HUMERUS_{s}"].vertices)))}
            for stem in verts:
                segment = bone_segment(stem)
                if segment in arm:
                    placement[stem], segment_of[stem] = arm[segment], f"{segment}-{side}"
                if stem.startswith("RADIUS_") and "radius" in arm:  # the radius turns about the ulna
                    placement[stem] = arm["radius"]
                # Each finger's phalanges (and the thumb's metacarpal) follow their own knuckle turn.
                digit = re.match(r"(?:PHALANGE_HAND|METACARPAL)_(\d)_", stem)
                own_turn = digit is not None and (stem.startswith("PHALANGE") or digit.group(1) == "1")
                if segment == "hand" and own_turn and f"digit{digit.group(1)}" in arm:
                    key = f"digit{digit.group(1)}"
                    placement[stem] = arm[key] if stem.startswith("PHALANGE") else arm.get(f"{key}-base", arm[key])
        if f"TALUS_{s}" in bones and f"CALCANEUS_{s}" in bones and f"METATARSAL_2_{s}" in bones:
            foot = repose_foot(verts, shank, skin, side)
            if f"TIBIA_{s}" in bones:
                talus = foot.apply(_sample(np.asarray(bones[f"TALUS_{s}"].vertices), 3000, seed=17))
                tibia = trimesh.Trimesh(shank.apply(bones[f"TIBIA_{s}"].vertices), bones[f"TIBIA_{s}"].faces,
                                        process=False)
                report["segments"][f"ankle-{side}"] = {"overlapMm": round(penetration(talus, tibia) * 1000, 1)}
            for stem in verts:
                if bone_segment(stem) == "foot":
                    placement[stem], segment_of[stem] = foot, f"foot-{side}"

    for segment in sorted(set(segment_of.values())):
        members = [k for k, v in segment_of.items() if v == segment]
        points = np.concatenate([placement[k].apply(bones[k].vertices) for k in members])
        fraction = _outside_fraction(points, skin)
        status = "lulus" if fraction <= 0.02 else ("dipakai" if fraction <= 0.10 else "gagal")
        report["segments"][segment] = {"outsideFraction": fraction, "status": status, "bones": len(members)}
    fallback = frozenset(s for s in SEGMENT_FALLBACKS if s in bones)
    return SkeletonFit(trunk, placement, segment_of, report, fallback, frozenset(mirrored))


def bones_to_parts(bones: dict[str, trimesh.Trimesh], fit: SkeletonFit, fma_by_stem: dict[str, str]) -> list[Part]:
    parts = []
    for stem in sorted(bones):
        if stem in fit.fallback or stem not in fit.placement:
            continue
        notes: list[str] = []
        if fit.segment_of[stem] != "trunk":
            notes.append("pose-disesuaikan")
        if stem in fit.mirrored:
            notes.append("dicerminkan")
        if isinstance(fit.placement[stem], StraightDigit):
            notes.append("bentuk-disesuaikan")
        parts.append(Part(f"BH:{stem}", "skeletal", bone_side(stem), "perempuan-asli", "bonehub", stem,
                          {"en": bone_name_en(stem)}, fit.placement[stem].apply(bones[stem].vertices),
                          np.asarray(bones[stem].faces), fma=fma_by_stem.get(stem), notes=tuple(notes)))
    return parts
