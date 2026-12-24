import numpy as np
import trimesh

from atlas_pipeline.finger_pose import StraightDigit, centerline, skin_fingers
from atlas_pipeline.registration import Similarity
from atlas_pipeline.skeleton_fit import _two_link


def bent_tube(radius=0.006, straight=0.03, bend_degrees=70.0, rings=240, around=24):
    """A tube along +x that turns upward by `bend_degrees` over a short arc, then runs straight again."""
    arc = 0.012
    lengths = np.linspace(0.0, 2 * straight + arc, rings)
    centres, tangents = [], []
    for s in lengths:
        if s <= straight:
            centre, angle = np.array([s, 0.0, 0.0]), 0.0
        else:
            turned = min(s - straight, arc)
            angle = np.radians(bend_degrees) * turned / arc
            r = arc / np.radians(bend_degrees)
            centre = np.array([straight + r * np.sin(angle), r * (1 - np.cos(angle)), 0.0])
            centre = centre + max(s - straight - arc, 0.0) * np.array([np.cos(angle), np.sin(angle), 0.0])
        centres.append(centre)
        tangents.append(np.array([np.cos(angle), np.sin(angle), 0.0]))
    vertices, faces = [], []
    for centre, tangent in zip(centres, tangents):
        up = np.cross([0.0, 0.0, 1.0], tangent)
        for k in range(around):
            a = 2 * np.pi * k / around
            vertices.append(centre + radius * (np.cos(a) * up + np.sin(a) * np.array([0.0, 0.0, 1.0])))
    for i in range(rings - 1):
        for k in range(around):
            a, b = i * around + k, i * around + (k + 1) % around
            faces += [[a, b, a + around], [b, b + around, a + around]]
    return np.array(vertices), np.array(faces), 2 * straight + arc


def test_straight_digit_unbends_a_bent_tube_and_keeps_its_length_and_width():
    vertices, faces, length = bent_tube()
    digit = StraightDigit(centerline(vertices, faces, np.zeros(3)), Similarity.identity())
    out = digit.straighten(vertices)
    along = (out - digit.line[0]) @ digit.direction
    radial = np.linalg.norm((out - digit.line[0]) - np.outer(along, digit.direction), axis=1)
    assert abs(np.ptp(along) - length) < 0.004  # panjangnya tetap
    # Bagian setelah tekukan jadi lurus: semua titiknya sejauh jari-jari dari sumbu. Di tekukan sendiri sisi
    # dalamnya terjepit, jadi di situ hanya dicek kasar.
    distal = along > along.min() + 0.7 * np.ptp(along)
    assert np.all(np.abs(radial[distal] - 0.006) < 0.0007)
    assert radial.max() < 0.010 and radial.min() > 0.002
    assert abs(digit.direction @ np.array([1.0, 0.0, 0.0])) > 0.99


def test_straight_digit_thin_narrows_only_the_cross_section():
    vertices, faces, _ = bent_tube(bend_degrees=30.0)
    line = centerline(vertices, faces, np.zeros(3))
    full_digit = StraightDigit(line, Similarity.identity())
    full, thin = full_digit.apply(vertices), StraightDigit(line, Similarity.identity(), thin=0.5).apply(vertices)

    def split(points):
        offset = points - line[0]
        along = offset @ full_digit.direction
        return along, np.linalg.norm(offset - np.outer(along, full_digit.direction), axis=1)

    (a_full, r_full), (a_thin, r_thin) = split(full), split(thin)
    assert np.allclose(a_thin, a_full, atol=5e-4)
    assert np.allclose(r_thin, 0.5 * r_full, atol=5e-4)


def test_skin_fingers_finds_each_finger_tip_and_axis():
    palm = trimesh.creation.box(extents=[0.08, 0.09, 0.02])
    directions = {-0.03: [-0.2, -1.0, 0.0], -0.01: [0.0, -1.0, 0.0], 0.01: [0.1, -1.0, 0.0], 0.03: [0.3, -1.0, 0.0]}
    parts, expect = [palm], []
    for x, direction in directions.items():
        direction = np.array(direction) / np.linalg.norm(direction)
        finger = trimesh.creation.capsule(height=0.07, radius=0.007)
        finger.apply_translation([0, 0, 0.035])
        finger.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], direction))
        start = np.array([x, -0.04, 0.0])
        finger.apply_translation(start)
        parts.append(finger)
        expect.append((start + 0.07 * direction, direction))
    points = np.concatenate([trimesh.sample.sample_surface(p, 20000, seed=3)[0] for p in parts])
    found = skin_fingers(points, wrist=np.array([0.0, 0.045, 0.0]), elbow=np.array([0.0, 0.3, 0.0]))
    assert len(found) == 4
    for tip, direction in expect:
        middle, axis = min(found, key=lambda f: np.linalg.norm(f[0] - tip))
        assert np.linalg.norm(middle - tip) < 0.008
        assert axis @ direction > 0.97


def test_two_link_bends_when_the_chain_is_longer_than_the_distance():
    pivot, target = np.zeros(3), np.array([0.08, 0.0, 0.0])
    joint = _two_link(pivot, 0.05, 0.05, target, np.array([0.04, 1.0, 0.0]))
    assert abs(np.linalg.norm(joint - pivot) - 0.05) < 1e-9 and abs(np.linalg.norm(target - joint) - 0.05) < 1e-9
    assert joint[1] > 0  # menekuk ke arah yang diminta
    straight = _two_link(pivot, 0.03, 0.03, target, np.array([0.04, 1.0, 0.0]))
    assert np.allclose(straight, [0.03, 0.0, 0.0])
