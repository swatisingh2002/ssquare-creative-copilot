"""Embedding providers. Both produce 384-dim unit vectors so they share the pgvector column.

- HashEmbedder ("hash-v1"): deterministic feature hashing over stemmed words, word bigrams and a
  small curated synonym table. Free and offline, used for development, CI and the public demo by
  default. It captures lexical overlap plus listed synonyms; it is not a neural embedding.
- OpenAIEmbedder: text-embedding-3-small with `dimensions=384` (opt-in, paid).
Each stored vector records its model id, and search only compares vectors of the active model.
"""

from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod

DIM = 384
SYNONYMS = {
    "trip": ["travel", "journey"], "travel": ["trip", "journey"], "vacation": ["travel", "holiday"],
    "holiday": ["travel", "vacation"], "beach": ["coast", "sea", "travel"], "goa": ["beach", "coast", "travel"],
    "manali": ["mountain", "hill", "travel"], "mountain": ["hill"], "hill": ["mountain"],
    "diary": ["journal", "scrapbook"], "journal": ["diary", "scrapbook"], "scrapbook": ["journal", "handmade"],
    "relax": ["calm", "minimal"], "calm": ["minimal", "quiet"], "dump": ["recap", "collage"],
    "recap": ["dump", "memory"], "memory": ["recap"], "birthday": ["party", "celebration"],
    "party": ["celebration"], "diwali": ["festival", "festive", "light"], "festival": ["festive"],
    "festive": ["festival"], "food": ["restaurant", "cafe", "menu"], "cafe": ["food", "coffee"],
    "restaurant": ["food"], "launch": ["product", "announcement"], "product": ["shop"],
    "sale": ["offer", "promo"], "wedding": ["marriage", "celebration"], "friend": ["group"],
    "carousel": ["swipe", "slide"], "slide": ["carousel", "page"], "story": ["vertical"],
    "quote": ["typography", "text"], "vintage": ["retro"], "retro": ["vintage"], "moody": ["cinematic", "dark"],
    "cinematic": ["film"], "elegant": ["editorial"], "magazine": ["editorial"], "fun": ["playful"],
    "cute": ["playful"], "panorama": ["seamless", "swipe"], "city": ["urban", "night"], "date": ["romantic"],
}
STOP = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "my", "our", "me", "i", "it", "is",
        "this", "that", "help", "create", "make", "using", "want", "please", "your", "you", "be", "as", "at", "by"}


def stem(w: str) -> str:
    for suf in ("ings", "ing", "ies", "es", "s", "ed"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


class Embedder(ABC):
    model_id: str
    dim: int = DIM

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder(Embedder):
    model_id = "hash-v1-384"

    @staticmethod
    def _bucket(feature: str) -> tuple[int, float]:
        h = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % DIM
        sign = 1.0 if h[4] & 1 else -1.0
        return idx, sign

    def embed_one(self, text: str) -> list[float]:
        vec = [0.0] * DIM
        toks = tokens(text)
        feats: list[tuple[str, float]] = []
        for t in toks:
            feats.append((t, 1.0))
            for s in SYNONYMS.get(t, []):
                feats.append((stem(s), 0.5))
        feats += [(f"{a}_{b}", 0.7) for a, b in zip(toks, toks[1:], strict=False)]
        for f, w in feats:
            i, s = self._bucket(f)
            vec[i] += s * w
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_one(t) for t in texts]


class OpenAIEmbedder(Embedder):
    def __init__(self, api_key: str, model: str = "text-embedding-3-small") -> None:
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=api_key)
        self._model = model
        self.model_id = f"{model}@{DIM}"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        resp = await self._client.embeddings.create(model=self._model, input=texts, dimensions=DIM)
        return [d.embedding for d in resp.data]
