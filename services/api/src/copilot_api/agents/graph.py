"""The LangGraph workflow: explicit typed transitions, no free-form agent chatter.

guard → classify ─┬─ brief ─┬─ clarify (interrupt) → brief
                  │         └─ retrieve ─┬─ design ──┐
                  │                      └─ content ─┴→ quality ─┬─ content (≤2 revisions)
                  │                                              ├─ answer (cannot fix)
                  │                                              └─ propose → await_approval (interrupt)
                  │                                                  ├─ approve → execute → handoff
                  │                                                  ├─ request_changes → brief
                  │                                                  ├─ reissue (expired) → propose
                  │                                                  └─ reject → rejected
                  ├─ list_projects / save_preference / answer / refuse → END
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from . import nodes as n
from .state import CopilotState


def build_graph(checkpointer):
    g = StateGraph(CopilotState)
    for name in ["guard", "classify", "brief", "clarify", "retrieve", "design", "content", "quality", "propose",
                 "await_approval", "execute", "handoff", "rejected", "answer", "refuse", "list_projects",
                 "save_preference"]:
        g.add_node(name, getattr(n, name))
    g.add_edge(START, "guard")
    g.add_edge("guard", "classify")
    g.add_conditional_edges("classify", n.route_intent,
                            ["brief", "list_projects", "save_preference", "answer", "refuse"])
    g.add_conditional_edges("brief", n.route_after_brief, ["clarify", "retrieve", "answer"])
    g.add_edge("clarify", "brief")
    # Design and content are independent given the brief and the selected template: run them concurrently.
    g.add_edge("retrieve", "design")
    g.add_edge("retrieve", "content")
    g.add_edge("design", "quality")
    g.add_edge("content", "quality")
    g.add_conditional_edges("quality", n.route_after_quality, ["propose", "content", "answer"])
    g.add_edge("propose", "await_approval")
    g.add_conditional_edges("await_approval", n.route_after_approval, ["execute", "brief", "propose", "rejected"])
    g.add_edge("execute", "handoff")
    for end in ["handoff", "rejected", "answer", "refuse", "list_projects", "save_preference"]:
        g.add_edge(end, END)
    return g.compile(checkpointer=checkpointer)
