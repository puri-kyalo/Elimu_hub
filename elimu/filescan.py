"""Pure heuristic: reject PDFs that carry active content. ClamAV is the real malware scanner; this is a cheap extra wall."""
import re

ACTIVE_PDF_RE = re.compile(
    rb"/(JavaScript|JS|Launch|EmbeddedFile|OpenAction|AA|RichMedia|XFA|SubmitForm|ImportData)(?![A-Za-z0-9])"
)


def has_active_pdf_content(data: bytes) -> bool:
    return bool(ACTIVE_PDF_RE.search(data))
