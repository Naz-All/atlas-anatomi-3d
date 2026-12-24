"""Turn a TotalSegmentator label map of the Visible Human Female CT into the STL meshes the female body uses.

Not part of the build: it needs TotalSegmentator (PyTorch), which the pipeline does not install. To redo it:

    python -m venv ts && ts/Scripts/python -m pip install TotalSegmentator trimesh scikit-image
    # CT: BoneHub, visible_human_3d_models/CT/Image/02_Female.nii.gz (CC BY 4.0), resampled to 1.5 mm
    ts/Scripts/TotalSegmentator -i female_1p5.nii.gz -o seg_total.nii.gz --ml --fast --device cpu
    ts/Scripts/python pipeline/tools/totalseg_meshes.py seg_total.nii.gz pipeline/assets/totalseg

The meshes are written in millimetres in the frame of the BoneHub STL files (the CT's own LPS frame)."""
import sys
from pathlib import Path

import nibabel as nib
import numpy as np
import trimesh
from scipy import ndimage
from skimage import measure
from totalsegmentator.map_to_binary import class_map

STRUCTURES = ("autochthon_left", "autochthon_right")
SMOOTH_VOXELS = 1.0


def mesh_of(labels: np.ndarray, value: int, affine: np.ndarray) -> trimesh.Trimesh:
    mask = labels == value
    blobs, count = ndimage.label(mask)
    if count > 1:  # keep the main body of the structure, drop stray specks
        mask = blobs == 1 + int(np.argmax(ndimage.sum(mask, blobs, range(1, count + 1))))
    box = tuple(slice(max(lo - 4, 0), hi + 4) for lo, hi in
                ((int(axis.min()), int(axis.max()) + 1) for axis in np.nonzero(mask)))
    field = ndimage.gaussian_filter(np.pad(mask[box].astype(np.float32), 2), SMOOTH_VOXELS)
    vertices, faces, _, _ = measure.marching_cubes(field, 0.5)
    vertices = vertices - 2 + [s.start for s in box]
    world = nib.affines.apply_affine(affine, vertices) * [-1.0, -1.0, 1.0]  # RAS → LPS, BoneHub's frame
    mesh = trimesh.Trimesh(world, faces, process=True)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def main(label_map: str, out_dir: str) -> None:
    image = nib.load(label_map)
    labels = np.asanyarray(image.dataobj)
    value_of = {name: value for value, name in class_map["total"].items()}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name in STRUCTURES:
        mesh = mesh_of(labels, value_of[name], image.affine)
        mesh.export(out / f"{name}.stl")
        print(name, len(mesh.faces), "faces", round(mesh.volume / 1000, 1), "ml", mesh.bounds.round(0).tolist())


if __name__ == "__main__":
    main(*sys.argv[1:3])
