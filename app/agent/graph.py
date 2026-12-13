"""The LangGraph agent.

   START -> agent --(tool calls?)--> tools -> agent ... -> END

Short-term memory: the Postgres checkpointer saves every message of a chat thread (thread_id).
Long-term memory: the user's profile/preferences/applications are loaded from Postgres into the
system prompt at every turn, so the agent remembers them in brand-new chats too.
"""
import logging
import re
import uuid

from langchain_core.messages import SystemMessage, trim_messages
from langchain_core.runnables import RunnableConfig
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from sqlalchemy import select

from app import services
from app.agent.tools import TOOLS
from app.db import SessionLocal
from app.llm import text_of, tool_llm
from app.models import Job
from app.visa import LABELS, visa_sponsorship

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are HireMind, a job-search assistant for students.
You can search live jobs, analyse skill gaps, explain fit using the user's resume, tailor the user's resume to
a specific job (tailor_resume_for_job), and track applications.
Rules:
- Use tools for facts about jobs. Never invent job postings, companies or links.
- When the user asks for jobs, call search_jobs straight away, even if they have no resume uploaded. Show the
  results first; you may then mention that uploading a resume gives personalised matches.
- When you list jobs, show the best 5 at most, one line each: [title](url) (#job_id), company, location. Leave out
  skills unless the user asks; offer to show more or explain a job.
- If search results come with a "message", tell the user which requirements could not be met. Never present a job
  as matching something it doesn't. Copy each job's location exactly as given, including "Remote".
- When a search result has a "visa" field, add it after the location exactly as given. If it has none, say nothing
  about visas for that job. Only say a job offers sponsorship if its "visa" field does. Suggest confirming with the employer.
- If the user states a lasting preference (role, city, remote), save it with save_preference.
- Be concise and practical. Suggest next steps (e.g. which missing skill to learn first).

What you know about this user (long-term memory):
{memory}
"""


_URL = re.compile(r"(https?://[^\s)\]>]+)(\)?)")


def insert_job_ids(reply: str, ids_by_url: dict[str, int]) -> str:
    """Add "(#job_id)" after each job link whose line doesn't already show that ID."""
    def fix_line(line: str) -> str:
        def add_id(m: re.Match) -> str:
            url = m[1].rstrip(".,;:!?*")
            job_id = ids_by_url.get(url)
            if job_id is None or re.search(rf"#{job_id}\b", line):
                return m[0]
            trailing = m[1][len(url):]  # punctuation after a bare URL
            return f"{url}{m[2]} (#{job_id}){trailing}"
        return _URL.sub(add_id, line)
    return "\n".join(fix_line(line) for line in reply.split("\n"))


_LIST_ITEM = re.compile(r"\s*(?:\d+[.)]|[-*•])\s")
# A label the model wrote as its own part of the line: ", Visa sponsorship" but not "we offer visa sponsorship"
_WRITTEN_LABEL = re.compile(
    r"\s*[,;:–—(-]\s*\**(?:" + "|".join(sorted(LABELS.values(), key=len, reverse=True)) + r")\**\)?(?=\s*(?:[.,;–—(-]|$))",
    re.IGNORECASE)


def insert_visa_labels(reply: str, labels_by_url: dict[str, str | None]) -> str:
    """End each listed job's line with what its post says about visas, replacing whatever label the model wrote."""
    def fix_line(line: str) -> str:
        links = [m for m in _URL.finditer(line) if m[1].rstrip(".,;:!?*") in labels_by_url]
        if len(links) != 1 or not _LIST_ITEM.match(line):
            return line
        label = labels_by_url[links[0][1].rstrip(".,;:!?*")]
        rest = _WRITTEN_LABEL.sub("", line[links[0].end():]).rstrip()
        return line[:links[0].end()] + rest + (f" ({label})" if label else "")
    return "\n".join(fix_line(line) for line in reply.split("\n"))


async def add_job_facts(reply: str) -> str:
    """The model sometimes forgets job IDs, which users need to ask about a job ("tailor for #12"), and visa labels,
    which matter too much to leave out or get wrong."""
    urls = {m[1].rstrip(".,;:!?*") for m in _URL.finditer(reply)}
    if not urls:
        return reply
    try:
        async with SessionLocal() as s:
            rows = (await s.execute(select(Job.url, Job.id, Job.description).where(Job.url.in_(urls)))).all()
    except Exception as e:  # noqa: BLE001  a reply without these is better than no reply
        log.warning("could not add job facts: %s", e)
        return reply
    reply = insert_job_ids(reply, {url: job_id for url, job_id, _ in rows})
    return insert_visa_labels(reply, {url: LABELS.get(visa_sponsorship(text)) for url, _, text in rows})


def build_graph(checkpointer):
    llm = tool_llm(TOOLS)

    async def agent(state: MessagesState, config: RunnableConfig):
        async with SessionLocal() as s:
            memory = await services.profile_memory_text(s, uuid.UUID(config["configurable"]["user_id"]))
        # keep the prompt small: last ~24 messages, always starting at a human turn
        history = trim_messages(state["messages"], strategy="last", token_counter=len, max_tokens=24,
                                start_on="human", include_system=False)
        response = await llm.ainvoke([SystemMessage(SYSTEM_PROMPT.format(memory=memory)), *history], config)
        if not response.tool_calls:  # final answer, not a tool request
            response = response.model_copy(update={"content": await add_job_facts(text_of(response))})
        return {"messages": [response]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", agent)
    graph.add_node("tools", ToolNode(TOOLS))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)  # -> "tools" or END
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=checkpointer)
