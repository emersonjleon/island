"""Game time in integer milliseconds. Each game has its own clock that starts at the
game's current time, so time the host was down counts as a pause.

A clock can be frozen (the creator's pause, stage 3): game time then stands still while
wall time (``wall_ms``) keeps going, so the host can still end a pause after its limit."""
import time


class MonotonicClock:
    def __init__(self, start_ms: int = 0):
        self._offset = start_ms
        self._t0 = time.monotonic_ns()
        self._frozen: int | None = None

    def wall_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000

    def now(self) -> int:
        if self._frozen is not None:
            return self._frozen
        return self._offset + (time.monotonic_ns() - self._t0) // 1_000_000

    @property
    def frozen(self) -> bool:
        return self._frozen is not None

    def freeze(self, at: int | None = None) -> None:
        """Stop game time at ``at`` (default: now)."""
        self._frozen = self.now() if at is None else at

    def unfreeze(self) -> None:
        if self._frozen is None:
            return
        self._offset, self._t0, self._frozen = self._frozen, time.monotonic_ns(), None


class ManualClock:
    """Tests: time moves only when told to."""

    def __init__(self, start_ms: int = 0):
        self.ms = start_ms
        self.wall = 0
        self.frozen = False

    def now(self) -> int:
        return self.ms

    def wall_ms(self) -> int:
        return self.wall

    def freeze(self, at: int | None = None) -> None:
        self.frozen = True
        if at is not None:
            self.ms = at

    def unfreeze(self) -> None:
        self.frozen = False

    def advance(self, ms: int) -> None:
        self.wall += ms
        if not self.frozen:
            self.ms += ms
