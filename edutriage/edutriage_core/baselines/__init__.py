"""
The nine baselines of proposal Table 4.

Every baseline uses the same generator, corpus, chunking and retriever as
EduTriage; they differ only in their control logic (proposal section 7.1).
That is what makes the comparison fair, and it is why they all live in this
package and share the helpers in ``common.py``.

| Key | System | Control logic |
| --- | --- | --- |
| B1 | Closed-book | No retrieval. |
| B2 | Naive RAG | Dense top-5, single pass. |
| B3 | Advanced RAG | Gated hybrid retrieval and reranking, single pass. |
| B4 | Self-Refine + RAG | Three rounds of self-feedback. |
| B5 | Self-RAG | Reflection with the same 3B model. |
| B6 | CRAG, corpus-only | Retrieval evaluator; web search replaced by re-retrieval. |
| B7 | Adaptive-RAG | Complexity router: no retrieval / single step / multi step. |
| B8 | MAIN-RAG | Training-free multi-agent document filtering. |
| B9 | Generic triage | EduTriage without the three education-specific types and actions. |

Every module exposes ``run_<name>(pipeline_input, trace_sink, fast, runtime)``
so that the Django registry can treat them like the mock pipeline.
"""

from __future__ import annotations

from .b1_closed_book import run_b1_closed_book
from .b2_naive_rag import run_b2_naive_rag
from .b3_advanced_rag import run_b3_advanced_rag
from .b4_self_refine import run_b4_self_refine
from .b5_self_rag import run_b5_self_rag
from .b6_crag import run_b6_crag
from .b7_adaptive_rag import run_b7_adaptive_rag
from .b8_main_rag import run_b8_main_rag
from .b9_generic_triage import run_b9_generic_triage

BASELINES = {
    "B1": run_b1_closed_book,
    "B2": run_b2_naive_rag,
    "B3": run_b3_advanced_rag,
    "B4": run_b4_self_refine,
    "B5": run_b5_self_rag,
    "B6": run_b6_crag,
    "B7": run_b7_adaptive_rag,
    "B8": run_b8_main_rag,
    "B9": run_b9_generic_triage,
}

__all__ = [
    "BASELINES",
    "run_b1_closed_book",
    "run_b2_naive_rag",
    "run_b3_advanced_rag",
    "run_b4_self_refine",
    "run_b5_self_rag",
    "run_b6_crag",
    "run_b7_adaptive_rag",
    "run_b8_main_rag",
    "run_b9_generic_triage",
]
