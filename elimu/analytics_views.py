"""e-Analytics: real numbers from marks, attendance and library purchases. Every number is limited to the caller's school,
and a TEACHER sees only the subjects and classes assigned to them."""
import datetime as dt
from collections import defaultdict

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import GRADE_ORDER, STREAM_RE, IsTeachingStaff, R
from .fee_views import SPONSORED, charges_for, paid_for
from .grading import COMPETENCIES, RATING_POINTS, band4
from .models import LearnerProfile, AttendanceRecord, ClassAssignment, CompetencyRating, GradeLevel, Mark, Resource, ResourceEntitlement, SubjectAssignment

KIND_ORDER = {"CAT": 0, "MIDTERM": 1, "SBA": 2, "ENDTERM": 3, "OTHER": 4}
KIND_LABEL = {"CAT": "CAT", "MIDTERM": "Mid-term", "SBA": "SBA", "ENDTERM": "End-term", "OTHER": ""}
STORE_GROUPS = [("PP1–G3", {"PP1", "PP2", "Grade 1", "Grade 2", "Grade 3"}), ("G4–G6", {"Grade 4", "Grade 5", "Grade 6"}),
                ("G7–G9", {"Grade 7", "Grade 8", "Grade 9"}), ("G10–G12", {"Grade 10", "Grade 11", "Grade 12"})]
ATTENDANCE_DAYS = 30
GENDER_MIN_LEARNERS = 3   # a boys/girls figure for fewer learners than this is hidden, so one child can never be picked out


def _mean(values):
    values = list(values)
    return round(sum(values) / len(values), 1) if values else None


def _rate(counts):
    attended = counts.get("PRESENT", 0) + counts.get("LATE", 0)
    total = attended + counts.get("ABSENT", 0)  # Excused days are left out of the rate
    return round(attended * 100 / total, 1) if total else None


