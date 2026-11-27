"""Pure-Python tests (no Django needed): path-traversal guard, scoring, masking."""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "elimu"))

from masking import mask_dob, mask_name, mask_phone, mask_sha256, mask_upi  # noqa: E402
from scoring import compute_points, is_late  # noqa: E402
from securepaths import UnsafePath, resolve_under  # noqa: E402


def test_resolve_under_allows_normal_file(tmp_path):
    (tmp_path / "a").mkdir()
    f = tmp_path / "a" / "x.pdf"
    f.write_bytes(b"%PDF-")
    assert resolve_under(tmp_path, "a/x.pdf") == f.resolve()


@pytest.mark.parametrize("bad", ["../etc/passwd", "a/../../etc/passwd", "/etc/passwd", "", "a\x00b", "\\windows"])
def test_resolve_under_blocks_escapes(tmp_path, bad):
    with pytest.raises(UnsafePath):
        resolve_under(tmp_path, bad)


def test_resolve_under_blocks_symlink_escape(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("x")
    root = tmp_path / "root"
    root.mkdir()
    os.symlink(outside, root / "link")
    with pytest.raises(UnsafePath):
        resolve_under(root, "link/secret.txt")


def test_root_itself_is_rejected(tmp_path):
    with pytest.raises(UnsafePath):
        resolve_under(tmp_path, ".")


def test_wrong_answer_scores_zero():
    assert compute_points(1.0, 20, False) == 0


def test_fast_correct_answer_scores_high_and_slow_floors_at_500():
    assert compute_points(1.0, 20, True) == 965
    assert compute_points(19.0, 20, True) == 500


def test_late_answer_scores_zero():
    assert is_late(21.0, 20) and compute_points(21.0, 20, True) == 0
    assert not is_late(20.5, 20)


def test_zero_elapsed_is_clamped():
    assert compute_points(0.0, 20, True) == 996


def test_masks():
    assert mask_phone("+254712345678") == "+2547•••••678"
    assert mask_upi("UPI-QUEUED-415") == "UP" + "•" * 10 + "15"
    assert mask_dob(dt.date(2014, 5, 9)) == "2014-••-••"
    assert mask_sha256("a" * 64) == "aaaaaaaa…"
    assert mask_name("Wanjiru Njeri Kamau") == "Wanjiru K."
    assert mask_name("") == "Player"
