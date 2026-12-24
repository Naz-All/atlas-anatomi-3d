"""Shape audit of a built body (data/work/<body>): what pokes out of the skin, left/right mismatches, gaps and
overlaps where bones meet, muscles that float off the skeleton or are rough, and organs outside the body.

Not part of the build. Run it after `python -m atlas_pipeline female`:

    cd pipeline && .venv/Scripts/python tools/shape_audit.py female [out.json]

Distances are in millimetres. A positive skin distance is outside the skin."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas_pipeline.skin_field import SkinField  # noqa: E402

SAMPLE = 3000
OUTSIDE_MM = 2.0
ORGAN_SYSTEMS = ("digestive", "respiratory", "urinary", "reproductive", "endocrine", "cardiac", "lymphatic")
# Bones that meet at a joint, BoneHub stems with {s} for the side. The gap is the closest approach of the two
# surfaces; the overlap is how far one surface runs into the other.
JOINTS = [
    ("SCAPULA_{s}", "HUMERUS_{s}"), ("CLAVICLE_{s}", "SCAPULA_{s}"), ("CLAVICLE_{s}", "STERNUM"),
    ("HUMERUS_{s}", "ULNA_{s}"), ("HUMERUS_{s}", "RADIUS_{s}"), ("RADIUS_{s}", "ULNA_{s}"),
    ("RADIUS_{s}", "SCAPHOID_{s}"), ("RADIUS_{s}", "LUNATE_{s}"),
    ("HIP_{s}", "FEMUR_{s}"), ("HIP_{s}", "SACRUM"), ("FEMUR_{s}", "TIBIA_{s}"), ("FEMUR_{s}", "PATELLA_{s}"),
    ("TIBIA_{s}", "FIBULA_{s}"), ("TIBIA_{s}", "TALUS_{s}"), ("FIBULA_{s}", "TALUS_{s}"),
    ("TALUS_{s}", "CALCANEUS_{s}"), ("TALUS_{s}", "NAVICULAR_{s}"),
    *[(f"METACARPAL_{n}_{{s}}", f"PHALANGE_HAND_{n}_{{s}}") for n in range(1, 6)],
    *[(f"METATARSAL_{n}_{{s}}", f"PHALANGE_FOOT_{n}_{{s}}") for n in range(1, 6)],
]
SPINE = ["SKULL_CRANIAL_MAXILLA", *[f"VERTEBRA_C{i}" for i in range(1, 8)], *[f"VERTEBRA_T{i}" for i in range(1, 13)],
         *[f"VERTEBRA_L{i}" for i in range(1, 7)], "SACRUM"]


def info_system(parts: dict[str, dict], key: str) -> str:
    return parts.get(key, {}).get("system", "")


class ShellSkin:
    """For a skin modelled as a shell with an inner and an outer surface (BodyParts3D's male skin, ~2 mm thick):
    the nearest-normal sign of SkinField reads every point inside the body as outside, because the nearest surface
    there is the inner one, whose normals face the body. Instead, voxelize the skin at `voxel` metres, flood the
    outside from the edge of the grid, and call everything the flood does not reach inside. The distance is to the
    nearest skin point; points in the skin's own voxels count as inside, so only points more than about one voxel
    outside are flagged. Gaps narrower than about 2 * seal voxels between body parts (arm against trunk)
    also count as inside."""

    def __init__(self, vertices: np.ndarray, faces: np.ndarray, voxel: float = 0.002, seal: int = 6):
        from scipy import ndimage
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        points = trimesh.sample.sample_surface(mesh, int(mesh.area / (voxel / 2) ** 2), seed=7)[0]
        self.lo, self.voxel = points.min(0) - 4 * voxel, voxel
        index = np.floor((points - self.lo) / voxel).astype(int)
        shape = index.max(0) + 5
        wall = np.zeros(shape, bool)
        wall[tuple(index.T)] = True
        # The shell is closed, but its inner surface reaches the outside through the mouth, nostrils and eyes:
        # seal openings narrower than 2 * seal voxels before flooding, then give the flood its thickness back.
        sealed = ndimage.binary_dilation(wall, iterations=seal)
        # Grow the flood back only through voxels that are not skin, so it stops at the skin instead of running
        # under it. It can still run up to about seal voxels in through an opening (nostril, mouth).
        outside = ndimage.binary_dilation(~ndimage.binary_fill_holes(sealed), iterations=seal, mask=~wall)
        self.inside = ~outside
        self._tree = cKDTree(points[::4])

    def signed(self, points: np.ndarray) -> np.ndarray:
        points = np.asarray(points, dtype=np.float64)
        distance = self._tree.query(points)[0]
        index = np.floor((points - self.lo) / self.voxel).astype(int)
        valid = np.all((index >= 0) & (index < self.inside.shape), axis=1)
        inside = np.zeros(len(points), bool)
        inside[valid] = self.inside[tuple(index[valid].T)]
        return np.where(inside, -distance, distance)


def load(body_dir: Path) -> tuple[dict[str, trimesh.Trimesh], dict[str, dict]]:
    meshes = {}
    for glb in sorted(body_dir.glob("*.glb")):
        scene = trimesh.load(glb, process=False)
        for node in scene.graph.nodes_geometry:
            transform, geometry = scene.graph[node]
            mesh = scene.geometry[geometry].copy()
            mesh.apply_transform(transform)
            meshes[node] = mesh
    parts = {p["id"]: p for p in json.loads(next(f for f in (body_dir / "manifest.draft.json", body_dir / "manifest.json") if f.exists()).read_text(encoding="utf-8"))["parts"]}
    return meshes, parts


def sample(points: np.ndarray, count: int = SAMPLE, seed: int = 0) -> np.ndarray:
    if len(points) <= count:
        return points
    return points[np.random.default_rng(seed).choice(len(points), count, replace=False)]


def roughness(mesh: trimesh.Trimesh) -> float:
    """Mean distance of each vertex from the centroid of its neighbours, in units of the mean edge length."""
    # One umbrella step of the pipeline's own Taubin (rows summing to one); trimesh's laplacian_calculation
    # leaves rows summing to 0.5 on welded meshes with doubled triangles and read those as very rough.
    from atlas_pipeline.mesh_refine import taubin
    moved = taubin(mesh.vertices, mesh.faces, 1, lamb=1.0)
    off = np.linalg.norm(moved - mesh.vertices, axis=1).mean()
    return float(off / max(mesh.edges_unique_length.mean(), 1e-9))


def signed_into(points: np.ndarray, mesh: trimesh.Trimesh) -> np.ndarray:
    """Signed distance of points to a closed mesh by its nearest vertex normal (negative inside)."""
    _, idx = cKDTree(mesh.vertices).query(points)
    return np.einsum("ij,ij->i", points - mesh.vertices[idx], mesh.vertex_normals[idx])


def joint_row(a: trimesh.Trimesh, b: trimesh.Trimesh) -> dict:
    """Closest approach of the two surfaces, and how far either runs into the other. The depth is signed by the
    closest triangle (checks.signed_surface_distance): the nearest-vertex normal reads thin crests and meshes
    with split vertices (BodyParts3D) wrong and reported overlaps of several millimetres that were not there."""
    from atlas_pipeline.checks import signed_surface_distance
    pa, pb = sample(np.asarray(a.vertices), 4000, 1), sample(np.asarray(b.vertices), 4000, 2)
    gap = float(cKDTree(pb).query(pa)[0].min() * 1000)

    def depth(points: np.ndarray, mesh: trimesh.Trimesh) -> float:
        # Only points within the other bone's box can be inside it; far off, the closest-of-k triangles can miss
        # the real closest one and read the sign wrong.
        lo, hi = mesh.bounds[0] - 0.001, mesh.bounds[1] + 0.001
        near = points[np.all((points > lo) & (points < hi), axis=1)]
        if not len(near):
            return 0.0
        return float(signed_surface_distance(near, np.asarray(mesh.vertices), np.asarray(mesh.faces)).min())

    into = min(depth(pa, b), depth(pb, a))
    return {"gapMm": round(gap, 1), "overlapMm": round(float(max(-into, 0.0) * 1000), 1)}


SIDE = re.compile(r"(left|right|_l\b|_r\b|LEFT|RIGHT|Left|Right)")


def mirror_key(name: str) -> str | None:
    swaps = {"left": "right", "right": "left", "Left": "Right", "Right": "Left", "LEFT": "RIGHT", "RIGHT": "LEFT"}
    out, n = SIDE.subn(lambda m: swaps.get(m.group(0), {"_l": "_r", "_r": "_l"}.get(m.group(0), m.group(0))), name)
    return out if n else None


def audit(body: str) -> dict:
    body_dir = Path(body) if Path(body).is_dir() else Path(__file__).resolve().parents[2] / "data" / "work" / body
    meshes, parts = load(body_dir)
    skin_id = next(k for k in meshes if k.endswith("VH_F_skin") or parts.get(k, {}).get("names", {}).get("en") == "Skin")
    skin = SkinField(meshes[skin_id].vertices, meshes[skin_id].faces)
    bones = [m for k, m in meshes.items() if info_system(parts, k) == "skeletal"]
    if bones and np.median(skin.signed(np.concatenate([b.vertices[::50] for b in bones]))) > 0:
        skin = ShellSkin(meshes[skin_id].vertices, meshes[skin_id].faces)  # skin has an inner surface too
    info = lambda k: parts.get(k, {})  # noqa: E731
    report: dict = {}

    # 1. Outside the skin.
    rows = []
    for k, m in meshes.items():
        if info(k).get("system") == "integumentary":
            continue
        d = skin.signed(sample(np.asarray(m.vertices))) * 1000
        rows.append({"id": k, "name": info(k).get("names", {}).get("en", k), "system": info(k).get("system"),
                     "origin": info(k).get("origin"), "fraction": round(float(np.mean(d > OUTSIDE_MM)), 3),
                     "maxMm": round(float(d.max()), 1)})
    report["outside"] = sorted((r for r in rows if r["fraction"] > 0), key=lambda r: (-r["fraction"], -r["maxMm"]))

    # 2. Left/right mismatches: the mirrored part's centroid and size against its partner.
    pairs, seen = [], set()
    for k in meshes:
        other = mirror_key(k)
        if not other or other not in meshes or k in seen or info(k).get("system") == "integumentary":
            continue
        seen |= {k, other}
        a, b = np.asarray(meshes[k].vertices), np.asarray(meshes[other].vertices) * [-1, 1, 1]
        ca, cb = a.mean(0), b.mean(0)
        sa, sb = np.linalg.norm(a - ca, axis=1).mean(), np.linalg.norm(b - cb, axis=1).mean()
        pairs.append({"a": k, "b": other, "name": info(k).get("names", {}).get("en", k), "system": info(k).get("system"),
                      "centroidMm": round(float(np.linalg.norm(ca - cb) * 1000), 1),
                      "sizeRatio": round(float(max(sa, sb) / max(min(sa, sb), 1e-9)), 2)})
    report["symmetry"] = sorted(pairs, key=lambda r: -r["centroidMm"])

    # 3. Joints.
    # BoneHub bones are named by stem (BH:HUMERUS_LEFT); BodyParts3D bones (the male body) by English name, mapped
    # to the same stems, with bones in several pieces (skull, phalanges) joined.
    from atlas_pipeline.crosswalk import bonehub_stem_for
    pieces: dict[str, list[trimesh.Trimesh]] = {}
    for k, m in meshes.items():
        if info(k).get("system") != "skeletal":
            continue
        stem = k[3:] if k.startswith("BH:") else bonehub_stem_for(info(k).get("names", {}).get("en", ""))
        if stem:
            pieces.setdefault(stem, []).append(m)
    stems = {stem: ms[0] if len(ms) == 1 else trimesh.util.concatenate(ms) for stem, ms in pieces.items()}
    bone = stems.get
    joints = []
    for side in ("LEFT", "RIGHT"):
        for a, b in JOINTS:
            ma, mb = bone(a.format(s=side)), bone(b.format(s=side))
            if ma is not None and mb is not None:
                joints.append({"joint": f"{a.format(s=side)}/{b.format(s=side)}", **joint_row(ma, mb)})
    for a, b in zip(SPINE, SPINE[1:]):
        if bone(a) is not None and bone(b) is not None:
            joints.append({"joint": f"{a}/{b}", **joint_row(bone(a), bone(b))})
    report["joints"] = joints

    # 4. Muscles: off the skeleton, and rough.
    bones = np.concatenate([sample(np.asarray(m.vertices), 3000, 3) for k, m in meshes.items()
                            if info(k).get("system") == "skeletal"])
    bone_tree = cKDTree(bones)
    muscles = []
    for k, m in meshes.items():
        if info(k).get("system") != "muscular":
            continue
        d = bone_tree.query(sample(np.asarray(m.vertices), 2000, 4))[0] * 1000
        muscles.append({"id": k, "name": info(k).get("names", {}).get("en", k), "origin": info(k).get("origin"),
                        "boneGapMm": round(float(d.min()), 1), "roughness": round(roughness(m), 3)})
    report["muscles"] = muscles

    # 5. Organs outside the body.
    organs = []
    for k, m in meshes.items():
        if info(k).get("system") not in ORGAN_SYSTEMS:
            continue
        d = skin.signed(sample(np.asarray(m.vertices))) * 1000
        organs.append({"id": k, "name": info(k).get("names", {}).get("en", k), "system": info(k).get("system"),
                       "outsideFraction": round(float(np.mean(d > -1.0)), 3), "maxMm": round(float(d.max()), 1)})
    report["organs"] = sorted((o for o in organs if o["outsideFraction"] > 0), key=lambda o: -o["outsideFraction"])
    return report


def summary(report: dict) -> str:
    lines = []
    out = report["outside"]
    lines.append(f"Menembus kulit (>{OUTSIDE_MM:.0f} mm): {sum(r['fraction'] > 0.02 for r in out)} bagian lebih dari 2%")
    lines += [f"  {r['fraction']:.0%} maks {r['maxMm']} mm  {r['name']} ({r['system']}, {r['origin']})" for r in out[:15]]
    sym = [r for r in report["symmetry"] if r["centroidMm"] > 15 or r["sizeRatio"] > 1.15]
    lines.append(f"Kiri/kanan tidak cocok (pusat >15 mm atau ukuran >15%): {len(sym)} pasang")
    lines += [f"  pusat {r['centroidMm']} mm, ukuran x{r['sizeRatio']}  {r['name']} ({r['system']})" for r in sym[:15]]
    bad = [j for j in report["joints"] if j["gapMm"] > 4 or j["overlapMm"] > 2]
    lines.append(f"Sendi bercelah >4 mm atau bertumpuk >2 mm: {len(bad)} dari {len(report['joints'])}")
    lines += [f"  celah {j['gapMm']} mm, tumpuk {j['overlapMm']} mm  {j['joint']}" for j in bad]
    mus = report["muscles"]
    far = sorted((m for m in mus if m["boneGapMm"] > 15), key=lambda m: -m["boneGapMm"])
    rough = sorted(mus, key=lambda m: -m["roughness"])
    lines.append(f"Otot >15 mm dari tulang mana pun: {len(far)}")
    lines += [f"  {m['boneGapMm']} mm  {m['name']} ({m['origin']})" for m in far[:10]]
    lines.append(f"Kekasaran otot: median {np.median([m['roughness'] for m in mus]):.3f}; paling kasar:")
    lines += [f"  {m['roughness']}  {m['name']} ({m['origin']})" for m in rough[:10]]
    org = report["organs"]
    lines.append(f"Organ dengan bagian di luar badan: {len(org)}")
    lines += [f"  {o['outsideFraction']:.0%} maks {o['maxMm']} mm  {o['name']} ({o['system']})" for o in org[:10]]
    return "\n".join(lines)


if __name__ == "__main__":
    result = audit(sys.argv[1] if len(sys.argv) > 1 else "female")
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(summary(result))
