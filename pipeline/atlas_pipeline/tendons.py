"""Tendons for the female lower-limb muscles.

Andreassen et al. segmented only the fleshy bellies of the muscles, so in the female body the long leg muscles
stop short of the bones they pull on: there is nothing between the bellies and the knee, ankle or foot. Their
BodyParts3D counterparts do carry their tendons. Those are fitted from the male body like every other fitted
part; this module keeps only the thin pieces that lie beyond the female belly, and moves the end of each piece
that meets the belly onto it. The end at the bone stays where the fitting put it."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from .crosswalk import andreassen_key_for
from .parts import Part

BEYOND_M = 0.004       # a tendon piece starts this far outside the female belly
MAX_DIAMETER_M = 0.014  # thicker pieces are belly, not tendon
MIN_LENGTH_M = 0.015
MIN_FACES = 40
JOIN_FADE = 0.5         # share of a piece's length over which the joining move fades out


def _components(faces: np.ndarray) -> list[np.ndarray]:
    """Face indices of each connected piece."""
    count = len(faces)
    if not count:
        return []
    edges = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    face_of = np.tile(np.arange(count), 3)
    order = np.lexsort((edges.max(1), edges.min(1)))
    key = edges.min(1)[order] * (edges.max() + 1) + edges.max(1)[order]
    same = np.flatnonzero(key[1:] == key[:-1])
    a, b = face_of[order][same], face_of[order][same + 1]
    graph = coo_matrix((np.ones(len(a)), (a, b)), shape=(count, count))
    n, label = connected_components(graph, directed=False)
    return [np.flatnonzero(label == i) for i in range(n)]


def tendon_pieces(male: Part, belly: Part) -> list[tuple[np.ndarray, np.ndarray]]:
    """(vertices, faces) of the thin pieces of a fitted male muscle that lie outside the female belly, each moved
    so that the end next to the belly touches it."""
    vertices = np.asarray(male.vertices, dtype=np.float64)
    faces = np.asarray(male.faces)
    belly_tree = cKDTree(np.asarray(belly.vertices, dtype=np.float64))
    gap, _ = belly_tree.query(vertices)
    outside = gap > BEYOND_M
    kept = faces[outside[faces].all(axis=1)]
    pieces = []
    for comp in _components(kept):
        if len(comp) < MIN_FACES:
            continue
        sub = kept[comp]
        used, local = np.unique(sub, return_inverse=True)
        v = vertices[used].copy()
        f = local.reshape(-1, 3)
        centred = v - v.mean(axis=0)
        axis = np.linalg.svd(centred, full_matrices=False)[2][0]
        length = float(np.ptp(centred @ axis))
        area = float(trimesh.Trimesh(v, f, process=False).area)
        diameter = area / max(length, 1e-6) / np.pi
        # A tendon runs on away from the belly; a thin rim of the male belly that only sticks out of the female
        # one (a different shape, not a tendon) stays close to it.
        reach = float(gap[used].max())
        if length < MIN_LENGTH_M or diameter > MAX_DIAMETER_M or reach < MIN_LENGTH_M:
            continue
        # The end that meets the belly: the vertices nearest to it. Move them onto the belly and let the move
        # fade out along the piece, so the far end (at the bone) stays put.
        d, nearest = belly_tree.query(v)
        join = d <= np.percentile(d, 10)
        shift = (np.asarray(belly.vertices)[nearest[join]] - v[join]).mean(axis=0)
        start = v[join].mean(axis=0)
        fade = np.clip(1 - np.linalg.norm(v - start, axis=1) / (JOIN_FADE * length), 0.0, 1.0)
        pieces.append((v + fade[:, None] * shift, f))
    return pieces


def leg_tendons(fitted_dups: list[Part], bellies: list[Part]) -> list[Part]:
    """Tendon parts for the female lower-limb muscles, from the fitted BodyParts3D muscles that Andreassen also
    has (by the same key and side)."""
    by_key = {}
    for belly in bellies:
        if belly.source == "andreassen" and belly.system == "muscular":
            _, kind, key, side = belly.id.split(":")
            by_key[(key.replace("-", " "), side)] = belly
    out = []
    for male in fitted_dups:
        match = andreassen_key_for(male.names["en"])
        if not match or match not in by_key:
            continue
        belly = by_key[match]
        centre = np.asarray(belly.vertices).mean(axis=0)
        ends: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {"Proximal": [], "Distal": []}
        for v, f in tendon_pieces(male, belly):
            ends["Proximal" if v.mean(axis=0)[1] > centre[1] else "Distal"].append((v, f))
        name = male.names["en"][0].lower() + male.names["en"][1:]
        for end, pieces in ends.items():
            if not pieces:
                continue
            offsets = np.cumsum([0] + [len(v) for v, _ in pieces[:-1]])
            vertices = np.concatenate([v for v, _ in pieces])
            faces = np.concatenate([f + o for (_, f), o in zip(pieces, offsets)])
            out.append(replace(male, id=f"{male.id}:{end.lower()}-tendon", system="muscular", vertices=vertices,
                               faces=faces, names={"en": f"{end} tendon of {name}"}, fma=None, uberon=None))
    return out
