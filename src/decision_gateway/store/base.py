"""Where the gateway records what happened: observations and requests, append-only.

    observations  every response received: what was sent, where, the response as received,
                  who answered (the model and provider it reports), when, and the cost.
                  Responses that a model's requirements did not accept are kept too.
    requests      every request made through the gateway: when, with which labels, to which
                  model name; which observation answered it,
                  whether it came from the store (a hit), and whether it was accepted.

Nothing is updated or deleted. Stored answers are found by key (key.py) and then filtered by
the requirements of the model name asking (constraints.py). decisions() reads the answers back,
for example all answers of one model to requests with a given label.

Store is the interface; sqlite.py has the implementation for now.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from decision_gateway import systemone

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from datetime import datetime


@dataclass(frozen=True)
class Observation:
    """A response received for a request."""

    id: str
    key: str
    endpoint: str
    request: dict[str, Any]  # the body as sent
    response: dict[str, Any]  # the body as received
    asked_at: datetime  # UTC
    cost: float | None = None

    @property
    def served_model(self) -> str | None:
        """The model the response says answered (System One's `model`)."""
        model = self.response.get("model")
        return model if isinstance(model, str) else None

    @property
    def provider(self) -> str | None:
        """The provider the response names (OpenRouter's `provider`), if any."""
        provider = self.response.get("provider")
        return provider if isinstance(provider, str) else None


@dataclass(frozen=True)
class RequestEvent:
    """A request made through the gateway, and how it was answered."""

    id: str
    at: datetime  # UTC
    model: str  # the name in models.toml
    key: str
    labels: dict[str, Any] = field(default_factory=dict)
    observation: str | None = None  # the observation that answered, if any
    hit: bool = False  # answered from the store, without a call
    accepted: bool = False  # the observation met the model's requirements
    reason: str | None = None  # why not, if not accepted


@dataclass(frozen=True)
class Decision:
    """One answer from the store, together with the request it answered and that request's labels."""

    model: str  # the name in models.toml
    labels: dict[str, Any]
    request: dict[str, Any]  # the body as sent
    response: dict[str, Any]  # the body as received
    asked_at: datetime  # when the answer arrived, in UTC
    cost: float | None
    observation: str  # the observation's id

    @property
    def served_model(self) -> str | None:
        """The model the response says answered."""
        model = self.response.get("model")
        return model if isinstance(model, str) else None

    @property
    def provider(self) -> str | None:
        """The provider the response names, if any."""
        provider = self.response.get("provider")
        return provider if isinstance(provider, str) else None

    @property
    def refused(self) -> list[str]:
        """The names of the questions the model declined to answer."""
        return systemone.refused(self.response)


class Store(Protocol):
    def append_observation(self, observation: Observation) -> None: ...

    def append_request(self, event: RequestEvent) -> None: ...

    def observations(self, key: str) -> list[Observation]:
        """The observations for a key, oldest first."""
        ...

    def decisions(self, model: str | None = None, labels: Mapping[str, Any] | None = None) -> Iterator[Decision]:
        """The answers in the store, oldest first. Pass a model name to get only that model's
        answers, and labels to get only answers to requests that had those labels. A question
        that was asked several times is returned once."""
        ...
