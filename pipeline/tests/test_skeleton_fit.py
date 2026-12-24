import numpy as np
import pytest
import trimesh
from scipy.spatial.transform import Rotation

from atlas_pipeline.registration import Similarity
from atlas_pipeline.skeleton_fit import fit_pairs, limb_centerline, repose_arm, repose_foot
from atlas_pipeline.skin_field import SkinField


def tube(start, end, radius):
    return trimesh.creation.cylinder(radius=radius, segment=[np.asarray(start, float), np.asarray(end, float)], sections=48)


def union(*meshes):
    return trimesh.util.concatenate(meshes)


def test_fit_pairs_recovers_known_transform():
    rot = Similarity(1.0, Rotation.from_rotvec([0, 0, 0.14]).as_matrix(), np.array([0.05, 0, 0.01]))
    femur = tube([0.1, 0.5, 0], [0.12, 0.9, 0.02], 0.015)
    femur.vertices[:3] += 0.01                                     # sedikit tidak simetris
    bones = {"FEMUR_LEFT": femur}
    targets = {"FEMUR_LEFT": rot.apply(femur.vertices)}
    found = fit_pairs(bones, targets, ["FEMUR_LEFT"], Similarity.identity(), with_scale=False)
    assert np.abs(found.apply(femur.vertices) - targets["FEMUR_LEFT"]).max() < 1e-3


ARM_TOP, ARM_BOTTOM = [0.17, 0.45, 0.0], [0.48, -0.22, 0.0]       # lengan lurus, terbuka ±25°
# Badan dibuat lebih ramping dari lengan supaya kedua tabung tertutup itu tidak saling tumpang di dalam: jarak
# bertanda ke gabungan dua permukaan tertutup yang tumpang tindih tidak bermakna di daerah sambungannya.
SKIN = union(tube([0, -0.4, 0], [0, 0.6, 0], 0.12), tube(ARM_TOP, ARM_BOTTOM, 0.045))


def test_limb_centerline_follows_tilted_tube():
    line = limb_centerline(SkinField(SKIN.vertices, SKIN.faces, samples=200_000), "left", below_y=0.3)
    line = line[line[:, 1] > -0.15]                                  # jauhi tutup ujung tabung
    axis = (np.array(ARM_BOTTOM) - ARM_TOP) / np.linalg.norm(np.subtract(ARM_BOTTOM, ARM_TOP))
    offsets = line - ARM_TOP
    dist = np.linalg.norm(offsets - np.outer(offsets @ axis, axis), axis=1)
    assert len(line) > 20 and dist.max() < 0.004


def test_limb_centerline_on_the_right_side_is_mirrored():
    mirrored = SKIN.copy()
    mirrored.vertices[:, 0] *= -1
    mirrored.invert()
    line = limb_centerline(SkinField(mirrored.vertices, mirrored.faces, samples=200_000), "right", below_y=0.3)
    assert (line[:, 0] < -0.15).all()


