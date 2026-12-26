"""The life of a request: its states, and the only moves allowed between them."""
from enum import StrEnum


class State(StrEnum):
    RECEIVED = "received"
    TRIAGED = "triaged"
    AWAITING_SPEC_APPROVAL = "awaiting_spec_approval"
    BUILDING = "building"
    GATING = "gating"
    AWAITING_RELEASE = "awaiting_release"
    MERGED_DARK = "merged_dark"
    CANARY = "canary"
    RELEASED = "released"
    ANNOUNCED = "announced"
    # Other ways a request can end.
    REJECTED = "rejected"
    DUPLICATE = "duplicate"
    NEEDS_HUMAN = "needs_human"
    BUILD_FAILED = "build_failed"
    EXPIRED = "expired"
    ROLLED_BACK = "rolled_back"
    KILLED = "killed"


S = State
_NEXT = {
    S.RECEIVED: {S.TRIAGED, S.REJECTED, S.DUPLICATE},
    S.TRIAGED: {S.AWAITING_SPEC_APPROVAL},
    S.AWAITING_SPEC_APPROVAL: {S.AWAITING_SPEC_APPROVAL, S.BUILDING, S.REJECTED, S.EXPIRED},
    S.BUILDING: {S.GATING, S.BUILDING, S.BUILD_FAILED},
    S.GATING: {S.AWAITING_RELEASE, S.BUILDING, S.BUILD_FAILED},
    S.AWAITING_RELEASE: {S.MERGED_DARK, S.REJECTED, S.EXPIRED},
    S.MERGED_DARK: {S.CANARY},
    S.CANARY: {S.CANARY, S.RELEASED, S.ROLLED_BACK},
    S.RELEASED: {S.RELEASED, S.ANNOUNCED},
}
FINAL = frozenset(set(State) - set(_NEXT))


def allowed(old: State, new: State) -> bool:
    """Any unfinished request may also be stopped, or handed to a person."""
    if old in FINAL:
        return False
    return new in _NEXT[old] or new in (S.KILLED, S.NEEDS_HUMAN)
