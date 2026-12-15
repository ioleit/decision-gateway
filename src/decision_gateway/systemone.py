"""TypeSafe's System One API, as the gateway uses it.

Spec: https://docs.typesafe.ai/api (OpenAPI: https://api.typesafe.ai/openapi.json). Clients,
requests and response types are TypeSafe's SDK (typesafe-sdk).
"""

from __future__ import annotations

from typing import Any

from pydantic import ConfigDict
from typesafe_sdk import SystemOneResponse

# The answer a model gives to a question it declines to decide: {"type": "refusal"}. The SDK
# (0.7) has no type for it and leaves such answers out of SystemOneResponse.answers.
REFUSAL = "refusal"


class RoutedResponse(SystemOneResponse):
    """SystemOneResponse that keeps fields a server adds beyond the spec, such as OpenRouter's
    `provider` and `id`, in model_extra. Pass it as response_model to see them:

        client.system_one(..., response_model=RoutedResponse).model_extra["provider"]
    """

    model_config = ConfigDict(extra="allow")


def refused(response: dict[str, Any]) -> list[str]:
    """The questions a System One response (as received) declines to answer."""
    answers = response.get("answers")
    if not isinstance(answers, dict):
        return []
    return [q for q, a in answers.items() if isinstance(a, dict) and a.get("type") == REFUSAL]