def test_repose_arm_puts_bent_arm_inside_straight_tube():
    skin = SkinField(SKIN.vertices, SKIN.faces, samples=200_000)
    shoulder, elbow = np.array([0.18, 0.43, 0]), np.array([0.19, 0.15, 0])
    wrist = elbow + [0.0, -0.08, 0.22]                               # siku menekuk 70° ke depan, seperti CT
    bones = {"CLAVICLE_LEFT": tube([0.02, 0.50, 0.03], [0.12, 0.50, 0.0], 0.008).vertices,
             "SCAPULA_LEFT": tube([0.08, 0.45, -0.08], [0.10, 0.35, -0.09], 0.01).vertices,
             "HUMERUS_LEFT": tube(shoulder, elbow, 0.011).vertices,
             "RADIUS_LEFT": tube(elbow + [0.01, -0.01, 0.0], wrist, 0.008).vertices,
             "ULNA_LEFT": tube(elbow + [-0.01, -0.01, 0.0], wrist, 0.008).vertices,
             "PHALANGE_HAND_3_LEFT": tube(wrist, wrist + [0, -0.02, 0.15], 0.006).vertices,
             "METACARPAL_3_LEFT": tube(wrist, wrist + [0, -0.01, 0.08], 0.006).vertices}
    centerline = limb_centerline(skin, "left", below_y=0.3)
    placed = repose_arm(bones, Similarity.identity(), centerline, skin, "left")
    seg = {"CLAVICLE_LEFT": "girdle", "SCAPULA_LEFT": "girdle", "HUMERUS_LEFT": "upperarm", "RADIUS_LEFT": "forearm",
           "ULNA_LEFT": "forearm", "PHALANGE_HAND_3_LEFT": "hand", "METACARPAL_3_LEFT": "hand"}
    pts = np.concatenate([placed[seg[s]].apply(v) for s, v in bones.items()])
    assert np.mean(skin.signed(pts) > 0.002) <= 0.02


def test_repose_arm_turns_the_girdle_at_its_medial_end_when_the_ct_frame_is_off_centre():
    skin = SkinField(SKIN.vertices, SKIN.faces, samples=200_000)
    shift = np.array([-0.20, 0.0, 0.0])    # CT: garis tengah di x = -0,20, sehingga ujung luar klavikula paling dekat x = 0
    clavicle = tube([0.02, 0.50, 0.03], [0.12, 0.53, 0.0], 0.008).vertices
    bones = {"CLAVICLE_LEFT": clavicle + shift,
             "SCAPULA_LEFT": tube([0.08, 0.45, -0.08], [0.10, 0.35, -0.09], 0.01).vertices + shift,
             "HUMERUS_LEFT": tube([0.18, 0.43, 0], [0.19, 0.15, 0], 0.011).vertices + shift,
             "RADIUS_LEFT": tube([0.20, 0.14, 0], [0.19, 0.07, 0.22], 0.008).vertices + shift,
             "ULNA_LEFT": tube([0.18, 0.14, 0], [0.19, 0.07, 0.22], 0.008).vertices + shift,
             "METACARPAL_3_LEFT": tube([0.19, 0.07, 0.22], [0.19, 0.06, 0.30], 0.006).vertices + shift,
             "PHALANGE_HAND_3_LEFT": tube([0.19, 0.06, 0.305], [0.19, 0.05, 0.37], 0.006).vertices + shift}
    parent = Similarity(1.0, np.eye(3), -shift)
    placed = repose_arm(bones, parent, limb_centerline(skin, "left", below_y=0.3), skin, "left")
    medial = clavicle[np.argmin(clavicle[:, 0])]
    assert np.linalg.norm(placed["girdle"].apply(medial + shift) - medial) < 0.002   # diputar di ujung dalamnya


