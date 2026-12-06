"""Topic boundaries from lexical cohesion (TextTiling-style), for Arabic, English and mixed text.

No model: adjacent windows of transcript segments are compared as bag-of-words vectors; a deep dip in
similarity (relative to its neighbours) marks a topic change. Long pauses add to the boundary score.
Deterministic and cheap, so it runs on the 4-core/8 GB floor. Topic titles and summaries come from
the LLM afterwards; this module only decides where topics start and end.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

_TOKEN = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
# Arabic diacritics and tatweel, removed before tokenizing so spelling variants match.
_ARABIC_MARKS = re.compile(r"[ً-ٰٟـ]")
_STOP = frozenset(
    """
    the a an and or but of to in on at for with is are was were be been it this that these those i you he she
    we they me him her us them my your our their not no yes so if then than as by from up down out over
    do does did have has had will would can could should just ok okay uh um
    في من على إلى الى عن مع هذا هذه ذلك تلك هو هي هم هن انا أنا انت أنت نحن كان كانت يكون لا لم لن ما ماذا
    هل و او أو ثم قد كل بعد قبل عند حتى إن ان أن التي الذي الذين اللي يا ايه ده دي
    """.split()
)


@dataclass(frozen=True)
class SegmentText:
    id: str
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class TopicSpan:
    segment_ids: list[str]
    start_ms: int
    end_ms: int


def tokens(text: str) -> list[str]:
    text = _ARABIC_MARKS.sub("", text.lower())
    text = re.sub("[إأآ]", "ا", text).replace("ة", "ه").replace("ى", "ي")
    out = []
    for t in _TOKEN.findall(text):
        if t.startswith("ال") and len(t) > 4:
            t = t[2:]
        if t not in _STOP:
            out.append(t)
    return out


def _cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def segment_topics(
    segments: list[SegmentText],
    window: int = 4,
    min_topic_segments: int = 4,
    min_topic_ms: int = 45_000,
    pause_ms: int = 8_000,
) -> list[TopicSpan]:
    """Split ordered segments into topics. Always returns at least one topic for non-empty input."""
    if not segments:
        return []
    bags = [Counter(tokens(s.text)) for s in segments]
    n = len(segments)

    # Gap i sits between segment i-1 and i (1..n-1).
    sims = [0.0] * n
    for i in range(1, n):
        left = sum((bags[j] for j in range(max(0, i - window), i)), Counter())
        right = sum((bags[j] for j in range(i, min(n, i + window))), Counter())
        sims[i] = _cosine(left, right)

    scores = [0.0] * n
    for i in range(1, n):
        lo = i
        while lo > 1 and sims[lo - 1] >= sims[lo]:
            lo -= 1
        hi = i
        while hi < n - 1 and sims[hi + 1] >= sims[hi]:
            hi += 1
        depth = (sims[lo] - sims[i]) + (sims[hi] - sims[i])
        gap = segments[i].start_ms - segments[i - 1].end_ms
        scores[i] = depth + (0.3 if gap >= pause_ms else 0.0)

    candidates = [scores[i] for i in range(1, n) if scores[i] > 0]
    if candidates:
        mean = sum(candidates) / len(candidates)
        sd = math.sqrt(sum((c - mean) ** 2 for c in candidates) / len(candidates))
        cutoff = max(0.15, mean + 0.5 * sd)
    else:
        cutoff = math.inf

    boundaries: list[int] = []
    last = 0
    for i in sorted(range(1, n), key=lambda k: -scores[k]):
        if scores[i] < cutoff:
            break
        boundaries.append(i)
    boundaries.sort()

    spans: list[TopicSpan] = []
    for b in [*boundaries, n]:
        chunk = segments[last:b]
        long_enough = len(chunk) >= min_topic_segments and chunk[-1].end_ms - chunk[0].start_ms >= min_topic_ms
        if spans and (not long_enough or b == last):
            prev = spans.pop()
            chunk = [s for s in segments if s.id in set(prev.segment_ids)] + chunk
        if chunk:
            spans.append(TopicSpan([s.id for s in chunk], chunk[0].start_ms, chunk[-1].end_ms))
        last = b
    # A too-short first topic merges forward.
    if len(spans) > 1:
        first = spans[0]
        if len(first.segment_ids) < min_topic_segments or first.end_ms - first.start_ms < min_topic_ms:
            second = spans[1]
            spans[0:2] = [TopicSpan(first.segment_ids + second.segment_ids, first.start_ms, second.end_ms)]
    return spans
