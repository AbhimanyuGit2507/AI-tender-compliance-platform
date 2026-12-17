import pytest

from app.services import memory


def test_rss_is_a_plausible_number_of_megabytes():
    assert 20 < memory.rss_mb() < 20_000


def test_release_never_raises_and_reports_rss():
    assert memory.release() > 0
