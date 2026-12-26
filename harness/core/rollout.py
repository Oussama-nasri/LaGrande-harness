"""Who sees a change that sits behind a flag."""
import hashlib

#: The player who asked, then a growing share of everyone.
STAGES = (0, 10, 50, 100)


def bucket(player_id: str, flag: str) -> int:
    """0 to 99, always the same for one player and flag."""
    return int(hashlib.sha256(f"{flag}:{player_id}".encode()).hexdigest()[:8], 16) % 100


def requester_tag(player_id: str, flag: str) -> str:
    """flags.json is public, so it names the requester only by this hash."""
    return hashlib.sha256(f"requester:{flag}:{player_id}".encode()).hexdigest()[:24]


def sees(player_id: str, flag: str, entry: dict | None) -> bool:
    if not entry:
        return False
    return entry["requester"] == requester_tag(player_id, flag) or bucket(player_id, flag) < entry["percent"]
