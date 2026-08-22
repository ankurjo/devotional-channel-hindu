"""Step 1 — generate the day's verse package with the Claude API.

Produces a single JSON object holding the shloka, its Hindi rendering, the
narration broken into spoken sections, and the YouTube metadata.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
from pathlib import Path
from typing import Any

import anthropic

from . import history
from .config import load_config, load_dotenv, require_env, resolve

# output_config.format holds the model to this exactly, so we never have to
# defensively parse prose wrapped around the JSON.
VERSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "source": {
            "type": "string",
            "description": "Scripture and precise reference, e.g. 'Bhagavad Gita 2.47'",
        },
        "sanskrit": {
            "type": "string",
            "description": "The verse in Devanagari, line breaks as \\n",
        },
        "transliteration": {
            "type": "string",
            "description": "IAST romanisation of the verse",
        },
        "hindi_translation": {
            "type": "string",
            "description": "Faithful Hindi translation in Devanagari",
        },
        "sections": {
            "type": "array",
            "description": "Narration in order. Each becomes one TTS clip and one caption card.",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["intro", "verse", "translation", "reflection", "outro"],
                    },
                    "spoken_text": {
                        "type": "string",
                        "description": "Exactly what the narrator says, in Devanagari.",
                    },
                    "caption_text": {
                        "type": "string",
                        "description": "Short on-screen text, max 90 chars, no line breaks.",
                    },
                },
                "required": ["kind", "spoken_text", "caption_text"],
                "additionalProperties": False,
            },
        },
        "youtube_title": {"type": "string", "description": "Max 90 characters"},
        "youtube_description": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "source",
        "sanskrit",
        "transliteration",
        "hindi_translation",
        "sections",
        "youtube_title",
        "youtube_description",
        "hashtags",
    ],
    "additionalProperties": False,
}

SYSTEM = """You write short daily devotional videos on Sanatan Dharma for a Hindi-speaking YouTube audience.

Accuracy is the hard constraint. Only cite a verse if you are confident of both its
wording and its reference; a well-known verse quoted correctly is always better than
an obscure one quoted approximately. Never invent a chapter or verse number, and never
attribute a line to a text it does not appear in.

Register: warm, plain Hindi that a non-scholar understands. Explain, do not preach at
the viewer. No sectarian comparison, no political framing, and no claims about what the
scriptures promise materially.

Write spoken_text to be read aloud by a text-to-speech voice: full Devanagari words,
no digits, no abbreviations, no Latin script, no emoji, no markdown."""


def build_prompt(topic: str, recent: list[str], target_seconds: int) -> str:
    avoid = "\n".join(f"- {s}" for s in recent) if recent else "- (none yet)"
    return f"""Create today's video from the {topic}.

Already covered — pick a different verse from all of these:
{avoid}

Narration sections, in this order:
1. `intro` — one sentence naming the scripture and what the verse is about.
2. `verse` — the shloka itself, in Devanagari, for chanting aloud.
3. `translation` — the Hindi meaning, plainly.
4. `reflection` — two or three sentences on applying it today.
5. `outro` — one short closing line.

Total spoken narration must fit in about {target_seconds} seconds at a measured
devotional pace — roughly {int(target_seconds * 2.2)} Devanagari words across all
sections. Staying under is fine; going over is not.

`youtube_title` must be in Hindi, name the scripture, and read as something a person
would click rather than a summary. `youtube_description` should be 3 to 5 lines: the
verse, its meaning in one line, then the transliteration. Give 8 to 12 hashtags,
without the # symbol."""


def generate(config: dict[str, Any], topic: str | None = None) -> dict[str, Any]:
    gen = config["generation"]
    history_file = resolve(config["paths"]["history_file"])
    recent = history.recent_sources(history_file, gen["history_lookback"])

    pool = config["channel"]["topic_pool"]
    chosen = topic or random.choice(pool)
    target_seconds = int(config["video"]["max_duration_seconds"] * 0.85)

    client = anthropic.Anthropic(api_key=require_env("ANTHROPIC_API_KEY"))

    response = client.beta.messages.create(
        model=gen["model"],
        max_tokens=gen["max_tokens"],
        system=SYSTEM,
        messages=[{"role": "user", "content": build_prompt(chosen, recent, target_seconds)}],
        thinking={"type": "adaptive"},
        output_config={
            "effort": gen["effort"],
            "format": {"type": "json_schema", "schema": VERSE_SCHEMA},
        },
        # Route around a safety refusal rather than failing the nightly run.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )

    if response.stop_reason == "refusal":
        detail = getattr(response.stop_details, "explanation", None) or "no explanation given"
        raise RuntimeError(
            f"Model declined to generate this verse ({detail}). Try another topic."
        )

    text = next(b.text for b in response.content if b.type == "text")
    verse: dict[str, Any] = json.loads(text)
    verse["topic"] = chosen
    verse["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
    verse["model"] = gen["model"]
    return verse


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate today's verse package as JSON.")
    parser.add_argument("--out", required=True, type=Path, help="Where to write verse.json")
    parser.add_argument("--topic", help="Override the random topic pick")
    args = parser.parse_args()

    load_dotenv()
    config = load_config()
    verse = generate(config, args.topic)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        json.dump(verse, f, ensure_ascii=False, indent=2)
    print(f"[generate] {verse['source']} -> {args.out}")


if __name__ == "__main__":
    main()
