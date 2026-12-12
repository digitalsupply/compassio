"""Scale catalogue helpers.

The database stores scales in insertion order (sorted by JSON filename), which is
not a useful order for users. This module defines the presentation order used by
the student scale list, the administrator scale page and the teacher dropdowns.
"""

PREFERRED_ORDER = {
    "mht": 0,
    "mssmhs": 1,
    "sdq": 2,
    "dass21": 3,
    "phq9": 4,
    "gad7": 5,
    "teacher_ref": 6,
}


def scale_order(scale_id: str) -> tuple[int, str]:
    return (PREFERRED_ORDER.get(scale_id, 99), scale_id)
