"""What each platform accepts. Drives generation, QA rules and the review editor alike."""

import re
from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str  # text | textarea | list
    max_length: int | None = None
    required: bool = True
    max_items: int | None = None
    suggested_items: int | None = None
    help: str = ""


@dataclass(frozen=True)
class PlatformSpec:
    key: str
    label: str
    guidance: str
    fields: tuple[Field, ...]
    media_note: str = ""
    # Aspect ratio for created images. Empty: the platform needs a video instead.
    image_shape: str = ""
    # Local weekday (Mon=0) and hour. General starting points, not audience data.
    default_slots: tuple[tuple[int, int], ...] = field(default=())


BRIEF = Field("visual_brief", "Visual brief", "textarea", 2000, required=False, help="Not published")

SPECS: dict[str, PlatformSpec] = {
    s.key: s
    for s in (
        PlatformSpec(
            "instagram",
            "Instagram",
            "Visual first. Hook in the first line, short paragraphs, one clear call to action. "
            "Links in captions are not clickable. 3 to 5 specific hashtags.",
            (
                Field("text", "Caption", "textarea", 2200),
                Field("hashtags", "Hashtags", "list", required=False, max_items=30, suggested_items=5),
                BRIEF,
            ),
            media_note="Instagram needs an image or video before a real post can go out.",
            image_shape="4:5",
            default_slots=((1, 11), (2, 18), (4, 12)),
        ),
        PlatformSpec(
            "linkedin",
            "LinkedIn",
            "Professional and useful. Lead with an insight, add concrete detail, end with a question "
            "that invites discussion. Up to 3 hashtags.",
            (
                Field("text", "Caption", "textarea", 3000),
                Field("hashtags", "Hashtags", "list", required=False, suggested_items=5),
                BRIEF,
            ),
            image_shape="1:1",
            default_slots=((1, 10), (2, 12), (3, 9)),
        ),
        PlatformSpec(
            "facebook",
            "Facebook",
            "Conversational and community minded. Keep it under about 500 characters. 0 to 2 hashtags.",
            (
                Field("text", "Caption", "textarea", 63206),
                Field("hashtags", "Hashtags", "list", required=False, suggested_items=3),
                BRIEF,
            ),
            image_shape="1:1",
            default_slots=((1, 13), (3, 13), (4, 11)),
        ),
        PlatformSpec(
            "x",
            "X",
            "One sharp idea in at most 280 characters including hashtags. No thread. 0 to 2 hashtags.",
            (
                Field("text", "Caption", "textarea", 280, help="Hashtags count towards the 280 characters"),
                Field("hashtags", "Hashtags", "list", required=False, suggested_items=2),
                BRIEF,
            ),
            image_shape="16:9",
            default_slots=((0, 9), (2, 12), (3, 17)),
        ),
        PlatformSpec(
            "youtube",
            "YouTube",
            "Searchable title with the main keyword early. The description opens with the value in two "
            "lines. The script has a hook, main points and a call to action.",
            (
                Field("title", "Title", "text", 100),
                Field("text", "Description", "textarea", 5000),
                Field("hashtags", "Tags", "list", required=False, help="500 characters in total"),
                Field("script", "Video script", "textarea", 20000, required=False, help="Not published"),
                BRIEF,
            ),
            media_note="YouTube needs a video file before a real upload can go out.",
            default_slots=((3, 17), (4, 17), (5, 11)),
        ),
    )
}

PLATFORMS = tuple(SPECS)
URL = re.compile(r"https?://\S+")


def x_length(text: str) -> int:
    """X's weighted count: links are 23, most Latin text is 1, everything else (CJK, emoji) is 2."""
    links = len(URL.findall(text))
    rest = URL.sub("", text)
    light = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
    return links * 23 + sum(1 if any(a <= ord(c) <= b for a, b in light) else 2 for c in rest)


def as_hashtag(tag: str) -> str:
    return "#" + re.sub(r"[^\w]", "", tag.lstrip("#"))


def rendered_text(platform: str, content: dict) -> str:
    """The text exactly as it would be posted."""
    text = (content.get("text") or "").strip()
    if platform == "youtube":
        return text
    tags = " ".join(as_hashtag(t) for t in content.get("hashtags") or [])
    return f"{text}\n\n{tags}".strip() if tags else text


def specs_json() -> list[dict]:
    return [
        {
            "key": s.key,
            "label": s.label,
            "media_note": s.media_note,
            "creates_images": bool(s.image_shape),
            "fields": [asdict(f) for f in s.fields],
        }
        for s in SPECS.values()
    ]
