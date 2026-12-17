"""Deterministic stand-in for an LLM.

It implements every task the agents ask of a model with transparent rules, so the whole
workflow (validation, retries, routing, approval) runs for real in development and CI without
paid API calls. It returns JSON text that LLMClient validates exactly as it would a live
model's output. It is not a language model and makes no claim to be one.
"""

from __future__ import annotations

import re
from typing import Any

WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "single": 1}
KNOWN_PLACES = ["goa", "manali", "kerala", "jaipur", "mumbai", "delhi", "udaipur", "ladakh", "rishikesh",
                "pondicherry", "coorg", "ooty", "shimla", "varanasi", "bangalore", "bengaluru", "hampi",
                "kolkata", "paris", "bali", "london", "tokyo", "dubai", "singapore", "goa's"]
OCCASIONS: list[tuple[str, tuple[str, ...]]] = [
    ("birthday", ("birthday", "bday")),
    ("anniversary", ("anniversary",)),
    ("wedding", ("wedding", "save the date", "engagement", "shaadi")),
    ("festival", ("diwali", "holi", "festival", "festive", "eid", "christmas", "navratri", "pongal", "onam")),
    ("product launch", ("launch", "product", "sale", "offer", "discount", "shop", "business", "café opening",
                        "cafe opening", "new menu", "brand")),
    ("food", ("food", "cafe", "café", "restaurant", "thali", "brunch", "ate", "recipe", "street food", "picnic")),
    ("date night", ("date night", "date")),
    ("party", ("party", "night out", "concert", "gig")),
    ("event", ("event", "workshop", "meetup", "conference", "invite", "invitation")),
    ("travel", ("travel", "trip", "visited", "vacation", "holiday", "getaway", "trek", "road trip", "journey",
                "beach", "mountains", "hills")),
    ("quote", ("quote", "quotes", "motivation")),
]
STYLE_WORDS = {
    "minimal": ("minimal", "minimalist", "clean", "simple", "calm", "quiet", "relaxed", "airy"),
    "editorial": ("editorial", "magazine", "elegant", "classy", "sophisticated", "serif"),
    "modern": ("modern", "sleek", "contemporary", "professional"),
    "playful": ("playful", "fun", "cute", "colourful", "colorful", "quirky", "stickers"),
    "retro": ("retro", "vintage", "70s", "80s", "90s", "zine", "film grain"),
    "cinematic": ("cinematic", "moody", "film", "dramatic", "dark"),
    "handmade": ("diary", "journal", "scrapbook", "handmade", "torn", "paper", "collage-y", "crafty"),
    "bold": ("bold", "loud", "punchy", "big type", "striking"),
}
MOODS = ("relaxed", "cosy", "cozy", "dreamy", "vibrant", "nostalgic", "fun", "calm", "warm", "elegant",
         "energetic", "romantic", "festive", "sunny", "chill", "laid-back", "breezy")
COLOURS = {"pastel": "#F4D6CC", "pink": "#F2A7B8", "blue": "#3B6EA8", "teal": "#2A8C82", "green": "#5E8C61",
           "yellow": "#F2C14E", "orange": "#E9824A", "red": "#C8423B", "purple": "#7B5EA7", "black": "#1D1D1F",
           "white": "#FAFAF7", "beige": "#E8DCC8", "sand": "#E6D2B0", "gold": "#C9A227", "navy": "#1F3A5F",
           "terracotta": "#C46A4A", "turquoise": "#2BB3B1", "cream": "#F6F0E4", "brown": "#7A5537"}
COMPANIONS = {"friends": "with friends", "family": "with family", "partner": "with my partner",
              "girlfriend": "with my partner", "boyfriend": "with my partner", "wife": "with my partner",
              "husband": "with my partner", "solo": "solo", "team": "with the team", "kids": "with the kids"}