def test_repose_arm_turns_curled_fingers_at_their_knuckles():
    skin = SkinField(SKIN.vertices, SKIN.faces, samples=200_000)
    axis = (np.array(ARM_BOTTOM) - ARM_TOP) / np.linalg.norm(np.subtract(ARM_BOTTOM, ARM_TOP))
    shoulder = np.array(ARM_TOP) + 0.01 * axis
    elbow, wrist = shoulder + 0.28 * axis, shoulder + 0.52 * axis
    curl = np.cross(axis, [0, 0, 1.0])
    # Dua jari menekuk ke arah berlawanan: satu putaran kaku untuk seluruh tangan tidak bisa memasukkan keduanya.
    knuckles = {2: wrist + 0.08 * axis + 0.01 * curl, 4: wrist + 0.08 * axis - 0.01 * curl}
    bones = {"CLAVICLE_LEFT": tube([0.02, 0.50, 0.03], [0.12, 0.50, 0.0], 0.008).vertices,
             "SCAPULA_LEFT": tube([0.08, 0.45, -0.08], [0.10, 0.35, -0.09], 0.01).vertices,
             "HUMERUS_LEFT": tube(shoulder, elbow, 0.011).vertices,
             "RADIUS_LEFT": tube(elbow + [0.01, 0, 0], wrist, 0.008).vertices,
             "ULNA_LEFT": tube(elbow - [0.01, 0, 0], wrist, 0.008).vertices,
             "PHALANGE_HAND_3_LEFT": tube(wrist + 0.085 * axis, wrist + 0.13 * axis, 0.006).vertices}
    for n, sign in ((2, 1), (4, -1)):
        bones[f"METACARPAL_{n}_LEFT"] = tube(wrist + sign * 0.01 * curl, knuckles[n], 0.006).vertices
        bones[f"PHALANGE_HAND_{n}_LEFT"] = tube(knuckles[n] + sign * 0.005 * curl, knuckles[n] + sign * 0.07 * curl,
                                                0.006).vertices
    centerline = limb_centerline(skin, "left", below_y=0.3)
    placed = repose_arm(bones, Similarity.identity(), centerline, skin, "left")
    fingers = np.concatenate([bones["PHALANGE_HAND_2_LEFT"], bones["PHALANGE_HAND_4_LEFT"]])
    assert np.mean(skin.signed(placed["hand"].apply(fingers)) > 0.002) > 0.1       # tanpa putaran jari: keluar kulit
    for n in (2, 4):
        finger = bones[f"PHALANGE_HAND_{n}_LEFT"]
        assert np.mean(skin.signed(placed[f"digit{n}"].apply(finger)) > 0.002) <= 0.02
        knuckle_f = placed["hand"].apply(knuckles[n])
        assert np.linalg.norm(placed[f"digit{n}"].apply(knuckles[n]) - knuckle_f) < 0.004  # tetap di buku jarinya


def test_repose_foot_turns_pointed_foot_flat():
    ankle = np.array([0.1, 0.08, -0.05])
    leg = tube(ankle + [0, 0.025, 0], ankle + [0, 0.42, 0], 0.04)       # 5 mm di atas kotak: dua permukaan tertutup tidak boleh tumpang
    sole = trimesh.creation.box([0.09, 0.10, 0.30]).apply_translation([0.1, 0.05, 0.01])    # telapak rata, ke +Z
    shape = union(leg, sole)
    skin = SkinField(shape.vertices, shape.faces, samples=200_000)
    down = Rotation.from_rotvec([0.7, 0, 0])                         # menjinjit ±40°

    def bone(extents, center):
        return down.apply(trimesh.creation.box(extents).subdivide().subdivide().vertices + center) + ankle

    bones = {"TALUS_LEFT": bone([0.03, 0.03, 0.04], [0, 0, 0]),
             "CALCANEUS_LEFT": bone([0.04, 0.04, 0.07], [0, -0.01, -0.03]),
             "METATARSAL_2_LEFT": bone([0.015, 0.015, 0.08], [0, -0.005, 0.1])}
    placed = repose_foot(bones, Similarity.identity(), skin, "left")
    pts = placed.apply(np.concatenate(list(bones.values())))
    main = np.linalg.svd(pts - pts.mean(0))[2][0]
    assert abs(main[2]) > np.cos(np.radians(5))


