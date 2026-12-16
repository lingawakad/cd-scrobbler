"""Reading track lengths from the disc's table of contents."""

from musicbrainz import _parse_toc

SECTORS_PER_SECOND = 75


def test_track_lengths_follow_offsets():
    # first track, last track, leadout, then each track's start offset (sectors)
    toc = "1 3 30150 150 7650 18900"
    count, lengths = _parse_toc(toc)
    assert count == 3
    # 7500, 11250 and 11250 sectors at 75 per second
    assert lengths == [100_000, 150_000, 150_000]


def test_lengths_add_up_to_the_whole_disc():
    toc = "1 4 228000 150 23812 61300 109875"
    count, lengths = _parse_toc(toc)
    disc_ms = (228000 - 150) * 1000 / SECTORS_PER_SECOND
    assert count == 4
    assert all(n > 0 for n in lengths)
    # each length is rounded down, so the total can only fall short, by <1 ms a track
    assert disc_ms - count < sum(lengths) <= disc_ms


def test_single_track_disc():
    count, lengths = _parse_toc("1 1 45150 150")
    assert count == 1
    assert lengths == [600_000]
