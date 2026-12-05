"""Turns a mark into a percentage and a CBC performance level. Pure Python, so it is easy to test and to change.

IMPORTANT: the cut-offs below follow the commonly used KNEC bands. Confirm them against your school's or KNEC's
current guidance and edit the two tables here if they differ; nothing else needs to change.
"""
from decimal import ROUND_HALF_UP, Decimal

# Grade 7 to Grade 12: eight sub-levels (lowest percentage, level, points)
EIGHT_LEVEL = [(90, "EE1", 8), (75, "EE2", 7), (58, "ME1", 6), (41, "ME2", 5),
               (31, "AE1", 4), (21, "AE2", 3), (11, "BE1", 2), (0, "BE2", 1)]
# PP1 to Grade 6: four levels
FOUR_LEVEL = [(75, "EE", 4), (41, "ME", 3), (21, "AE", 2), (0, "BE", 1)]
NAMES = {"EE": "Exceeds expectations", "ME": "Meets expectations", "AE": "Approaches expectations", "BE": "Below expectations"}
EIGHT_LEVEL_GRADES = {"Grade 7", "Grade 8", "Grade 9", "Grade 10", "Grade 11", "Grade 12"}


def percent(score, out_of) -> int:
    """Whole-number percentage, rounded half up (so 89.5% counts as 90%)."""
    if not out_of or out_of <= 0:
        raise ValueError("out_of must be positive")
    return int((Decimal(str(score)) * 100 / Decimal(out_of)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def cbc_level(score, out_of, grade) -> dict:
    pct = percent(score, out_of)
    table = EIGHT_LEVEL if grade in EIGHT_LEVEL_GRADES else FOUR_LEVEL
    for floor, level, points in table:
        if pct >= floor:
            return {"percent": pct, "level": level, "points": points, "meaning": NAMES[level[:2]]}
    return {"percent": pct, "level": table[-1][1], "points": table[-1][2], "meaning": NAMES[table[-1][1][:2]]}


def band4(pct) -> str:
    """EE / ME / AE / BE for any percentage; used by the analytics heatmap and the headline mean."""
    for floor, level, _ in FOUR_LEVEL:
        if pct >= floor:
            return level
    return FOUR_LEVEL[-1][1]


# ---- core competencies (rated by the class teacher once a term, using the four CBC levels)
COMPETENCIES = [("CRITICAL", "Critical Thinking"), ("COMMUNICATION", "Communication"), ("DIGITAL", "Digital Literacy"),
                ("CREATIVITY", "Creativity"), ("CITIZENSHIP", "Citizenship"), ("SELF_EFFICACY", "Self-Efficacy")]
COMPETENCY_CODES = [c for c, _ in COMPETENCIES]
RATING_POINTS = {"EE": 4, "ME": 3, "AE": 2, "BE": 1}