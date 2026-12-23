import numpy as np
import trimesh
from scipy.spatial import cKDTree

from atlas_pipeline.parts import Part
from atlas_pipeline.tendons import leg_tendons, tendon_pieces


def part(pid, name, mesh, source="bodyparts3d"):
    return Part(pid, "muscular", "left", "perempuan-asli", source, pid, {"en": name},
                np.asarray(mesh.vertices, float), np.asarray(mesh.faces))


def male_muscle():
    """A fleshy belly (y 0.20-0.30, 20 mm thick) whose thin tendon (6 mm) runs down to y = 0.05."""
    belly = trimesh.creation.cylinder(radius=0.020, height=0.10, sections=32)
    belly.apply_translation([0, 0.25, 0])
    tendon = trimesh.creation.cylinder(radius=0.003, height=0.16, sections=16)
    tendon.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    tendon.apply_translation([0.004, 0.13, 0])
    tendon = trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(tendon.vertices, tendon.faces, 0.003))
    belly = trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(belly.vertices, belly.faces, 0.004))
    return trimesh.util.concatenate([belly, tendon])


def female_belly():
    """The female belly sits 12 mm higher and is a little shorter."""
    mesh = trimesh.creation.cylinder(radius=0.019, height=0.09, sections=32)
    mesh.apply_translation([0, 0.262, 0])
    return trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, 0.004))


def test_tendon_pieces_keep_the_thin_tendon_and_join_it_to_the_belly():
    male = part("BP3D:M", "Left soleus", male_muscle())
    belly = part("AND:muscle:soleus:left", "Left soleus", female_belly(), source="andreassen")
    pieces = tendon_pieces(male, belly)
    assert len(pieces) == 1                      # the male belly is too thick to count as tendon
    v, _ = pieces[0]
    assert v[:, 1].min() < 0.06                 # reaches down to where the tendon ends
    gap = cKDTree(belly.vertices).query(v)[0].min()
    assert gap < 0.002                          # its upper end touches the female belly
    bottom = v[v[:, 1] < 0.07]
    assert np.allclose(bottom[:, 0].mean(), 0.004, atol=0.001)   # the end at the bone did not move


def test_leg_tendons_names_the_end_and_matches_by_key_and_side():
    male = part("BP3D:M", "Left soleus", male_muscle())
    belly = part("AND:muscle:soleus:left", "Left soleus", female_belly(), source="andreassen")
    other_side = part("AND:muscle:soleus:right", "Right soleus", female_belly(), source="andreassen")
    (tendon,) = leg_tendons([male], [belly, other_side])
    assert tendon.id == "BP3D:M:distal-tendon"
    assert tendon.names["en"] == "Distal tendon of left soleus"
    assert tendon.system == "muscular" and tendon.fma is None
