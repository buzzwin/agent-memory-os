"""Identify household items in a photo using Claude vision."""

import base64
import os
from typing import List, Optional

from pydantic import BaseModel, Field


class Item(BaseModel):
    name: str = Field(description="Short canonical name, e.g. 'KitchenAid stand mixer'")
    category: str = Field(
        description="One of: electronics, furniture, appliance, kitchenware, "
        "clothing, book, decor, tool, toy, sports, document, other"
    )
    description: str = Field(
        description="One-sentence description including brand/model if visible, "
        "color, material, and any distinguishing details"
    )
    estimated_value_usd: Optional[float] = Field(
        default=None,
        description="Rough estimated replacement value in USD, or null if unclear",
    )


class ScanResult(BaseModel):
    items: List[Item]
    scene_summary: str = Field(
        description="One-sentence description of what the photo shows overall"
    )


SYSTEM_PROMPT = """You catalog household items for a personal home inventory.

When shown a photo, identify every distinct, identifiable item that someone would
plausibly want to track for insurance, moving, or memory purposes. Skip trivial
consumables (single food items, loose papers, generic clutter) unless they're
notable. Group identical multiples into one entry and mention the count in the
description.

Be precise about brands, models, colors, and materials when visible. If something
is ambiguous, describe what you can see rather than guessing wildly.
"""


def identify_items(
    image_bytes: bytes,
    media_type: str = "image/jpeg",
    room_hint: Optional[str] = None,
) -> ScanResult:
    """Send image to Claude and return structured item list.

    Raises RuntimeError if ANTHROPIC_API_KEY is not configured.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Add it to your environment or .env "
            "to enable item identification."
        )

    import anthropic

    client = anthropic.Anthropic()
    encoded = base64.standard_b64encode(image_bytes).decode("utf-8")

    user_text = "Catalog the items in this photo."
    if room_hint:
        user_text += f" This photo was taken in: {room_hint}."

    response = client.messages.parse(
        model="claude-opus-4-7",
        max_tokens=4096,
        system=[
            {
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": encoded,
                        },
                    },
                    {"type": "text", "text": user_text},
                ],
            }
        ],
        output_format=ScanResult,
    )
    return response.parsed_output
