"""Quick shaded renders of a built body for checking its shape, without a browser.

Not part of the build:

    cd pipeline && .venv/Scripts/python tools/render_views.py female muscular,skeletal front out.png [x0 y0 x1 y1] [width]

Systems are the GLB names in data/work/<body>. Views: front, back, left, right, top, bottom. The box is in metres in the
view's own axes (horizontal, vertical); by default the whole body. Each part gets its own colour."""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import numpy as np
import trimesh

VIEWS = {  # view -> (horizontal axis, vertical axis, toward-camera axis) as signed atlas axes
    "front": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "back": ((-1, 0, 0), (0, 1, 0), (0, 0, -1)),
    "left": ((0, 0, -1), (0, 1, 0), (1, 0, 0)),
    "right": ((0, 0, 1), (0, 1, 0), (-1, 0, 0)),
    "top": ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
    "bottom": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
}


def write_png(path: Path, image: np.ndarray) -> None:
    h, w, _ = image.shape
    raw = b"".join(b"\x00" + image[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def colour(name: str) -> np.ndarray:
    h = (zlib.crc32(name.encode()) % 1000) / 1000
    return np.array([150 + 90 * h, 70 + 60 * (1 - h), 70 + 40 * h])


def render(body: str, systems: list[str], view: str, out: Path, box: tuple[float, ...] | None = None,
           width: int = 800, density: float = 6e6) -> None:
    root = Path(body) if Path(body).is_dir() else Path(__file__).resolve().parents[2] / "data" / "work" / body
    axes = np.array(VIEWS[view], dtype=np.float64)
    points, normals, colours = [], [], []
    for system in systems:
        scene = trimesh.load(root / f"{system}.glb", process=False)
        for node in scene.graph.nodes_geometry:
            transform, geometry = scene.graph[node]
            mesh = scene.geometry[geometry].copy()
            mesh.apply_transform(transform)
            p, face = trimesh.sample.sample_surface(mesh, max(1500, int(mesh.area * density)), seed=1)
            points.append(p @ axes.T)
            normals.append(mesh.face_normals[face] @ axes.T)
            colours.append(np.tile(colour(node), (len(p), 1)))
    p, n, c = np.concatenate(points), np.concatenate(normals), np.concatenate(colours)
    if box is None:
        lo, hi = p[:, :2].min(0) - 0.02, p[:, :2].max(0) + 0.02
    else:
        lo, hi = np.array(box[:2]), np.array(box[2:])
    keep = np.all((p[:, :2] > lo) & (p[:, :2] < hi), axis=1)
    p, n, c = p[keep], n[keep], c[keep]
    k = width / (hi[0] - lo[0])
    height = int((hi[1] - lo[1]) * k)
    x = ((p[:, 0] - lo[0]) * k).astype(int)
    y = (height - 1 - (p[:, 1] - lo[1]) * k).astype(int)
    light = np.array([0.3, 0.5, 1.0]) / np.linalg.norm([0.3, 0.5, 1.0])
    shade = np.clip(np.abs(n @ light), 0.18, 1.0)[:, None]
    order = np.argsort(p[:, 2])
    image = np.full((height, width, 3), 22, np.uint8)
    for dx in (0, 1):
        for dy in (0, 1):
            image[np.clip(y[order] + dy, 0, height - 1), np.clip(x[order] + dx, 0, width - 1)] = \
                (c[order] * shade[order]).clip(0, 255).astype(np.uint8)
    write_png(out, image)


if __name__ == "__main__":
    body, systems, view, out = sys.argv[1:5]
    rest = [float(v) for v in sys.argv[5:]]
    render(body, systems.split(","), view, Path(out), tuple(rest[:4]) if len(rest) >= 4 else None,
           int(rest[4]) if len(rest) >= 5 else 800)