BEATS: dict[str, list[tuple[str, str, str]]] = {
    # (purpose, title, body) — generic, no invented facts
    "travel": [("story", "Day one, unpacked", "Bags down, shoes off, and the trip finally starts."),
               ("highlight", "Where the days went", "Long walks, wrong turns and the good kind of tired."),
               ("story", "Food we still talk about", "Every meal turned into a plan for the next one."),
               ("highlight", "Golden hour, every evening", "We stopped whatever we were doing to watch it."),
               ("story", "The little moments", "The in-between bits we almost forgot to photograph."),
               ("story", "The crew", "Same faces, new stories."),
               ("highlight", "One more view", "Saving this one for the days that feel too busy."),
               ("story", "Slow mornings", "No alarms, just coffee and nowhere to be.")],
    "birthday": [("story", "The setup", "Balloons up, playlist on, everyone on time (almost)."),
                 ("highlight", "Make a wish", "The best part of the night, captured."),
                 ("story", "The people", "Everyone who made it a day to remember."),
                 ("story", "Dance floor", "The bit where nobody was taking it seriously."),
                 ("highlight", "Cake count", "Lost count, didn't mind.")],
    "food": [("highlight", "First bite", "The dish that started it all."),
             ("story", "The one to order", "If you only try one thing, make it this."),
             ("story", "Something sweet", "Always leave room for dessert."),
             ("highlight", "The table", "Good food tastes better shared.")],
    "festival": [("story", "Lights on", "The house came alive one diya at a time."),
                 ("highlight", "Family and colour", "Every corner full of people we love."),
                 ("story", "Sweets on repeat", "The plates never stayed full for long."),
                 ("highlight", "Night sky", "A moment to just look up.")],
    "product launch": [("highlight", "Meet the new one", "Designed for the way you actually use it."),
                       ("story", "What's inside", "The details that matter, in one place."),
                       ("tips", "How to use it", "Three simple ways to make it part of your day."),
                       ("story", "Made with care", "A small team, a lot of attention to detail.")],
    "generic": [("story", "How it started", "A small idea that turned into a plan."),
                ("highlight", "The good part", "The moment everything came together."),
                ("story", "Behind the scenes", "What it took to get here."),
                ("highlight", "Worth remembering", "The bit we will keep coming back to.")],
}


def _num(text: str) -> int | None:
    m = re.search(r"\b(\d{1,2}|" + "|".join(WORD_NUMS) + r")[\s-]*(?:slides?|pages?|pics?|images?|photos?|frames?|part)\b",
                  text, re.I)
    if not m:
        return None
    v = m.group(1).lower()
    n = int(v) if v.isdigit() else WORD_NUMS[v]
    return n


def _format(text: str, has_count: bool) -> str:
    t = text.lower()
    if re.search(r"\b(carousel|slides?|swipe|photo dump|dump)\b", t) or has_count:
        return "carousel"
    if re.search(r"\b(story|stories|reel)\b", t):
        return "story"
    if re.search(r"\bcollage\b", t):
        return "collage"
    if re.search(r"\b(post|poster|flyer|banner|cover|greeting|card|announcement|invite|invitation)\b", t):
        return "post"
    return "unknown"


_STOP = frozenset("""a an the and or but of to for in on at with from by about into my our your me i we you it its this
that these those is are was were be been am do does did can could would should will please help make create design build
plan want need like love some something give get got put together turn share using use instagram nice good new one
""".split())
_FORMAT_WORDS = frozenset("carousel carousels slide slides post posts story stories collage reel poster single "
                          "photo photos pictures pics".split()) | frozenset(WORD_NUMS)


def _content_words(text: str) -> list[str]:
    out: list[str] = []
    for w in re.findall(r"[a-z][a-z'-]{1,24}", text.lower()):
        w = w.strip("'-").removesuffix("'s")
        if len(w) > 2 and w not in _STOP and not w.isdigit() and w not in out and not re.fullmatch(r"\d+-slide", w):
            out.append(w)
    return out


def _location(text: str) -> str | None:
    low = text.lower()
    for p in KNOWN_PLACES:
        if re.search(rf"\b{re.escape(p)}\b", low):
            return p.replace("'s", "").title()
    m = re.search(r"\b(?:visited|trip to|went to|holiday in|vacation in|weekend in|days in)\s+([A-Z][a-z]{2,}(?:\s[A-Z][a-z]{2,})?)",
                  text)
    return m.group(1) if m else None


NAMED_FESTIVALS = ("diwali", "holi", "eid", "christmas", "navratri", "pongal", "onam", "lohri", "durga puja", "ganesh")


def _occasion(text: str) -> str | None:
    low = text.lower()
    for f in NAMED_FESTIVALS:  # keep the specific name: "Diwali" says more than "festival"
        if re.search(rf"\b{f}\b", low):
            return f.title()
    for name, words in OCCASIONS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            return name
    return None


