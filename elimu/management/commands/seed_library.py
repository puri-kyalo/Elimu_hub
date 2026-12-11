"""Stock the Elimu Library Store with SAMPLE resources so the shop can be tried end to end.
Each sample has a tiny placeholder PDF. Run:  python manage.py seed_library
Take them off sale before going live:        python manage.py seed_library --remove
Buyers who already unlocked a sample keep it (entitlements are never deleted)."""
import hashlib
import uuid

from django.core.management.base import BaseCommand
from django.db import transaction

from elimu.admin import LIBRARY_ROOT
from elimu.models import Resource

# (code, title, category, grade, subject, pages, price)
SAMPLES = [
    ("SAMPLE-PP1-SOW-ENG", "PP1 Language Activities Scheme of Work, Term 1", "Schemes of Work", "PP1", "English", 6, 150),
    ("SAMPLE-G3-HWB-MATH", "Grade 3 Mathematics Homework Booklet, Term 2", "Homework Booklets", "Grade 3", "Mathematics", 12, 60),
    ("SAMPLE-G4-SOW-KIS", "Grade 4 Kiswahili Scheme of Work, Term 1", "Schemes of Work", "Grade 4", "Kiswahili", 8, 150),
    ("SAMPLE-G5-HWB-SCI", "Grade 5 Science and Technology Homework Booklet", "Homework Booklets", "Grade 5", "Integrated Science", 14, 80),
    ("SAMPLE-G6-EXAM-MATH", "Grade 6 Mathematics End of Term Exam Pack", "Primary Exams and Assessments", "Grade 6", "Mathematics", 10, 100),
    ("SAMPLE-G7-CD-ENG", "Grade 7 English CBC Curriculum Design", "CBC Curriculum Designs", "Grade 7", "English", 40, 200),
    ("SAMPLE-G8-SOW-MATH", "Grade 8 Mathematics Scheme of Work, Term 1", "Schemes of Work", "Grade 8", "Mathematics", 9, 150),
    ("SAMPLE-G8-JSS-SST", "Grade 8 Social Studies JSS Assessment Pack", "JSS Assessments and Exams", "Grade 8", "Social Studies", 16, 120),
    ("SAMPLE-G9-HWB-AGN", "Grade 9 Agriculture and Nutrition Homework Booklet", "Homework Booklets", "Grade 9", "Agriculture & Nutrition", 11, 80),
    ("SAMPLE-G9-JSS-SCI", "Grade 9 Integrated Science End of Term Exams", "JSS Assessments and Exams", "Grade 9", "Integrated Science", 18, 120),
    ("SAMPLE-G10-NOTES-MATH", "Grade 10 Mathematics Senior School Notes", "Senior School Notes", "Grade 10", "Mathematics", 60, 250),
    ("SAMPLE-G10-SOW-SCI", "Grade 10 STEM Integrated Science Scheme of Work", "Schemes of Work", "Grade 10", "Integrated Science", 10, 180),
    ("SAMPLE-G10-SET-ENG", "Grade 10 Set Book Study Guide (English)", "Novels & Set Books", "Grade 10", "English", 30, 150),
    ("SAMPLE-KPSEA-MATH-P", "KPSEA Mathematics Past Paper (Grade 6)", "KNEC Past Paper", "Grade 6", "Mathematics", 12, 50),
    ("SAMPLE-KPSEA-MATH-MS", "KPSEA Mathematics Marking Scheme (Grade 6)", "KNEC Past Paper", "Grade 6", "Mathematics", 8, 80),
    ("SAMPLE-KJSEA-ENG-P", "KJSEA English Past Paper (Grade 9)", "KNEC Past Paper", "Grade 9", "English", 14, 60),
    ("SAMPLE-KJSEA-SCI-BUNDLE", "KJSEA Integrated Science Past Papers, 5-year bundle (Grade 9)", "KNEC Past Paper", "Grade 9", "Integrated Science", 70, 250),
    ("SAMPLE-G12-KNEC-KIS", "Grade 12 Kiswahili KNEC Past Paper Collection", "KNEC Past Paper", "Grade 12", "Kiswahili", 24, 200),
]


def tiny_pdf(title: str) -> bytes:
    """A valid one-page PDF that says it is a sample."""
    safe = "".join(c for c in title if c.isalnum() or c in " .,-")[:70]
    text = f"BT /F1 16 Tf 60 740 Td (SAMPLE - {safe}) Tj 0 -30 Td (Placeholder file for testing the Elimu Library Store.) Tj ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


class Command(BaseCommand):
    help = "Add (or with --remove, take off sale) sample Elimu Library resources for testing."

    def add_arguments(self, parser):
        parser.add_argument("--remove", action="store_true", help="Take the sample resources off sale.")

    def handle(self, *args, **opts):
        if opts["remove"]:
            n = Resource.objects.filter(code__startswith="SAMPLE-", is_active=True).update(is_active=False)
            self.stdout.write(self.style.SUCCESS(f"{n} sample resources taken off sale."))
            return
        LIBRARY_ROOT.mkdir(parents=True, exist_ok=True)
        added = revived = 0
        with transaction.atomic():
            for code, title, cat, grade, subject, pages, price in SAMPLES:
                existing = Resource.objects.filter(code=code).first()
                if existing:
                    if not existing.is_active:
                        existing.is_active = True
                        existing.save(update_fields=["is_active"])
                        revived += 1
                    continue
                data = tiny_pdf(title)
                rel = f"{uuid.uuid4().hex}.pdf"
                (LIBRARY_ROOT / rel).write_bytes(data)
                Resource.objects.create(
                    code=code, title=title, category=cat, grade=grade, subject=subject, pages=pages, price_kes=price,
                    excerpt=f"Free preview: the first page of {title}. This is a sample resource for testing the shop.",
                    file_path=rel, file_sha256=hashlib.sha256(data).hexdigest(), is_active=True)
                added += 1
        self.stdout.write(self.style.SUCCESS(f"Sample resources: {added} added, {revived} put back on sale. Open the store to see them."))
        self.stdout.write("Before going live, run:  python manage.py seed_library --remove")