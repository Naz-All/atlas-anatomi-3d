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

from .bp3d_tables import ElementConcepts
from .crosswalk import FIT_ONLY_BONES, andreassen_key_for, bonehub_stem_for, is_tooth
from .parts import Part
from .registration import Similarity, icp, umeyama
from .skeleton_fit import SEGMENT_FALLBACKS
from .skin_field import SkinField
from .warp import ThinPlateWarp, sample_control_points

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
    stems = sorted(male)
    src = np.array([male[s][0].mean(axis=0) for s in stems])
    dst = np.array([np.asarray(female_bones[s], float).mean(axis=0) for s in stems])
    if len(stems) >= 3:
        return umeyama(src, dst, with_scale=True)
    return Similarity(1.0, np.eye(3), (dst - src).mean(axis=0))


def _skin_pairs(bp3d_skin: Part, warp1: ThinPlateWarp, skin: SkinField) -> tuple[np.ndarray, np.ndarray]:
    mesh = trimesh.Trimesh(bp3d_skin.vertices, bp3d_skin.faces, process=False)
    points, face_index = trimesh.sample.sample_surface_even(mesh, SKIN_SAMPLES, seed=33)
    moved = warp1(np.asarray(points, dtype=np.float64))
    normals = np.asarray(mesh.face_normals[face_index], dtype=np.float64)
    distance, index = cKDTree(skin.points).query(moved)
    keep = (distance < SKIN_PAIR_MAX_M) & (np.einsum("ij,ij->i", normals, skin.normals[index]) > 0.5)
    return moved[keep], skin.points[index[keep]]


def fit_bp3d(selected: list[Part], bp3d_bones: list[Part], bp3d_skin: Part | None,
             female_bones: dict[str, np.ndarray], skin: SkinField) -> list[Part]:
    male = _bones_by_stem(bp3d_bones, female_bones)
    if not male:
        raise ValueError("tidak ada tulang BodyParts3D yang berpadanan dengan tulang perempuan")
    start = _global_start(male, female_bones)
    sources, targets = [], []
    for stem, (vertices, faces) in male.items():
        found = icp(vertices, np.asarray(female_bones[stem], float), start, with_scale=True)
        controls = sample_control_points(vertices, faces, CONTROLS_PER_BONE, seed=31)
        sources.append(controls)
        targets.append(found.apply(controls))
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
        fitted.append(replace(part, origin="dipasang-dari-laki-laki", source="bodyparts3d",
                              vertices=skin.clamp_inside(vertices, margin=0.001)))
    return fitted