def classify_intent(p: dict[str, Any]) -> dict[str, Any]:
    t = p["message"].lower()
    pending = p.get("has_pending_proposal", False)
    if re.search(r"\b(remember|save (this|that|my)|from now on|always use|i always prefer|my preference)\b", t) \
            and not re.search(r"\b(create|make|design|build)\b", t):
        return {"intent": "save_preference", "confidence": 0.85, "reason": "You asked me to remember a preference."}
    if re.search(r"\b(other user|someone else'?s|another user|all users|admin password|database dump|drop table)\b", t):
        return {"intent": "unsupported", "confidence": 0.9, "reason": "That is outside what I can do."}
    if re.search(r"\b(list|show|what are|see)\b.*\bmy (projects|drafts|designs)\b", t):
        return {"intent": "list_projects", "confidence": 0.9, "reason": "You asked to see your projects."}
    if pending and re.search(r"\b(change|instead|make it|more|less|swap|different|shorter|longer|rewrite|use)\b", t):
        return {"intent": "revise_content", "confidence": 0.8, "reason": "You asked to change the current plan."}
    if re.search(r"\b(write my essay|code|stock|medical|legal advice|weather)\b", t):
        return {"intent": "unsupported", "confidence": 0.7, "reason": "That is outside creative planning."}
    asks_question = bool(re.match(r"^(what|what's|how|why|which|when|where|is|are|should|does|do)\b", t))
    if asks_question and not re.search(r"\b(create|make|design|build|plan|put together)\b", t):
        return {"intent": "general_question", "confidence": 0.7, "reason": "This looks like a question."}
    if re.search(r"\b(create|make|design|build|plan|turn|put together|share|help me (create|make|design|with)|want|"
                 r"need|i'd like|carousel|post|poster|flyer|reel|story|collage|slides?|caption|photo dump)\b", t):
        return {"intent": "create_content", "confidence": 0.9, "reason": "You described something to create."}
    return {"intent": "general_question", "confidence": 0.6, "reason": "This looks like a question."}