@pytest.mark.realdata
def test_real_skeleton_fit(raw_dir):
    import json
    from atlas_pipeline.bonehub import find_bonehub, load_bonehub
    from atlas_pipeline.hra_glb import read_hra_glb
    from atlas_pipeline.skeleton_fit import LEG_PAIRS, SEGMENT_FALLBACKS, TRUNK_PAIRS, fit_skeleton
    hra = {m.node: m for m in read_hra_glb(raw_dir / "hra" / "3d-vh-f-united.glb")}
    skin = SkinField(hra["VH_F_skin"].vertices, hra["VH_F_skin"].faces)
    bones = load_bonehub(find_bonehub(raw_dir))
    fit = fit_skeleton(bones, hra, skin)
    out = raw_dir.parent / "work" / "female"
    out.mkdir(parents=True, exist_ok=True)
    (out / "skeleton-report.json").write_text(json.dumps(fit.report, indent=1), encoding="utf-8")
    trunk = {k: v["meanMm"] for k, v in fit.report["bones"].items() if k in TRUNK_PAIRS}
    legs = {k: v["meanMm"] for k, v in fit.report["bones"].items() if any(k in p for p in LEG_PAIRS.values())}
    # Sternum: HRA has it as two separate pieces (manubrium, body); 5.1 mm against one trunk transform is accepted.
    limits = {"STERNUM": 6.0}
    assert len(trunk) == len(TRUNK_PAIRS) and all(v <= limits.get(k, 5.0) for k, v in trunk.items()), trunk
    assert len(legs) == 8 and max(legs.values()) <= 5.0, legs
    bad = {seg: v for seg, v in fit.report["segments"].items()
           if isinstance(v, dict) and v["outsideFraction"] > 0.02}
    unresolved = {seg: v for seg, v in bad.items()
                  if not any(fit.segment_of[s] == seg for s in SEGMENT_FALLBACKS)}
    assert all(v["outsideFraction"] <= 0.10 for v in unresolved.values()), bad


def test_elbow_from_mirror_takes_the_forearm_along_with_the_mirrored_humerus_the_right_way_round():
    from atlas_pipeline.skeleton_fit import _elbow_from_mirror

    def dense(mesh):
        return trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, 0.004))

    # A humerus is nearly a cylinder; the condyle-like bump near its lower end is what tells its turn apart.
    humerus = dense(union(tube([0.2, 1.3, 0], [0.2, 1.0, 0], 0.012),
                          trimesh.creation.box([0.06, 0.03, 0.025]).apply_translation([0.22, 1.02, 0.02])))
    radius = dense(tube([0.22, 0.99, 0.015], [0.24, 0.76, 0.02], 0.006))
    ulna = dense(tube([0.19, 1.0, -0.01], [0.2, 0.76, -0.005], 0.006))
    flip = lambda points: points * np.array([-1.0, 1.0, 1.0])  # noqa: E731
    # The right humerus: the mirrored left one, turned 160° about its own length and moved, as the CT has it.
    spin = Rotation.from_rotvec([0, np.radians(160), 0]).as_matrix()
    centre = flip(humerus.vertices).mean(axis=0)
    place = lambda points: (points - centre) @ spin.T + centre + np.array([0.01, 0.02, -0.005])  # noqa: E731
    bones = {"HUMERUS_LEFT": humerus, "RADIUS_LEFT": radius, "ULNA_LEFT": ulna,
             "HUMERUS_RIGHT": trimesh.Trimesh(place(flip(humerus.vertices)), humerus.faces[:, ::-1]),
             "RADIUS_RIGHT": trimesh.Trimesh(flip(radius.vertices) + 0.3, radius.faces[:, ::-1]),  # cut and lost
             "ULNA_RIGHT": trimesh.Trimesh(flip(ulna.vertices) + 0.3, ulna.faces[:, ::-1])}
    replaced = {"RADIUS_RIGHT", "ULNA_RIGHT"}
    shifts: dict = {}
    _elbow_from_mirror(bones, flip, replaced, shifts)
    assert replaced == {"HUMERUS_RIGHT", "RADIUS_RIGHT", "ULNA_RIGHT"}
    # Half a turn off would put the forearm about 4 cm away; ICP on a near-cylinder leaves a few millimetres.
    for stem, mesh in (("RADIUS", radius), ("ULNA", ulna)):
        expected = place(flip(mesh.vertices))
        assert np.linalg.norm(bones[f"{stem}_RIGHT"].vertices - expected, axis=1).mean() < 0.012
    assert "RIGHT" in shifts
