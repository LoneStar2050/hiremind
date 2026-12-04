"""Answer-quality evaluation for the 'Why am I a good fit?' RAG feature.

eval/rag_questions.jsonl, one per line:
  {"user_id": "<uuid of a test user with a resume>", "job_id": 123, "question": "Why am I a good fit?"}

Scores: LLM-as-a-judge (faithfulness, relevance, citations) always; RAGAS faithfulness if installed
(pip install -r requirements-eval.txt).  Run:  python -m eval.run_rag_eval
"""
import asyncio
import json
import statistics
import uuid
from pathlib import Path

from app.db import SessionLocal, engine
from app.extraction import extract_structured
from app.schemas import JudgeScore
from app.services import fit_answer

QUESTIONS = Path(__file__).parent / "rag_questions.jsonl"
JUDGE_SYSTEM = ("You are a strict grader. Given a question, the sources, and an answer, score the answer. "
                "Faithfulness: are all claims supported by the sources? Relevance: does it answer the question? "
                "Citations: do the [J#]/[R#] tags point to sources that actually support the claims?")


async def judge(question: str, contexts: list[str], answer: str) -> JudgeScore:
    sources = "\n\n".join(contexts)
    return await extract_structured(JudgeScore, JUDGE_SYSTEM, [],
                                    f"QUESTION:\n{question}\n\nSOURCES:\n{sources}\n\nANSWER:\n{answer}")


def ragas_scores(samples: list[dict]):
    try:
        from ragas import EvaluationDataset, evaluate
        from ragas.llms import LangchainLLMWrapper
        from ragas.metrics import Faithfulness

        from app.llm import primary_model
        ds = EvaluationDataset.from_list(samples)
        return evaluate(dataset=ds, metrics=[Faithfulness()], llm=LangchainLLMWrapper(primary_model()))
    except ImportError:
        return "ragas not installed (pip install -r requirements-eval.txt)"
    except Exception as e:  # noqa: BLE001  RAGAS changes its API often - check its docs for your version
        return f"ragas failed: {e}"


async def main():
    rows = [json.loads(line) for line in QUESTIONS.read_text().splitlines() if line.strip()]
    scores, samples = [], []
    async with SessionLocal() as s:
        for row in rows:
            res = await fit_answer(s, uuid.UUID(row["user_id"]), row["job_id"], row["question"])
            score = await judge(row["question"], res["contexts"], res["answer"])
            scores.append(score)
            samples.append({"user_input": row["question"], "response": res["answer"],
                            "retrieved_contexts": res["contexts"]})
            print(f"job {row['job_id']}: faith={score.faithfulness} rel={score.relevance} "
                  f"cites={score.citations_ok} - {score.reason[:80]}")
    await engine.dispose()
    if scores:
        print("\nLLM judge averages:",
              f"faithfulness={statistics.mean(s.faithfulness for s in scores):.2f}",
              f"relevance={statistics.mean(s.relevance for s in scores):.2f}",
              f"citations_ok={sum(s.citations_ok for s in scores)}/{len(scores)}")
        print("RAGAS:", ragas_scores(samples))


if __name__ == "__main__":
    asyncio.run(main())