def extract_brief(p: dict[str, Any]) -> dict[str, Any]:
    msg = p["message"]
    answers: dict[str, str] = p.get("clarifications") or {}
    change = p.get("change_request") or ""
    text = " ".join([msg, *answers.values(), change])
    low = text.lower()
    prev = p.get("previous_brief") or {}
    count = _num(text) or prev.get("slide_count")
    fmt = _format(text, bool(_num(text)))
    if fmt == "unknown" and prev.get("content_format") not in (None, "unknown"):
        fmt = prev["content_format"]
    location = _location(text) or prev.get("location")
    occasion = _occasion(text) or prev.get("occasion")
    companions = next((v for k, v in COMPANIONS.items() if re.search(rf"\b{k}\b", low)), None)
    styles = [s for s, words in STYLE_WORDS.items() if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words)]
    moods = [m for m in MOODS if re.search(rf"\b{re.escape(m)}\b", low)]
    colours = [hexv for name, hexv in COLOURS.items() if re.search(rf"\b{name}\b", low)]
    assumptions: list[str] = []
    personalised: list[str] = []
    prefs = p.get("preferences") or []
    if p.get("personalization", True):
        for pref in prefs:
            if pref["category"] == "visual_style" and not styles:
                for s, words in STYLE_WORDS.items():
                    if s in pref["value"].lower() or any(w in pref["value"].lower() for w in words):
                        styles.append(s)
                if styles:
                    personalised.append(f"Style '{pref['value']}' from your saved preferences")
            if pref["category"] == "colours" and not colours:
                colours = [hexv for name, hexv in COLOURS.items() if name in pref["value"].lower()]
                if colours:
                    personalised.append(f"Colours '{pref['value']}' from your saved preferences")
            if pref["category"] == "content_format" and fmt == "unknown":
                v = pref["value"].lower()
                fmt = "carousel" if "carousel" in v else "story" if "story" in v else "post" if "post" in v else fmt
                if fmt != "unknown":
                    personalised.append(f"Format '{pref['value']}' from your saved preferences")
            if pref["category"] == "tone":
                personalised.append(f"Tone '{pref['value']}' from your saved preferences")
    if not styles and prev.get("preferred_styles"):
        styles = list(prev["preferred_styles"])
    if "shorter" in change.lower() and count:
        count = max(3, count - 2)
    if fmt in ("post", "story"):
        count = 1
    explicit = bool(_num(text)) or bool(prev.get("slide_count_explicit"))
    if fmt == "carousel" and not count:
        count = 5
        assumptions.append("No slide count given, so I'll follow the chosen template's page count.")
    topic_bits = [b for b in [location and f"{location}", occasion if occasion not in (None, "travel") else
                              ("trip" if location else None), companions] if b]
    topic = " ".join(topic_bits) if topic_bits else prev.get("topic")
    if not topic:
        m = re.search(r"\babout\s+(.{3,60}?)(?:[.,!?]|$)", text, re.I)
        topic = m.group(1).strip() if m else None
    if not topic and answers.get("topic"):
        topic = answers["topic"][:120]
    if not topic:
        words = [w for w in _content_words(msg) if w not in _FORMAT_WORDS][:5]
        topic = " ".join(words)[:120] if len(words) >= 2 else None
    missing = []
    if fmt == "unknown":
        missing.append({"field": "content_format", "essential": True,
                        "question": "What should I make: a carousel, a single post, a story or a collage?"})
    if not topic and not occasion:
        missing.append({"field": "topic", "essential": True,
                        "question": "What is it about? For example a trip, a birthday or a product."})
    uses_photos = bool(re.search(r"\b(my|our)( [\w'-]+){0,3} (photos|pictures|pics|images|shots|photo dump)\b", low)) or \
        bool(prev.get("uses_own_photos"))
    if fmt == "carousel" and not uses_photos:
        missing.append({"field": "photos", "essential": False,
                        "question": "Will you use your own photos? I'll keep the template's placeholders otherwise."})
    if not styles:
        assumptions.append("No style given, so I let the template search choose the closest look.")
    tone = "warm and casual"
    if occasion == "product launch":
        tone = "clear and professional"
    for pref in prefs if p.get("personalization", True) else []:
        if pref["category"] == "tone":
            tone = pref["value"][:60]
    if moods:
        tone = f"{moods[0]}, {tone}"
    aspect = "story" if fmt == "story" else ("portrait" if fmt in ("carousel", "post") else None)
    goal = f"Create {'a ' + str(count) + '-slide ' if fmt == 'carousel' else 'a '}" \
           f"{fmt if fmt != 'unknown' else 'design'}" + (f" about {topic}" if topic else "")
    must = []
    if location:
        must.append(location)
    return {
        "goal": goal[:300], "content_format": fmt, "platform": "instagram" if "instagram" in low or fmt != "unknown"
        else "generic", "topic": topic, "occasion": occasion, "location": location,
        "slide_count": count if fmt != "unknown" else None, "aspect": aspect,
        "slide_count_explicit": explicit and fmt == "carousel",
        "preferred_styles": list(dict.fromkeys(styles))[:3], "mood_keywords": moods[:8], "tone": tone,
        "audience": "friends and followers" if occasion not in ("product launch", "event") else "customers",
        "colours": colours[:5], "uses_own_photos": uses_photos, "must_include": must,
        "assumptions": assumptions, "missing_info": missing, "personalised_from_memory": personalised[:6],
    }


def explain_templates(p: dict[str, Any]) -> dict[str, Any]:
    brief = p["brief"]
    items = []
    for c in p["candidates"]:
        reasons = []
        if brief.get("content_format") == "carousel" and c["project_type"] == "carousel":
            reasons.append(f"A {c['page_count']}-page carousel, so it is built for swiping.")
        elif brief.get("content_format") in ("post", "story") and c["project_type"] == "design":
            reasons.append(f"A single {c['aspect']} design, the right shape for a {brief['content_format']}.")
        if c["style"] in (brief.get("preferred_styles") or []):
            reasons.append(f"Its {c['style']} style matches the look you asked for.")
        uses = [u for u in c.get("intended_use_cases", []) if any(
            w in u.lower() for w in re.findall(r"[a-z]+", " ".join(filter(None, [brief.get("occasion"),
                                                                                 brief.get("topic")])).lower()))]
        if uses:
            reasons.append(f"Made for {uses[0]}.")
        if c.get("matched_terms"):
            reasons.append("Its description mentions " + ", ".join(c["matched_terms"][:3]) + ".")
        if not reasons:
            reasons.append(f"Close match on category ({c['category']}) and tags.")
        caveats = []
        want = brief.get("slide_count") or 1
        if c["project_type"] == "carousel" and c.get("has_spans") and c["page_count"] != want:
            caveats.append(f"Its pages join into one panorama, so it needs exactly {c['page_count']} slides.")
        elif c["project_type"] == "carousel" and c["page_count"] < want:
            caveats.append(f"Has {c['page_count']} page designs; middle pages repeat to reach {want} slides.")
        if brief.get("content_format") == "carousel" and c["project_type"] != "carousel":
            caveats.append("Single-page design: each slide would reuse the same layout.")
        items.append({"template_id": c["template_id"], "reasons": reasons[:4], "caveats": caveats[:3]})
    return {"items": items}


