"""The kiosk's swipe vote: when a stream of frames has seen one product long enough to charge it.

One rule, used by the recognition API (backend/app/main.py, one Swipe per kiosk stream) and the retrain
gate (gate.py, one per clip), so the gate scores swipes exactly as the kiosk charges them.
Pure Python, no dependencies: the capture API image ships it next to store.py.
"""

from collections import Counter

# Each frame's top box adds its confidence to its product; the first product to reach VOTE_TO_ADD is
# charged. A higher vote demands more sustained, confident agreement, so a fleeting false positive
# doesn't ring up. 2.0 at 15 fps: 64/70 swipe clips right, 5 wrong, 1 rescan on model 20261205T060333Z;
# 2.5 and 3.0 trade rescans for no fewer wrong charges (plan, 2026-12-09).
VOTE_TO_ADD = 2.0
# Time-based, not frame-count-based, so re-arming does not speed up with the frame rate and a brief
# detection dropout cannot charge the same item twice.
REARM_EMPTY_MS = 450


class Swipe:
    """One camera stream's vote. Push each frame's top detection in time order."""

    def __init__(self) -> None:
        self.votes: Counter[str] = Counter()
        self.empty_since: float | None = None
        self.charged = False  # charged this swipe; nothing more until the item leaves the frame

    def push(self, ms: float, top: tuple[str, float] | None) -> str | None:
        """Add one frame (capture time in ms, (sku, confidence) of its top box or None). Returns the SKU to charge."""
        if top is None:
            if self.empty_since is None:
                self.empty_since = ms
            if ms - self.empty_since >= REARM_EMPTY_MS:  # the item has left the frame
                self.votes.clear()
                self.charged = False
            return None
        self.empty_since = None
        if self.charged:
            return None
        sku, conf = top
        self.votes[sku] += conf
        if self.votes[sku] >= VOTE_TO_ADD:  # only the product just voted for can newly cross
            self.charged = True
            self.votes.clear()
            return sku
        return None
