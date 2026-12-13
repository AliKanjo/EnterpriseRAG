"""The RAG workflow as a LangGraph graph.

validate -> analyze -> retrieve -> rerank -> (evidence check)
    enough evidence  -> generate -> check_citations -> (valid?) -> respond
    weak evidence    -> rewrite_query -> retrieve ... (at most one retry) -> abstain
    invalid citations -> generate again (at most once) -> abstain
"""

from langgraph.graph import END, START, StateGraph

from app.rag.nodes import RagNodes
from app.rag.state import RagState


def build_graph(nodes: RagNodes):
    graph = StateGraph(RagState)

    graph.add_node("validate", nodes.validate)
    graph.add_node("analyze", nodes.analyze)
    graph.add_node("retrieve", nodes.retrieve)
    graph.add_node("rerank", nodes.rerank)
    graph.add_node("rewrite_query", nodes.rewrite_query)
    graph.add_node("generate", nodes.generate)
    graph.add_node("check_citations", nodes.check_citations)
    graph.add_node("respond", nodes.respond)
    graph.add_node("abstain", nodes.abstain)

    graph.add_edge(START, "validate")
    graph.add_conditional_edges("validate", nodes.after_validate, ["analyze", "abstain"])
    graph.add_edge("analyze", "retrieve")
    graph.add_edge("retrieve", "rerank")
    graph.add_conditional_edges("rerank", nodes.after_rerank, ["generate", "rewrite_query", "abstain"])
    graph.add_edge("rewrite_query", "retrieve")
    graph.add_edge("generate", "check_citations")
    graph.add_conditional_edges("check_citations", nodes.after_citations, ["respond", "generate", "abstain"])
    graph.add_edge("respond", END)
    graph.add_edge("abstain", END)

    return graph.compile()