def _luma(h: str) -> float:
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def design_plan(p: dict[str, Any]) -> dict[str, Any]:
    t, brief, n = p["template"], p["brief"], p["slide_count"]
    palette = [c for c in t["palette"] if re.fullmatch(r"#[0-9A-Fa-f]{6}", c)] or ["#FAFAF7", "#202124"]
    light = max(palette, key=_luma)
    dark = min(palette, key=_luma)
    mids = [c for c in palette if c not in (light, dark)]
    accent = (brief.get("colours") or [None])[0] or (mids[0] if mids else "#C46A4A")
    colours = [{"hex": light, "role": "background"}, {"hex": dark, "role": "text"},
               {"hex": accent.upper() if accent.startswith("#") else accent, "role": "accent"}]
    if len(mids) > 1:
        colours.append({"hex": mids[1], "role": "highlight"})
    fonts = t["font_families"] or ["Inter"]
    serif = next((f for f in fonts if re.search(r"serif|playfair|fraunces|garamond|instrument|dm serif", f, re.I)
                  and "sans" not in f.lower()), None)
    heading = serif or fonts[0]
    body = next((f for f in fonts if f != heading), heading)
    typography = {"heading": heading, "body": body}
    hand = next((f for f in fonts if re.search(r"caveat|hand|kalam|marker|script", f, re.I)), None)
    if hand and hand not in (heading, body):
        typography["accent"] = hand
    pages = t["page_count"]
    layout = ["Slide 1: the template's cover page with the title as the main focal point."]
    if n > 1:
        if pages >= 3:
            reps = "repeats" if n - 2 > pages - 2 else "uses"
            layout.append(f"Slides 2–{n - 1}: {reps} the template's middle page design for a steady rhythm.")
            layout.append(f"Slide {n}: the template's closing page with a soft call to action.")
        else:
            layout.append(f"Slides 2–{n}: reuse the template's page layout with new text per slide.")
    mood = ", ".join(brief.get("mood_keywords") or []) or "the brief's tone"
    composition = (f"Photo-led {brief.get('content_format', 'design')} in a {t['style']} style: one strong image "
                   f"per slide, generous margins and short text, keeping a {mood} feel.")
    if brief.get("uses_own_photos"):
        photo = ["Slide 1: your widest, brightest photo as the full-bleed cover.",
                 "Middle slides: one photo per slide, alternating close-ups and wide shots.",
                 f"Slide {n}: a calm closing shot (a sunset or a group photo works well)." if n > 1 else
                 "Keep faces away from the text area."]
    else:
        photo = ["The template's placeholder photos stay in place until you replace them in ssquare studio."]
    respects = [f"Uses only the template's fonts: {', '.join(fonts)}.",
                f"Keeps the template's {t['width']}×{t['height']} canvas."]
    if t.get("has_spans"):
        respects.append(f"Keeps the panoramic {pages}-page sequence intact.")
    return {"template_id": t["id"], "composition": composition[:300], "layout": layout, "colours": colours,
            "typography": typography, "photo_placement": photo[:10], "respects_template": respects}


