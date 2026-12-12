"""The LangGraph agent.

   START -> agent --(tool calls?)--> tools -> agent ... -> END

Short-term memory: the Postgres checkpointer saves every message of a chat thread (thread_id).
Long-term memory: the user's profile/preferences/applications are loaded from Postgres into the
system prompt at every turn, so the agent remembers them in brand-new chats too.
"""
import uuid

from langchain_core.messages import SystemMessage, trim_messages
from langchain_core.runnables import RunnableConfig
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from app import services
from app.agent.tools import TOOLS
from app.db import SessionLocal
from app.llm import tool_llm

SYSTEM_PROMPT = """You are HireMind, a job-search assistant for students.
You can search live jobs, analyse skill gaps, explain fit using the user's resume, tailor the user's resume to
a specific job (tailor_resume_for_job), and track applications.
Rules:
- Use tools for facts about jobs. Never invent job postings, companies or links.
- When the user asks for jobs, call search_jobs straight away, even if they have no resume uploaded. Show the
  results first; you may then mention that uploading a resume gives personalised matches.
- When you list jobs, show the best 5 at most, one line each: [title](url) (#job_id), company, location. Leave out
  skills unless the user asks; offer to show more or explain a job.
- If the user states a lasting preference (role, city, remote), save it with save_preference.
- Be concise and practical. Suggest next steps (e.g. which missing skill to learn first).

What you know about this user (long-term memory):
{memory}
"""


def build_graph(checkpointer):
    llm = tool_llm(TOOLS)

    async def agent(state: MessagesState, config: RunnableConfig):
        async with SessionLocal() as s:
            memory = await services.profile_memory_text(s, uuid.UUID(config["configurable"]["user_id"]))
        # keep the prompt small: last ~24 messages, always starting at a human turn
        history = trim_messages(state["messages"], strategy="last", token_counter=len, max_tokens=24,
                                start_on="human", include_system=False)
        response = await llm.ainvoke([SystemMessage(SYSTEM_PROMPT.format(memory=memory)), *history], config)
        return {"messages": [response]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", agent)
    graph.add_node("tools", ToolNode(TOOLS))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)  # -> "tools" or END
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=checkpointer)
