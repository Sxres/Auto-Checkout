"""The shared kiosk vote (ml/scripts/swipe.py): one charge per swipe, re-armed once the frame is empty."""

from swipe import REARM_EMPTY_MS, Swipe


def test_one_charge_per_swipe_then_rearm_after_empty():
    s = Swipe()
    assert [s.push(t, ("A", 0.9)) for t in (0, 67, 134)] == [None, None, "A"]
    assert s.push(201, ("A", 0.9)) is None  # still in view: no double charge
    assert s.push(268, None) is None
    assert s.push(268 + REARM_EMPTY_MS - 1, None) is None
    assert s.push(268 + REARM_EMPTY_MS + 50, ("A", 0.9)) is None  # dropout too short: still charged
    s.push(1000, None)
    s.push(1000 + REARM_EMPTY_MS, None)
    assert [s.push(t, ("A", 1.0)) for t in (1500, 1567, 1634)] == [
        None,
        None,
        "A",
    ]  # next swipe charges again


def test_leader_needs_its_own_votes():
    s = Swipe()
    assert s.push(0, ("A", 0.9)) is None
    assert s.push(67, ("B", 0.9)) is None
    assert s.push(134, ("B", 0.9)) is None
    assert s.push(201, ("A", 0.9)) is None
    assert s.push(268, ("B", 0.8)) == "B"  # B reaches 2.6 first
