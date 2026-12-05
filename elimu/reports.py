"""Term report: each learner's weighted score per subject, an overall score, a CBC level and a class position.

Subject score: if the subject has weighted assessments this term, the learner's percentages are combined by weight
(CAT 20%, End-term 60% ...). If the learner missed one, the weights of the ones they sat are used, and the row is
marked incomplete. With no weighted assessments the subject score is a plain average. Overall is the mean of the
subject scores. Ties share a position.
"""
from collections import defaultdict
from decimal import Decimal

from .grading import cbc_level
from .models import Assessment, LearnerProfile, Mark


def _one(value, grade):
    lv = cbc_level(value, 100, grade)
    return {"percent": round(float(value), 1), "level": lv["level"]}


def term_report(tenant_id, grade, stream, term, year):
    learners = list(LearnerProfile.objects.filter(tenant_id=tenant_id, grade=grade, stream=stream).order_by("full_name"))
    assessments = {a.id: a for a in Assessment.objects.filter(tenant_id=tenant_id, grade=grade, term=term, year=year).select_related("subject")}
    weight_total = defaultdict(int)             # subject -> sum of weights set for the term
    for a in assessments.values():
        weight_total[a.subject.name] += a.weight
    subjects = sorted({a.subject.name for a in assessments.values()})

    got = defaultdict(lambda: defaultdict(list))  # learner -> subject -> [(pct, weight)]
    for lid, aid, score in Mark.objects.filter(tenant_id=tenant_id, assessment_id__in=list(assessments),
                                               learner_id__in=[l.id for l in learners]).values_list("learner_id", "assessment_id", "score"):
        a = assessments[aid]
        got[lid][a.subject.name].append((Decimal(score) * 100 / Decimal(a.out_of), a.weight))

    rows = []
    for l in learners:
        scores, totals = {}, []
        for sub in subjects:
            items = got[l.id].get(sub)
            if not items:
                continue
            weighted = [(p, w) for p, w in items if w > 0]
            if weighted:
                sat = sum(w for _, w in weighted)
                value = sum(p * w for p, w in weighted) / Decimal(sat)
                scores[sub] = {**_one(value, grade), "basis": "weighted", "complete": sat == weight_total[sub]}
            else:
                value = sum(p for p, _ in items) / Decimal(len(items))
                scores[sub] = {**_one(value, grade), "basis": "average", "complete": True}
            totals.append(value)
        overall = _one(sum(totals) / Decimal(len(totals)), grade) if totals else None
        rows.append({"learner_id": str(l.id), "admission_number": l.admission_number, "full_name": l.full_name,
                     "scores": scores, "overall": overall, "subjects_count": len(totals), "position": None})
    ranked = sorted((r for r in rows if r["overall"]), key=lambda r: -r["overall"]["percent"])
    pos = 0
    for i, r in enumerate(ranked):
        if i == 0 or r["overall"]["percent"] != ranked[i - 1]["overall"]["percent"]:
            pos = i + 1
        r["position"] = pos
    return {"grade": grade, "stream": stream, "term": term, "year": year, "subjects": subjects, "rows": rows, "class_size": len(rows)}