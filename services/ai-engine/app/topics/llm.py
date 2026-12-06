"""Local LLM (llama.cpp, GGUF) for topic titles and cited summaries.

The model is loaded per job and released when the job ends (one model at a time, same rule as ASR).
Output is parsed as JSON; every summary statement must cite segment ids that belong to the topic --
statements with no valid citation are dropped, never kept uncited.
"""

import json
import logging
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from app.core.errors import EngineError

log = logging.getLogger(__name__)


class LlmLike(Protocol):
    def complete(self, system: str, user: str, max_tokens: int) -> str: ...


LlmFactory = Callable[[Path], LlmLike]


class LlamaCppLlm:
    def __init__(self, gguf_path: Path, n_ctx: int = 8192):
        try:
            from llama_cpp import Llama
        except ImportError as e:  # pragma: no cover - depends on the installed runtime
            raise EngineError("LLM_RUNTIME_MISSING", "The local language-model runtime is not installed") from e
        threads = max(1, (os.cpu_count() or 4) - 1)
        self._llm = Llama(model_path=str(gguf_path), n_ctx=n_ctx, n_threads=threads, verbose=False)

    def complete(self, system: str, user: str, max_tokens: int) -> str:
        r = self._llm.create_chat_completion(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            max_tokens=max_tokens,
            temperature=0.2,
            top_p=0.9,
            # Grammar-constrained decoding: the model can only emit JSON of the summary shape.
            response_format={"type": "json_object", "schema": SUMMARY_SCHEMA},
        )
        return r["choices"][0]["message"]["content"] or ""


def find_gguf(model_dir: Path) -> Path:
    files = sorted(model_dir.glob("*.gguf"))
    if not files:
        raise EngineError("MODEL_PACKAGE_INVALID", "The language model package contains no .gguf file")
    return files[0]


def make_llm(model_dir: Path) -> LlmLike:
    return LlamaCppLlm(find_gguf(model_dir))


SYSTEM_PROMPT = (
    "You summarise one topic from a recorded conversation. Use only facts stated in the transcript lines. "
    "Never add information. Every statement must cite the line ids it is based on. "
    "Write in {language}. Reply with JSON only, no other text, in this exact shape: "
    '{{"title": "short topic title", "statements": [{{"text": "one factual sentence", "segments": ["S1", "S3"]}}]}}'
)

SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "statements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "segments": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["text", "segments"],
            },
        },
    },
    "required": ["title", "statements"],
}

_LANG_NAMES = {"ar": "Arabic", "en": "English"}


def build_prompt(lines: list[tuple[str, str, str]], language: str) -> tuple[str, str]:
    """`lines` are (line id, speaker label, text). Returns (system, user)."""
    system = SYSTEM_PROMPT.format(language=_LANG_NAMES.get(language, "the transcript's main language"))
    body = "\n".join(f"[{lid}] {speaker}: {text}" for lid, speaker, text in lines)
    return system, f"Transcript lines:\n{body}\n\nReturn the JSON now. /no_think"


_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


def parse_summary(raw: str, valid_ids: dict[str, str]) -> dict:
    """Map the model's JSON to {"title", "statements": [{"text", "segmentIds"}]}; drop uncited statements.

    `valid_ids` maps short line ids ("S1") to real segment ids.
    """
    text = _THINK.sub("", raw)
    m = _JSON_BLOCK.search(text)
    if not m:
        raise EngineError("LLM_BAD_OUTPUT", "The language model did not return a usable summary")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise EngineError("LLM_BAD_OUTPUT", "The language model did not return a usable summary") from e
    title = str(data.get("title") or "").strip()[:200]
    statements = []
    for st in data.get("statements") or []:
        if not isinstance(st, dict):
            continue
        sentence = str(st.get("text") or "").strip()
        refs = st.get("segments") or []
        ids = []
        for r in refs if isinstance(refs, list) else []:
            key = str(r).strip().strip("[]")
            if key in valid_ids and valid_ids[key] not in ids:
                ids.append(valid_ids[key])
        if sentence and ids:
            statements.append({"text": sentence[:1000], "segmentIds": ids})
        elif sentence:
            log.info("dropped an uncited summary statement")
    if not title:
        raise EngineError("LLM_BAD_OUTPUT", "The language model returned no topic title")
    return {"title": title, "statements": statements}