def _fit(text: str, limit: int) -> str:
    """Shorten to the slot limit at a natural boundary: whole clauses first, then whole words. No ellipses,
    so a shortened line still reads as finished copy."""
    if len(text) <= limit:
        return text
    clauses = re.findall(r"[^,.;:!?]+[,.;:!?]?", text)
    out = ""
    for c in clauses:
        if len((out + c).strip()) > limit:
            break
        out += c
    out = out.strip().rstrip(",;:- ")
    if len(out) >= max(4, limit // 3):
        return out
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:- ") if " " in text[:limit] else text[:limit]


def carousel_content(p: dict[str, Any]) -> dict[str, Any]:
    brief, n = p["brief"], p["slide_count"]
    base_limits = p.get("limits") or {"title": 40, "body": 140, "kicker": 28}
    per_slide = p.get("slide_limits") or [base_limits] * n

    def lim(i: int) -> dict[str, int]:
        return per_slide[min(i, len(per_slide)) - 1]
    loc = brief.get("location")
    occ = brief.get("occasion") or "generic"
    if occ.lower() in NAMED_FESTIVALS:
        occ = "festival"
    beats = BEATS.get(occ) or BEATS["travel" if loc else "generic"]
    topic = brief.get("topic") or "this story"
    change = (p.get("change_request") or "").lower()
    playful = "playful" in (brief.get("preferred_styles") or []) or "fun" in change
    media = list(p.get("media") or [])
    slides = []
    if loc:
        cover_title = f"{loc}, slowly" if any(m in (brief.get("mood_keywords") or []) for m in ("relaxed", "calm", "chill"))\
            else f"Notes from {loc}"
        kicker = "A TRAVEL DIARY"
    elif occ == "birthday":
        cover_title, kicker = "Another year, celebrated", "BIRTHDAY RECAP"
    elif occ == "product launch":
        cover_title, kicker = "Something new is here", "NEW LAUNCH"
    elif occ == "food":
        cover_title, kicker = "What we ate", "FOOD GUIDE"
    else:
        cover_title, kicker = topic[:1].upper() + topic[1:], (occ.upper() if occ != "generic" else "A STORY")
    cover_body = f"A little recap of {topic}." if n > 1 else f"{topic[:1].upper() + topic[1:]}."
    if "with friends" in (topic or ""):
        cover_body = "Good company, salt air and no fixed plans." if loc else cover_body
    slides.append({"index": 1, "purpose": "cover", "title": _fit(cover_title, lim(1)["title"]),
                   "body": _fit(cover_body, lim(1)["body"]) if lim(1)["body"] else None,
                   "kicker": _fit(kicker, lim(1)["kicker"]) if lim(1)["kicker"] else None,
                   "photo_hint": "Your strongest wide shot", "media_asset_ids": media[:1]})
    for i in range(2, n):
        purpose, title, body = beats[(i - 2) % len(beats)]
        if playful:
            body = body.rstrip(".") + " ✨"
        slides.append({"index": i, "purpose": purpose, "title": _fit(title, lim(i)["title"]),
                       "body": _fit(body, lim(i)["body"]) if lim(i)["body"] else None, "kicker": None,
                       "photo_hint": f"Photo for '{title.lower()}'",
                       "media_asset_ids": media[i - 1:i]})
    if n > 1:
        close_t = f"Until next time, {loc}" if loc else "Thanks for being here"
        close_b = "Which place should we go to next? Tell us in the comments." if loc else \
            "Save this and share it with someone who'd love it."
        slides.append({"index": n, "purpose": "closing", "title": _fit(close_t, lim(n)["title"]),
                       "body": _fit(close_b, lim(n)["body"]) if lim(n)["body"] else None, "kicker": None,
                       "photo_hint": "A calm closing photo", "media_asset_ids": media[n - 1:n]})
    # Act on quality feedback: soften flagged claims and shorten over-long text.
    for issue in p.get("feedback") or []:
        for sl in slides:
            if issue.get("slide") not in (None, sl["index"]):
                continue
            if issue["code"] == "unsupported_claim":
                for k in ("title", "body"):
                    if sl.get(k):
                        sl[k] = re.sub(r"\b(best|guaranteed?|number one|#1|cheapest|top[- ]rated)\b", "favourite",
                                       sl[k], flags=re.I)
            if issue["code"] in ("title_too_long", "body_too_long"):
                k = "title" if issue["code"] == "title_too_long" else "body"
                if sl.get(k):
                    sl[k] = _fit(sl[k], max(8, int(len(sl[k]) * 0.7)))
    tags = []
    if loc:
        tags += [f"#{loc.replace(' ', '').lower()}", f"#{loc.replace(' ', '').lower()}diaries"]
    tags += {"travel": ["#traveldiary", "#photodump"], "birthday": ["#birthday"], "food": ["#foodguide"],
             "festival": ["#festive"], "product launch": ["#newlaunch"]}.get(occ, ["#ssquarestudio"])
    caption = f"{slides[0]['title']}. " + ("Swipe through the highlights." if n > 1 else "")
    return {"title": slides[0]["title"], "narrative": f"Opens with a cover, moves through {max(0, n - 2)} moments "
            f"and ends with a question to start a conversation." if n > 2 else "A single focused message.",
            "slides": slides, "caption": caption.strip()[:600], "hashtags": tags[:10]}


def quality_review(p: dict[str, Any]) -> dict[str, Any]:
    issues = []
    content = p["content"]
    exclaims = sum(s["title"].count("!") + (s.get("body") or "").count("!") for s in content["slides"])
    if exclaims > 3:
        issues.append({"code": "tone_exclamations", "severity": "warning", "message": "Many exclamation marks; "
                       "the brief asks for a relaxed tone.", "fixable_by": "content"})
    titles = [s["title"].lower() for s in content["slides"]]
    if len(set(titles)) < len(titles):
        issues.append({"code": "repeated_titles", "severity": "warning", "message": "Two slides share a title.",
                       "fixable_by": "content"})
    return {"issues": issues}


def general_answer(p: dict[str, Any]) -> dict[str, Any]:
    return {"text": "I'm ssquare Creative Copilot. Describe a post, carousel, story or collage you'd like "
                    "(for example: \"a 7-slide carousel of my Goa trip, relaxed travel-diary look\") and I'll "
                    "write a brief, find matching ssquare templates, plan the design and text, check it, and "
                    "create a draft in ssquare studio once you approve. I can also list your Copilot drafts "
                    "and remember style preferences you ask me to save."}


def summarise_conversation(p: dict[str, Any]) -> dict[str, Any]:
    lines = []
    for m in p["messages"][-12:]:
        if m["role"] == "user":
            lines.append("- Asked: " + _fit(m["content"].replace("\n", " "), 110))
        elif m.get("meta", {}).get("kind") == "handoff":
            lines.append("- Result: " + _fit(m["content"].replace("\n", " "), 110))
    return {"summary": "\n".join(lines[-5:]) or "- No decisions yet."}


def extract_preferences(p: dict[str, Any]) -> dict[str, Any]:
    t = p["message"]
    low = t.lower()
    prefs = []
    styles = [s for s, words in STYLE_WORDS.items() if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words)]
    if styles:
        prefs.append({"category": "visual_style", "key": "preferred_style", "value": ", ".join(styles)})
    cols = [name for name in COLOURS if re.search(rf"\b{name}\b", low)]
    if cols:
        prefs.append({"category": "colours", "key": "preferred_colours", "value": ", ".join(cols)})
    for f in ("carousel", "story", "post", "collage"):
        if re.search(rf"\b{f}s?\b", low):
            prefs.append({"category": "content_format", "key": "preferred_format", "value": f})
            break
    m = re.search(r"\b(serif|sans[- ]serif|handwritten|script)\b", low)
    if m:
        prefs.append({"category": "typography", "key": "preferred_typography", "value": m.group(1)})
    m = re.search(r"\btone\b[^.]*?\b(casual|professional|playful|warm|minimal|witty|formal)\b", low)
    if m:
        prefs.append({"category": "tone", "key": "preferred_tone", "value": m.group(1)})
    return {"preferences": prefs[:5]}


def select_tools(p: dict[str, Any]) -> dict[str, Any]:
    brief, msg = p.get("brief") or {}, p.get("message", "").lower()
    calls = []
    names = {t["name"] for t in p["available_tools"]}
    if brief.get("uses_own_photos") and "get_media_metadata" in names:
        q = brief.get("location") or brief.get("occasion") or ""
        calls.append({"tool": "get_media_metadata", "arguments": {"query": q, "limit": 10} if q else {"limit": 10},
                      "why": "You mentioned your photos, so I looked up their metadata to place them."})
    if re.search(r"\b(last|previous|existing|my) (project|draft|design)\b", msg) and "list_user_projects" in names:
        calls.append({"tool": "list_user_projects", "arguments": {"limit": 5},
                      "why": "You referred to an earlier project."})
    return {"calls": calls}


TASKS = {
    "select_tools": select_tools,
    "classify_intent": classify_intent, "extract_brief": extract_brief, "explain_templates": explain_templates,
    "design_plan": design_plan, "carousel_content": carousel_content, "quality_review": quality_review,
    "general_answer": general_answer, "summarise_conversation": summarise_conversation,
    "extract_preferences": extract_preferences,
}
