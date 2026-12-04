"""RAG for 'Why am I a good fit?' style questions, grounded in the job post + the user's resume, with sources."""
import re

import numpy as np
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import settings
from app.embeddings import aembed, aembed_query
from app.llm import chat_llm, text_of

RAG_SYSTEM = (
    "You are a career assistant. Answer ONLY from the numbered sources. Sources starting with J are from the "
    "job post, sources starting with R are from the candidate's resume. After every claim, cite the source "
    "like [J2] or [R1]. Be specific and honest: also mention requirements the resume does not show. "
    "If the sources don't contain the answer, say so."
)

_splitter = RecursiveCharacterTextSplitter(chunk_size=settings.rag_chunk_size,
                                           chunk_overlap=settings.rag_chunk_overlap)


def _chunks(job, resume_text: str) -> list[dict]:
    job_doc = f"{job.title} at {job.company or ''} ({job.location or 'location n/a'}).\n{job.description or ''}"
    out = [{"id": f"J{i}", "source": "job", "text": c} for i, c in enumerate(_splitter.split_text(job_doc), 1)]
    out += [{"id": f"R{i}", "source": "resume", "text": c}
            for i, c in enumerate(_splitter.split_text(resume_text or ""), 1)]
    return out


def _select(chunks: list[dict], sims: np.ndarray, k: int) -> list[dict]:
    order = list(np.argsort(-sims))
    picked: list[int] = []
    for src in ("job", "resume"):  # always include the best 2 chunks from each side
        picked += [i for i in order if chunks[i]["source"] == src][:2]
    for i in order:
        if len(picked) >= k:
            break
        if i not in picked:
            picked.append(i)
    return [chunks[i] for i in sorted(set(picked), key=lambda i: -sims[i])]


async def answer_fit(question: str, job, resume_text: str, k: int = 6) -> dict:
    chunks = _chunks(job, resume_text)
    q = await aembed_query(question)
    m = await aembed([c["text"] for c in chunks])
    picked = _select(chunks, m @ q, k)

    context = "\n\n".join(f"[{c['id']}] ({c['source']}) {c['text']}" for c in picked)
    msg = await chat_llm().ainvoke([SystemMessage(RAG_SYSTEM),
                                    HumanMessage(f"Question: {question}\n\nSources:\n{context}")])
    answer = text_of(msg)
    cited = set(re.findall(r"\[([JR]\d+)\]", answer))
    return {
        "answer": answer,
        "sources": [c for c in picked if c["id"] in cited] or picked,
        "contexts": [c["text"] for c in picked],  # used by the evaluation scripts
    }