class AnalyticsOverviewView(APIView):
    permission_classes = [IsTeachingStaff]
    throttle_scope = "analytics"

    def get(self, request):
        m = request.active_membership
        q = request.query_params
        today = timezone.localdate()
        try:
            term, year = int(q.get("term", 3)), int(q.get("year", today.year))
        except ValueError:
            raise ValidationError({"detail": "Term and year must be numbers."})
        if term not in (1, 2, 3) or not (2000 <= year <= today.year + 1):
            raise ValidationError({"detail": "Unknown term or year."})
        scope = q.get("scope", "GRADE")
        grade = q.get("grade", "")
        stream = q.get("stream", "ALL")
        if scope not in ("GRADE", "SCHOOL") or (scope == "GRADE" and grade not in GradeLevel.values):
            raise ValidationError({"grade": "Choose a grade."})
        if stream != "ALL" and not STREAM_RE.match(stream):
            raise ValidationError({"stream": "Invalid stream."})

        # ---- who may see what
        marks_vis = Q(tenant_id=m.tenant_id)
        att_vis = Q(tenant_id=m.tenant_id)
        if m.role == R.TEACHER:
            marks_vis &= self._or([Q(assessment__subject_id=a.subject_id, assessment__grade=a.grade, learner__stream=a.stream)
                                   for a in SubjectAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user)])
            att_vis &= self._or([Q(learner__grade=c.grade, learner__stream=c.stream)
                                 for c in ClassAssignment.objects.filter(tenant_id=m.tenant_id, user=m.user)])
        scope_q = Q()
        att_scope = Q()
        if scope == "GRADE":
            scope_q &= Q(assessment__grade=grade)
            att_scope &= Q(learner__grade=grade)
        if stream != "ALL":
            scope_q &= Q(learner__stream=stream)
            att_scope &= Q(learner__stream=stream)

        FIELDS = ("score", "assessment_id", "assessment__out_of", "assessment__subject__name", "assessment__grade",
                  "assessment__term", "assessment__year", "assessment__name", "assessment__kind", "assessment__weight",
                  "assessment__created_at", "learner_id", "learner__stream", "learner__gender")
        year_rows = [self._row(t) for t in Mark.objects.filter(marks_vis, assessment__year=year).values_list(*FIELDS)]
        term_rows = [r for r in year_rows if r["term"] == term]
        scoped_term = [r for r in term_rows if self._in_scope(r, scope, grade, stream)]
        scoped_year = [r for r in year_rows if self._in_scope(r, scope, grade, stream)]

        # 1. subject means per stream
        by = defaultdict(lambda: defaultdict(list))
        for r in scoped_term:
            by[r["stream"]][r["subject"]].append(r["pct"])
        subjects = sorted({s for st in by.values() for s in st})
        streams = {"subjects": subjects, "series": [{"stream": st, "values": [_mean(by[st].get(s, [])) for s in subjects]} for st in sorted(by)]}

        # 2. progression: one point per assessment across the year, oldest first
        per_assessment = {}
        for r in scoped_year:
            per_assessment.setdefault(r["aid"], {"label": f"T{r['term']} {r['name']}", "key": (r["term"], r["created"]), "vals": []})["vals"].append(r["pct"])
        points = sorted(per_assessment.values(), key=lambda p: p["key"])[-24:]
        progression = {"labels": [p["label"] for p in points], "values": [_mean(p["vals"]) for p in points]}

        # 9. girls and boys: mean attainment per subject in the chosen term, for the chosen class or grade
        g_sub = defaultdict(lambda: defaultdict(list))
        g_learners = defaultdict(set)
        for r in scoped_term:
            if r["gender"] in ("F", "M"):
                g_sub[r["gender"]][r["subject"]].append(r["pct"])
                g_learners[r["gender"]].add(r["lid"])
        g_subjects = sorted({s for gd in g_sub.values() for s in gd})
        series = []
        for code, name in (("F", "Girls"), ("M", "Boys")):
            n = len(g_learners[code])
            shown = n >= GENDER_MIN_LEARNERS
            allv = [v for vs in g_sub[code].values() for v in vs]
            series.append({"gender": name, "learners": n, "hidden": bool(n) and not shown,
                           "mean": _mean(allv) if shown else None,
                           "values": [_mean(g_sub[code].get(s, [])) if shown else None for s in g_subjects]})
        unrecorded = len({r["lid"] for r in scoped_term if r["gender"] not in ("F", "M")})
        # each learner's own average across everything in the selection, placed in a CBC level (EE/ME/AE/BE)
        per_learner = defaultdict(list)
        for r in scoped_term:
            if r["gender"] in ("F", "M"):
                per_learner[(r["gender"], r["lid"])].append(r["pct"])
        lvl = {"F": defaultdict(int), "M": defaultdict(int)}
        for (code, _lid), vals in per_learner.items():
            lvl[code][band4(sum(vals) / len(vals))] += 1
        level_order = ["EE", "ME", "AE", "BE"]
        levels = []
        for code, name in (("F", "Girls"), ("M", "Boys")):
            n = len(g_learners[code])
            shown = n >= GENDER_MIN_LEARNERS
            levels.append({"gender": name, "learners": n, "hidden": bool(n) and not shown,
                           "percent": [round(lvl[code][b] * 100 / n, 1) if shown and n else None for b in level_order],
                           "counts": [lvl[code][b] if shown else None for b in level_order]})
        # girls against boys in every grade the caller may see (whole school for the principal and HOD)
        by_grade = defaultdict(lambda: {"F": [], "M": []})
        grade_learners = defaultdict(lambda: {"F": set(), "M": set()})
        for r in term_rows:
            if r["gender"] in ("F", "M") and (stream == "ALL" or r["stream"] == stream):
                by_grade[r["grade"]][r["gender"]].append(r["pct"])
                grade_learners[r["grade"]][r["gender"]].add(r["lid"])
        grades = []
        for gname in sorted(by_grade, key=lambda x: GRADE_ORDER.get(x, 99)):
            nf, nm = len(grade_learners[gname]["F"]), len(grade_learners[gname]["M"])
            gm = _mean(by_grade[gname]["F"]) if nf >= GENDER_MIN_LEARNERS else None
            bm = _mean(by_grade[gname]["M"]) if nm >= GENDER_MIN_LEARNERS else None
            grades.append({"grade": gname, "girls": gm, "boys": bm, "girls_n": nf, "boys_n": nm,
                           "gap": round(gm - bm, 1) if gm is not None and bm is not None else None})
        gender = {"subjects": g_subjects, "series": series, "unrecorded": unrecorded, "min_learners": GENDER_MIN_LEARNERS,
                  "levels": levels, "level_order": level_order, "grades": grades}

        # 4. assessment types in the chosen term (CAT 1, CAT 2, SBA, End-term ...)
        groups = {}
        for r in scoped_term:
            g = groups.setdefault(r["name"].strip().lower(), {"name": r["name"].strip(), "kind": r["kind"], "weights": [], "vals": []})
            g["vals"].append(r["pct"]); g["weights"].append(r["weight"])
        ordered = sorted(groups.values(), key=lambda g: (KIND_ORDER.get(g["kind"], 9), g["name"].lower()))[:8]
        kinds = {"labels": [g["name"] + (f" ({max(set(g['weights']), key=g['weights'].count)}%)" if any(g["weights"]) else "") for g in ordered],
                 "values": [_mean(g["vals"]) for g in ordered]}

        # 8. heatmap: every grade by subject (whole school, chosen term)
        hm = defaultdict(lambda: defaultdict(list))
        for r in term_rows:
            hm[r["grade"]][r["subject"]].append(r["pct"])
        hm_subjects = sorted({s for g in hm.values() for s in g})
        heatmap = {"subjects": hm_subjects,
                   "grades": [{"grade": g, "values": {s: _mean(hm[g].get(s, [])) for s in hm_subjects}}
                              for g in sorted(hm, key=lambda x: GRADE_ORDER.get(x, 99))]}

        # attendance: rate for the last 30 days, and per-learner year-to-date for the scatter
        att_qs = AttendanceRecord.objects.filter(att_vis, att_scope)
        recent = defaultdict(int)
        for st, n in self._count(att_qs.filter(date__gte=today - dt.timedelta(days=ATTENDANCE_DAYS))):
            recent[st] += n
        per_learner = defaultdict(lambda: defaultdict(int))
        for lid, st in att_qs.filter(date__year=year).values_list("learner_id", "status"):
            per_learner[lid][st] += 1
        l_marks = defaultdict(list)
        for r in scoped_year:
            l_marks[r["lid"]].append(r["pct"])
        scatter = [{"x": _rate(per_learner[lid]), "y": _mean(vals)} for lid, vals in l_marks.items()
                   if lid in per_learner and _rate(per_learner[lid]) is not None][:500]

        # 3. competencies: mean rating (1 = BE ... 4 = EE) per competency, from the class teachers' ratings this term
        comp_qs = CompetencyRating.objects.filter(att_vis, att_scope, term=term, year=year)
        pts = defaultdict(list)
        for comp, level in comp_qs.values_list("competency", "level"):
            pts[comp].append(RATING_POINTS[level])
        competencies = None
        if pts:
            competencies = {"labels": [n for _, n in COMPETENCIES],
                            "values": [round(sum(pts[c]) / len(pts[c]), 2) if pts.get(c) else None for c, _ in COMPETENCIES],
                            "ratings": sum(len(v) for v in pts.values())}

        # 6. fee collection (principal only): collected by source against what was charged, for the chosen class or grade and term
        fees = None
        if m.role == R.PRINCIPAL:
            lq = LearnerProfile.objects.filter(tenant_id=m.tenant_id)
            if scope == "GRADE":
                lq = lq.filter(grade=grade)
            if stream != "ALL":
                lq = lq.filter(stream=stream)
            fl = list(lq)
            charged = charges_for(m.tenant_id, fl, term, year)
            paid = paid_for(m.tenant_id, [l.id for l in fl], term, year)
            total_charged = sum(charged.values())
            by_src = defaultdict(float)
            for per in paid.values():
                for src_name, amt in per.items():
                    by_src["SPONSOR" if src_name in SPONSORED else ("MPESA" if src_name == "MPESA" else "OTHER")] += float(amt)
            collected = sum(by_src.values())
            if total_charged:
                fees = {"labels": ["M-Pesa", "Bank / cash", "Bursary / CDF", "Outstanding"],
                        "values": [by_src["MPESA"], by_src["OTHER"], by_src["SPONSOR"], max(float(total_charged) - collected, 0)],
                        "charged": float(total_charged), "collected_pct": round(collected * 100 / float(total_charged), 1)}

        # 7. library purchases by school members (principal and HOD only)
        store = None
        if m.role in (R.PRINCIPAL, R.HOD):
            codes = list(ResourceEntitlement.objects.filter(
                user__tenantmembership__tenant_id=m.tenant_id, user__tenantmembership__is_active=True).values_list("resource_code", flat=True))
            res = {r.code: r for r in Resource.objects.filter(code__in=set(codes))}
            totals = defaultdict(float)
            for c in codes:
                r = res.get(c)
                if r:
                    totals[next((n for n, gs in STORE_GROUPS if r.grade in gs), "Other")] += float(r.price_kes)
            store = {"labels": [n for n, _ in STORE_GROUPS] + (["Other"] if totals.get("Other") else []),
                     "values": [totals.get(n, 0) for n, _ in STORE_GROUPS] + ([totals["Other"]] if totals.get("Other") else []),
                     "unlocks": len(codes), "kes": sum(totals.values())}

        all_pct = [r["pct"] for r in scoped_term]
        mean = _mean(all_pct)
        return Response({
            "term": term, "year": year, "scope": scope, "grade": grade, "stream": stream, "role": m.role,
            "kpi": {"mean": mean, "level": band4(mean) if mean is not None else "", "marks": len(all_pct),
                    "attendance": _rate(recent)},
            "streams": streams, "progression": progression, "competencies": competencies, "kinds": kinds,
            "scatter": scatter, "fees": fees, "store": store, "heatmap": heatmap, "gender": gender,
        })

    @staticmethod
    def _or(parts):
        """OR the conditions together; with none at all (a teacher with no assignments) match nothing."""
        if not parts:
            return Q(pk__in=[])
        out = parts[0]
        for p in parts[1:]:
            out |= p
        return out

    @staticmethod
    def _count(qs):
        counts = defaultdict(int)
        for st in qs.values_list("status", flat=True):
            counts[st] += 1
        return counts.items()

    @staticmethod
    def _row(t):
        score, aid, out_of, subject, grade, term, _year, name, kind, weight, created, lid, stream, gender = t
        return {"pct": float(score) * 100 / out_of, "aid": aid, "subject": subject, "grade": grade, "term": term, "name": name,
                "kind": kind, "weight": weight, "created": created, "lid": lid, "stream": stream, "gender": gender}

    @staticmethod
    def _in_scope(r, scope, grade, stream):
        return (scope == "SCHOOL" or r["grade"] == grade) and (stream == "ALL" or r["stream"] == stream)