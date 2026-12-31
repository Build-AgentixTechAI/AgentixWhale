"""CVSS v3 base scores against published values (FIRST calculator / NVD)."""

from __future__ import annotations

import pytest

import cvss


@pytest.mark.parametrize("vector, score", [
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 9.8),   # RUSTSEC-2021-0003, smallvec
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:C/C:L/I:L/A:N", 6.1),   # scope changed, the classic XSS vector
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H", 10.0),  # scope changed, capped at 10
    ("CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", 8.8),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H", 7.5),
    ("CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N", 5.9),
    ("CVSS:3.1/AV:L/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N", 1.8),   # low
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:N", 0.0),   # no impact
    ("CVSS:3.0/AV:L/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", 7.8),   # v3.0 vector
])
def test_known_scores(vector, score):
    assert cvss.base_score(vector) == score


def test_temporal_metrics_do_not_change_the_base_score():
    assert cvss.base_score("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H/E:U/RL:O/RC:C") == 9.8


def test_roundup_follows_appendix_a():
    assert cvss.roundup(4.02, "3.1") == 4.1
    assert cvss.roundup(4.0, "3.1") == 4.0
    assert cvss.roundup(4.000000000000001, "3.1") == 4.0
    assert cvss.roundup(4.02, "3.0") == 4.1


@pytest.mark.parametrize("vector", [
    "CVSS:2.0/AV:N/AC:L/Au:N/C:P/I:P/A:P",
    "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N",
    "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H",          # A missing
    "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H/A:L",  # A twice
    "CVSS:3.1/AV:X/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",      # unknown value
    "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H/ZZ:1", # unknown metric
    "AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",               # no prefix
    "",
])
def test_unreadable_vectors_raise(vector):
    with pytest.raises(cvss.CvssError):
        cvss.base_score(vector)
