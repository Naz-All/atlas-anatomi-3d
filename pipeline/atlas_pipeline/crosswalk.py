"""Name crosswalks from BodyParts3D (male) to the female sources: BoneHub bone stems and Andreassen muscle keys."""
from __future__ import annotations

import re

from .andreassen import ANDREASSEN_MUSCLES
from .bonehub import FINGERS, ORDINALS, TOES

FIT_ONLY_BONES = ("Hyoid bone", "Sesamoid bone of left foot", "Sesamoid bone of right foot")

_SKULL = ("frontal bone", "occipital bone", "parietal bone", "temporal bone", "sphenoid bone", "ethmoid", "vomer",
          "lacrimal bone", "nasal bone", "palatine bone", "maxilla", "zygomatic bone", "inferior nasal concha")
_FIXED = {"atlas": "VERTEBRA_C1", "axis": "VERTEBRA_C2", "body of sternum": "STERNUM", "manubrium": "STERNUM",
          "xiphoid process": "STERNUM", "sacrum": "SACRUM", "coccyx": "SACRUM", "mandible": "SKULL_MANDIBLE"}
_PLAIN = {"calcaneus": "CALCANEUS", "talus": "TALUS", "cuboid bone": "CUBOID", "medial cuneiform bone":
          "MEDIAL_CUNEIFORM", "intermediate cuneiform bone": "INTERMEDIATE_CUNEIFORM", "lateral cuneiform bone":
          "LATERAL_CUNEIFORM", "capitate": "CAPITATE", "hamate": "HAMATE", "lunate": "LUNATE", "pisiform": "PISIFORM",
          "scaphoid": "SCAPHOID", "trapezium": "TRAPEZIUM", "trapezoid": "TRAPEZOID", "triquetral": "TRIQUETRUM",
          "femur": "FEMUR", "fibula": "FIBULA", "tibia": "TIBIA", "patella": "PATELLA", "humerus": "HUMERUS",
          "radius": "RADIUS", "ulna": "ULNA", "clavicle": "CLAVICLE", "scapula": "SCAPULA", "hip bone": "HIP"}
_REGION = {"cervical": "C", "thoracic": "T", "lumbar": "L"}
_SIDE = r"(left|right)"


def is_tooth(name_en: str) -> bool:
    return "tooth" in name_en.lower()


def bonehub_stem_for(name_en: str) -> str | None:
    """BoneHub stem of the female bone that stands for this BodyParts3D bone, or None."""
    name = name_en.strip().lower()
    if name in _FIXED:
        return _FIXED[name]
    if re.fullmatch(rf"(?:{_SIDE} )?(?:{'|'.join(_SKULL)})", name):
        return "SKULL_CRANIAL_MAXILLA"
    vertebra = re.fullmatch(r"(\w+) (cervical|thoracic|lumbar) vertebra", name)
    if vertebra and vertebra.group(1) in ORDINALS:
        return f"VERTEBRA_{_REGION[vertebra.group(2)]}{ORDINALS.index(vertebra.group(1)) + 1}"
    phalanx = re.fullmatch(rf"(?:proximal|middle|distal) phalanx of {_SIDE} ({'|'.join(FINGERS + TOES)})", name)
    if phalanx:
        digit = phalanx.group(2)
        kind, n = ("HAND", FINGERS.index(digit) + 1) if digit in FINGERS else ("FOOT", TOES.index(digit) + 1)
        return f"PHALANGE_{kind}_{n}_{phalanx.group(1).upper()}"
    navicular = re.fullmatch(rf"navicular bone of {_SIDE} foot", name)
    if navicular:
        return f"NAVICULAR_{navicular.group(1).upper()}"
    numbered = re.fullmatch(rf"{_SIDE} (\w+) (rib|metacarpal bone|metatarsal bone)", name)
    if numbered and numbered.group(2) in ORDINALS:
        kind = {"rib": "RIB", "metacarpal bone": "METACARPAL", "metatarsal bone": "METATARSAL"}[numbered.group(3)]
        return f"{kind}_{ORDINALS.index(numbered.group(2)) + 1}_{numbered.group(1).upper()}"
    plain = re.fullmatch(rf"{_SIDE} (.+)", name)
    if plain and plain.group(2) in _PLAIN:
        return f"{_PLAIN[plain.group(2)]}_{plain.group(1).upper()}"
    return None


def _template_pattern(template: str) -> re.Pattern[str]:
    escaped = re.escape(template).replace(r"\{Side\}", "(Left|Right)").replace(r"\{side\}", "(left|right)")
    return re.compile(f"^{escaped}$")


_ANDREASSEN_PATTERNS = [(key, _template_pattern(template)) for key, template in ANDREASSEN_MUSCLES] + \
    [("adductor magnus", re.compile(r"^(Left|Right) adductor minimus$"))]


def andreassen_key_for(name_en: str) -> tuple[str, str] | None:
    """(Andreassen key, side) for a BodyParts3D muscle that Andreassen also has, else None."""
    for key, pattern in _ANDREASSEN_PATTERNS:
        match = pattern.match(name_en)
        if match:
            return key, match.group(1).lower()
    return None
