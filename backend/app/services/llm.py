"""Step 5 of RAG: give Claude the retrieved chunks and stream back a grounded answer."""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Protocol

import anthropic

from app.config import get_settings
from app.services.vectorstore import Hit

SYSTEM_PROMPT = """You answer questions about the user's uploaded documents.

Each turn you receive numbered excerpts inside <sources> tags, retrieved by semantic search, \
followed by the user's question.

- Base your answer on the sources. Cite them inline with their numbers, like [1] or [2][3], \
right after the claim they support.
- If the sources don't contain the answer, say so plainly and, if useful, say what the \
documents do cover. Don't fill gaps from general knowledge unless the user asks you to, and \
label it clearly when you do.
- Earlier turns may give context for follow-up questions, but only the current sources are \
available to cite.
- Answer in Markdown. Be direct; match the length to the question."""


def build_user_message(question: str, hits: list[Hit]) -> str:
    """Wrap retrieved chunks in XML-ish tags so Claude can tell sources apart from the question."""
    if not hits:
        sources = "<sources>\n(no matching excerpts were found)\n</sources>"
    else:
        parts = []
        for i, h in enumerate(hits, start=1):
            page = f' page="{h.page}"' if h.page is not None else ""
            parts.append(f'<source index="{i}" file="{h.filename}"{page}>\n{h.text}\n</source>')
        sources = "<sources>\n" + "\n".join(parts) + "\n</sources>"
    return f"{sources}\n\nQuestion: {question}"


class LLM(Protocol):
    def stream_answer(
        self, question: str, hits: list[Hit], history: list[dict]
    ) -> AsyncIterator[str]: ...


class ClaudeLLM:
    def __init__(self, model: str, effort: str, max_tokens: int):
        # Reads ANTHROPIC_API_KEY from the environment.
        self._client = anthropic.AsyncAnthropic()
        self._model = model
        self._effort = effort
        self._max_tokens = max_tokens

    async def stream_answer(
        self, question: str, hits: list[Hit], history: list[dict]
    ) -> AsyncIterator[str]:
        messages = [*history, {"role": "user", "content": build_user_message(question, hits)}]

        async with self._client.messages.stream(
            model=self._model,
            max_tokens=self._max_tokens,
            system=SYSTEM_PROMPT,
            messages=messages,
            # Effort controls how much Claude thinks before answering (Haiku 5.5 defaults
            # to "medium"). Set explicitly so it's easy to tune via CLAUDE_EFFORT.
            output_config={"effort": self._effort},
        ) as stream:
            async for text in stream.text_stream:
                yield text
            final = await stream.get_final_message()

        if final.stop_reason == "refusal":
            yield "\n\n_The model declined to answer this request._"
        elif final.stop_reason == "max_tokens":
            yield "\n\n_(Answer truncated: reached the output limit.)_"


@lru_cache
def get_llm() -> LLM:
    s = get_settings()
    return ClaudeLLM(s.claude_model, s.claude_effort, s.claude_max_tokens)
