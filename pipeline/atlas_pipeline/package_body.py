"""Turn BodyParts3D OBJ elements into one raw GLB per display system plus a draft manifest."""
from __future__ import annotations

import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import numpy as np

from .bp3d_tables import ElementConcepts, load_element_concepts
from .checks import signed_surface_distance
from .crosswalk import bonehub_stem_for
from .mesh_refine import refine_muscle, weld
from .parts import Part, write_body
from .obj_mesh import parse_obj, side_from_name, to_atlas_space
from .skin_field import ShellBody, SkinField, tuck_into_skin
from .systems import classify

ZIP_NAME = "isa_BP3D_4.0_obj_99.zip"
_NO_CONCEPTS = ElementConcepts(frozenset(), frozenset())


@dataclass
class _Element:
    file_id: str
    concept_id: str
    name_en: str
    positions: np.ndarray
    faces: np.ndarray


def _obj_texts(raw_dir: Path) -> Iterator[str]:
    folder = raw_dir / "objs"
    if folder.is_dir():
        for path in sorted(folder.glob("*.obj")):
            yield path.read_text(encoding="utf-8", errors="replace")
        return
    with zipfile.ZipFile(raw_dir / ZIP_NAME) as archive:
        for name in sorted(n for n in archive.namelist() if n.lower().endswith(".obj")):
            yield archive.read(name).decode("utf-8", errors="replace")


def _read_elements(raw_dir: Path) -> list[_Element]:
    elements = []
    for text in _obj_texts(raw_dir):
        mesh = parse_obj(text)
        if len(mesh.faces) == 0:
            raise ValueError(f"{mesh.file_id}: no triangles")
        elements.append(_Element(mesh.file_id, mesh.concept_id, mesh.name_en,
                                 to_atlas_space(mesh.positions_mm), mesh.faces))
    return sorted(elements, key=lambda e: e.file_id)


def _capitalize(name: str) -> str:
    return name[:1].upper() + name[1:]


# BodyParts3D parts whose side label contradicts where they sit (stage 1 review, minor 4).
SIDE_CORRECTIONS: dict[str, str] = {"FJ1469": "right", "FJ1469M": "left", "FJ2190": "left"}
_SWAP = {"Left": "Right", "Right": "Left", "left": "right", "right": "left"}


def _swap_side_words(name: str) -> str:
    return re.sub(r"\b(Left|Right|left|right)\b", lambda m: _SWAP[m.group(1)], name)


def read_bp3d_parts(raw_dir: Path, labels: dict[str, dict[str, str]]
                    ) -> tuple[list[Part], dict[str, str], dict[str, ElementConcepts]]:
    """BodyParts3D parts in atlas space (not yet on the floor), with the classification rule and concepts per part id."""
    elements = _read_elements(raw_dir)
    concepts = load_element_concepts(raw_dir)
    parts: list[Part] = []
    rules: dict[str, str] = {}
    concepts_by_id: dict[str, ElementConcepts] = {}
    for element in elements:
        element_concepts = concepts.get(element.file_id, _NO_CONCEPTS)
        system, rule = classify(element_concepts, element.name_en)
        part_id = f"BP3D:{element.file_id}"
        name_en = _capitalize(element.name_en)
        side = side_from_name(element.name_en)
        names = {"en": name_en, **labels.get(element.concept_id, {})}
        if element.file_id in SIDE_CORRECTIONS:
            side = SIDE_CORRECTIONS[element.file_id]
            names = {"en": _swap_side_words(name_en)}
        parts.append(Part(part_id, system, side, "laki-laki-asli", "bodyparts3d", element.file_id, names,
                          element.positions, element.faces, fma=element.concept_id))
        rules[part_id] = rule
        concepts_by_id[part_id] = element_concepts
    return parts, rules, concepts_by_id


# Male parts that sit at or on the skin by nature and are left where BodyParts3D has them: the eye (the whole
# sensory system: its front shows between the eyelids, and moving one coat of the eyeball would tear it from the
# others), the external ear, which stands out of a skin that has no ears of its own, the lips, part of the
# face's surface, and hair, nails and the skin itself, which are the surface.
SKIN_EXEMPT = re.compile(r"cornea|anterior chamber|eyeball|\biris\b|\blens\b|sclera|tarsal plate|eyelid"
                         r"|external ear|\blips?\b|hair|eyebrow|eyelash|\bnails?\b", re.IGNORECASE)
MALE_SKIN_MARGIN_M = 0.0005
MALE_TUCK_MAX_M = 0.012
MALE_TUCK_RINGS = 6
SHAPE_NOTE = "bentuk-disesuaikan"
POSE_NOTE = "pose-disesuaikan"
# Bone pairs that BodyParts3D has running into each other; the second is moved off the first, a little at a
# time, until it runs in no more than JOINT_OVERLAP_M.
SEPARATE = (("STERNUM", "CLAVICLE_LEFT"), ("STERNUM", "CLAVICLE_RIGHT"))
JOINT_OVERLAP_M = 0.001
SEPARATE_STEP_M = 0.0005
SEPARATE_MAX_M = 0.006


