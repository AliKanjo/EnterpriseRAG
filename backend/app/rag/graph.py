"""The RAG workflow as a LangGraph graph.

validate -> analyze -> retrieve -> rerank -> (relevance gate)
    -> check_evidence (independent LLM judge) -> generate -> check_citations (quotes)
    -> verify_claims (LLM: do the quotes support the claims?) -> respond
Weak or insufficient evidence: rewrite_query -> retrieve ... once, then abstain.
Unverified answer: generate again with feedback once, then abstain.
check_evidence and verify_claims can be switched off; the graph then skips them.
"""

from langgraph.graph import END, START, StateGraph

from app.rag.nodes import RagNodes
from app.rag.state import RagState


def build_graph(nodes: RagNodes):
    graph = StateGraph(RagState)

    for name in (
        "validate", "analyze", "retrieve", "rerank", "rewrite_query", "check_evidence",
        "generate", "check_citations", "verify_claims", "respond", "abstain",
    ):
        graph.add_node(name, getattr(nodes, name))

    graph.add_edge(START, "validate")
    graph.add_conditional_edges("validate", nodes.after_validate, ["analyze", "abstain"])
    graph.add_edge("analyze", "retrieve")
    graph.add_edge("retrieve", "rerank")
    graph.add_conditional_edges(
        "rerank", nodes.after_rerank, ["check_evidence", "generate", "rewrite_query", "abstain"]
    )
    graph.add_edge("rewrite_query", "retrieve")
    graph.add_conditional_edges("check_evidence", nodes.after_evidence, ["generate", "rewrite_query", "abstain"])
    graph.add_edge("generate", "check_citations")
    graph.add_conditional_edges(
        "check_citations", nodes.after_citations, ["verify_claims", "respond", "generate", "abstain"]
    )
    graph.add_conditional_edges("verify_claims", nodes.after_verification, ["respond", "generate", "abstain"])
    graph.add_edge("respond", END)
    graph.add_edge("abstain", END)

    return graph.compile()
