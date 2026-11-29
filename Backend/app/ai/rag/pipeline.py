"""Grounded answering over retrieved document chunks."""

from __future__ import annotations

from app.ai.prompts import INSUFFICIENT_INFO

from . import config

NO_ANSWER = INSUFFICIENT_INFO


def build_context(chunks: list[dict], max_chars: int | None = None) -> str:
    max_chars = max_chars or config.MAX_CONTEXT_CHARS
    parts: list[str] = []
    used = 0

    for index, chunk in enumerate(chunks, start=1):
        block = f"[{index}] {chunk['title']}\n{chunk['content']}"
        if parts and used + len(block) > max_chars:
            break
        parts.append(block)
        used += len(block)

    return "\n\n".join(parts)


def answer(
    user_id: int,
    query: str,
    top_k: int | None = None,
    document_ids: list[int] | None = None,
) -> dict:
    from app.ai.response_cache import response_cache

    from . import retriever, vector_store

    resolved_top_k = top_k or config.TOP_K
    key = response_cache.make_key(
        user_id,
        "rag",
        response_cache.normalize(query),
        vector_store.document_fingerprint(user_id),
        resolved_top_k,
        sorted(document_ids) if document_ids else None,
    )
    cached = response_cache.get(key)
    if cached is not None:
        return cached

    chunks = retriever.retrieve(
        user_id,
        query,
        top_k=resolved_top_k,
        document_ids=document_ids,
    )
    if not chunks:
        result = {"reply": NO_ANSWER, "sources": []}
        response_cache.set(key, result)
        return result

    context = build_context(chunks)

    from app.ai.chatbot.chat_service import get_reply
    from app.ai.chatbot.models import ChatMessage

    reply = get_reply(
        [ChatMessage(role="user", content=query)],
        context,
        mode="rag",
    )

    sources = [
        {
            "documentId": chunk["documentId"],
            "title": chunk["title"],
            "chunkIndex": chunk["chunkIndex"],
            "snippet": chunk["content"][:300],
            "score": round(chunk["score"], 4),
        }
        for chunk in chunks
    ]
    result = {"reply": reply, "sources": sources}
    response_cache.set(key, result)
    return result