def tuck_under_skin(parts: list[Part]) -> tuple[list[Part], list[dict]]:
    """Parts that poke out of the skin, brought in under its outer surface (the male skin is a shell, so a field
    on the whole of it reads the body's inside as outside). Returns the parts and what moved."""
    skin = next((p for p in parts if p.names["en"] == "Skin"), None)
    if skin is None:
        return parts, []
    # The outer surface is told apart with small openings sealed; what counts as outside of the body, with wider
    # ones (as the shape audit does), so the folds between scrotum and thighs are not taken for outside.
    field = SkinField(skin.vertices, skin.faces[ShellBody(skin.vertices, skin.faces).outer_faces()])
    body = ShellBody(skin.vertices, skin.faces, seal=6)
    out, report = [], []
    for part in parts:
        if part.system in ("integumentary", "sensory") or SKIN_EXEMPT.search(part.names["en"]):
            out.append(part)
            continue
        # Only what is really outside the body moves: next to narrow gaps (armpit, between the legs, the scrotum,
        # the orbits) the outer surface is hard to tell from the inner one, and a field alone pushed parts well
        # inside the body about.
        outside = body.outside(part.vertices)
        tucked = None if not outside.any() else tuck_into_skin(
            part.vertices, part.faces, field, MALE_SKIN_MARGIN_M, MALE_TUCK_MAX_M, MALE_TUCK_RINGS, only=outside)
        if tucked is None:
            out.append(part)
            continue
        moved = float(np.linalg.norm(tucked - part.vertices, axis=1).max())
        report.append({"id": part.id, "name": part.names["en"], "maxMoveMm": round(moved * 1000, 1)})
        notes = part.notes if SHAPE_NOTE in part.notes else (*part.notes, SHAPE_NOTE)
        out.append(Part(part.id, part.system, part.side, part.origin, part.source, part.source_ref, part.names,
                        tucked, part.faces, fma=part.fma, uberon=part.uberon, notes=notes))
    return out, report


def _depth(points: np.ndarray, vertices: np.ndarray, faces: np.ndarray) -> float:
    """How far the deepest of `points` lies inside the mesh (0 if none); only points in its box count."""
    lo, hi = vertices.min(axis=0) - 0.001, vertices.max(axis=0) + 0.001
    near = points[np.all((points > lo) & (points < hi), axis=1)]
    return 0.0 if not len(near) else max(0.0, -float(signed_surface_distance(near, vertices, faces).min()))


def separate_bones(parts: list[Part]) -> tuple[list[Part], list[dict]]:
    """Move each second bone of SEPARATE straight away from the first (centroid to centroid) until it runs into
    it by no more than JOINT_OVERLAP_M, at most SEPARATE_MAX_M. Bones in several pieces count as one."""
    stem_of = {p.id: bonehub_stem_for(p.names["en"]) for p in parts if p.system == "skeletal"}
    report = []
    for fixed, moving in SEPARATE:
        a = [p for p in parts if stem_of.get(p.id) == fixed]
        b = [i for i, p in enumerate(parts) if stem_of.get(p.id) == moving]
        if not a or not b:
            continue
        av = np.concatenate([p.vertices for p in a])
        af = np.concatenate([p.faces + offset for p, offset in zip(a, np.cumsum([0] + [len(p.vertices) for p in a])[:-1])])
        bv = np.concatenate([parts[i].vertices for i in b])
        direction = bv.mean(axis=0) - av.mean(axis=0)
        direction /= np.linalg.norm(direction)
        before = _depth(bv, av, af) + _depth(av, bv, np.concatenate(
            [parts[i].faces + o for i, o in zip(b, np.cumsum([0] + [len(parts[i].vertices) for i in b])[:-1])]))
        shift = 0.0
        while shift < SEPARATE_MAX_M and _depth(bv + shift * direction, av, af) > JOINT_OVERLAP_M:
            shift += SEPARATE_STEP_M
        if shift == 0.0:
            continue
        for i in b:
            p = parts[i]
            notes = p.notes if POSE_NOTE in p.notes else (*p.notes, POSE_NOTE)
            parts[i] = Part(p.id, p.system, p.side, p.origin, p.source, p.source_ref, p.names,
                            p.vertices + shift * direction, p.faces, fma=p.fma, uberon=p.uberon, notes=notes)
        report.append({"fixed": fixed, "moved": moving, "shiftMm": round(shift * 1000, 1),
                       "overlapBeforeMm": round(before * 1000, 1),
                       "overlapAfterMm": round(_depth(bv + shift * direction, av, af) * 1000, 1)})
    return parts, report


def refined(parts: list[Part]) -> list[Part]:
    """The male body's meshes welded (the OBJ splits vertices along seams, which breaks the shading there), and
    its coarse muscles subdivided once. Only the male output: the female body fits the raw meshes and smooths
    them itself."""
    out = []
    for p in parts:
        vertices, faces = (refine_muscle if p.system == "muscular" else weld)(p.vertices, p.faces)
        out.append(Part(p.id, p.system, p.side, p.origin, p.source, p.source_ref, p.names, vertices, faces,
                        fma=p.fma, uberon=p.uberon, notes=p.notes))
    return out


def build_male(raw_dir: Path, work_dir: Path, labels: dict[str, dict[str, str]]) -> dict:
    parts, rules, _ = read_bp3d_parts(raw_dir, labels)
    parts = refined(parts)
    parts, separated = separate_bones(parts)
    parts, tucked = tuck_under_skin(parts)
    manifest = write_body(parts, work_dir, "male")
    by_rule = Counter(rules.values())
    report = {
        "bySystem": dict(sorted(Counter(p.system for p in parts).items())),
        "byRule": dict(sorted(by_rule.items())),
        "default": [p.names["en"] for p in parts if rules[p.id] == "default"],
        "separatedBones": separated,
        "tuckedUnderSkin": tucked,
    }
    (work_dir / "male" / "classification-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest
