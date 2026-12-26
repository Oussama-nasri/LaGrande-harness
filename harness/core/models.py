"""The data that moves through the harness."""
from dataclasses import dataclass, field

from .states import State


@dataclass(frozen=True)
class Feedback:
    """What a player sent. `text` is untrusted, and is never put in a trace."""
    message_id: str
    player_id: str
    text: str


@dataclass(frozen=True)
class Request:
    id: str
    state: State
    version: int
    created: float
    updated: float
    data: dict = field(default_factory=dict)
    #: Finished, and the owner has been told.
    closed: bool = False


@dataclass(frozen=True)
class Event:
    """One line of a request's trace."""
    request_id: str
    at: float
    kind: str  # state, step, decision, refused, error
    name: str
    detail: dict = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_micro: int = 0  # millionths of a dollar


@dataclass(frozen=True)
class Code:
    """What a button on the owner's phone stands for. Works once."""
    code: str
    request_id: str
    action: str
    version: int  # of the request when it was asked: any later change voids the button
    spec_hash: str


@dataclass(frozen=True)
class Press:
    """A button press, as the messaging platform reports it."""
    code: str
    user_id: str
    chat_id: str


@dataclass(frozen=True)
class Message:
    title: str
    body: str
    buttons: tuple[tuple[str, str], ...] = ()  # (label, code)
    link: str = ""


@dataclass(frozen=True)
class BuildOrder:
    """All the builder ever receives. There is no field for the feedback."""
    request_id: str
    attempt: int
    spec_text: str
    spec_hash: str
