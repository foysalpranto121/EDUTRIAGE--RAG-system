"""
Prompt builders for the generator (proposal §5.2).

The prompts are deliberately explicit: a 3B model follows a clear instruction
better than a clever one, and the paper's numbers depend on the prompts being
the same for every system that shares the generator (proposal §7.1, "every
baseline uses the same generator, corpus, chunking and retriever").
"""

from __future__ import annotations

from .schemas import (
    DRAFT_SCHEMA,
    DECOMPOSITION_SCHEMA,
    PRESUPPOSITION_SCHEMA,
    REFLECTION_SCHEMA,
    REPAIR_SCHEMA,
    SELF_CRITIQUE_SCHEMA,
    TRIAGE_SCHEMA,
)

SYSTEM_DRAFT = (
    "You are a careful school tutor. You answer ONLY from the textbook passages you are "
    "given. Every explanation sentence must cite the chunk id it came from. If the "
    "passages do not answer the question, say so instead of guessing."
)

SYSTEM_PRESUPPOSITION = (
    "You rewrite a student's question into the declarative statements it presupposes. "
    "Output only the statements, one per line, in the JSON object you are asked for."
)

SYSTEM_REPAIR = (
    "You repair a school tutor's draft answer using the textbook passages you are given. "
    "You change only what the instruction asks you to change, and you keep every citation "
    "that is still supported."
)

SYSTEM_CRITIQUE = (
    "You are reviewing a school tutor's answer. You are honest about its problems and "
    "you propose a corrected short answer when the original one is wrong."
)

SYSTEM_TRIAGE = (
    "You are a diagnostic classifier for a school tutor. You look at the signals and you "
    "name the single failure type and the single corrective action that fits best."
)


def _passage_block(passages: list[dict]) -> str:
    """Render the retrieved passages the generator may cite."""
    lines = []
    for passage in passages:
        lines.append(f"[chunk {passage['chunk_id']}]")
        lines.append(passage["text"].strip())
        lines.append("")
    return "\n".join(lines).strip()


def build_draft_messages(question: str, passages: list[dict]) -> list[dict[str, str]]:
    """The structured draft (proposal §5.2, "Structured draft")."""
    user = (
        f"Textbook passages:\n\n{_passage_block(passages)}\n\n"
        f"Student question: {question}\n\n"
        "Write the answer. Give a one-line short answer, then 2 to 4 explanation "
        "sentences. Every explanation sentence must cite the chunk id it is supported "
        "by, and the support score between 0 and 1."
    )
    return [
        {"role": "system", "content": SYSTEM_DRAFT},
        {"role": "user", "content": user},
    ]


def build_presupposition_messages(question: str) -> list[dict[str, str]]:
    """The premise check's rewrite step (proposal §5.2, "Premise check")."""
    user = (
        f"Student question: {question}\n\n"
        "List the statements this question takes for granted, as plain declarative "
        "sentences. For example, the question 'Why does the Moon make its own light?' "
        "presupposes 'The Moon makes its own light.' Give at most three statements. "
        "If the question presupposes nothing, give an empty list."
    )
    return [
        {"role": "system", "content": SYSTEM_PRESUPPOSITION},
        {"role": "user", "content": user},
    ]


def build_repair_messages(action: str, question: str, passages: list[dict], draft: dict) -> list[dict[str, str]]:
    """A repair rewrite for one of the seven corrective actions."""
    instructions = {
        "reground": (
            "The answer is not supported by the passages. Answer again using only the "
            "sentences of the passages that support it, and drop anything else."
        ),
        "repair_claims": (
            "Some explanation sentences are not supported by the passages. Rewrite the "
            "answer so that every remaining sentence is supported, and drop the "
            "unsupported ones. List the indexes of the sentences you dropped."
        ),
        "correct_premise": (
            "The question takes a false assumption for granted. Say what the textbook "
            "says instead, give the textbook fact with its citation, and then answer the "
            "corrected question."
        ),
        "rescope": (
            "The answer uses ideas that are outside what the student has studied. Say the "
            "same thing using only the in-scope passages and simple words."
        ),
    }
    instruction = instructions.get(
        action,
        "Improve the answer so that it is supported by the textbook passages.",
    )
    user = (
        f"Textbook passages:\n\n{_passage_block(passages)}\n\n"
        f"Student question: {question}\n\n"
        f"Current answer: {draft.get('short_answer', '')}\n"
        f"Current explanation: {_render_sentences(draft.get('explanation', []))}\n\n"
        f"Task: {instruction}"
    )
    return [
        {"role": "system", "content": SYSTEM_REPAIR},
        {"role": "user", "content": user},
    ]


def build_self_critique_messages(question: str, passages: list[dict], draft: dict) -> list[dict[str, str]]:
    """The Self-Refine / Self-RAG self-critique (no external verifier)."""
    user = (
        f"Textbook passages:\n\n{_passage_block(passages)}\n\n"
        f"Student question: {question}\n\n"
        f"Current answer: {draft.get('short_answer', '')}\n"
        f"Current explanation: {_render_sentences(draft.get('explanation', []))}\n\n"
        "Is this answer correct and supported by the passages? Say what is wrong with "
        "it, and give a corrected short answer."
    )
    return [
        {"role": "system", "content": SYSTEM_CRITIQUE},
        {"role": "user", "content": user},
    ]


def build_reflection_messages(question: str, passage: dict, draft: dict) -> list[dict[str, str]]:
    """The Self-RAG reflection tokens for one passage."""
    user = (
        f"Student question: {question}\n\n"
        f"Passage [chunk {passage['chunk_id']}]: {passage['text'].strip()}\n\n"
        f"Answer: {draft.get('short_answer', '')}\n\n"
        "Is the passage relevant to the question? Does it support the answer? Is the "
        "answer useful to the student? Answer with the three flags and a short reason."
    )
    return [
        {"role": "system", "content": SYSTEM_CRITIQUE},
        {"role": "user", "content": user},
    ]


def build_decomposition_messages(question: str) -> list[dict[str, str]]:
    """The decomposition action: at most two sub-questions."""
    user = (
        f"Student question: {question}\n\n"
        "Break this into at most two simpler questions that together answer it. "
        "Give only the sub-questions."
    )
    return [
        {"role": "system", "content": SYSTEM_PRESUPPOSITION},
        {"role": "user", "content": user},
    ]


def build_triage_messages(signals: dict, question: str) -> list[dict[str, str]]:
    """The LLM-as-triager ablation."""
    rendered = "\n".join(f"- {name}: {value}" for name, value in sorted(signals.items()))
    user = (
        f"Student question: {question}\n\n"
        f"Signals from the pipeline:\n{rendered}\n\n"
        "Name the failure type and the corrective action that fits these signals best."
    )
    return [
        {"role": "system", "content": SYSTEM_TRIAGE},
        {"role": "user", "content": user},
    ]


def _render_sentences(sentences: list[dict]) -> str:
    lines = []
    for sentence in sentences:
        citations = ", ".join(str(citation.get("chunk_id")) for citation in sentence.get("citations", []))
        lines.append(f"- {sentence.get('text', '')} [chunks: {citations}]")
    return "\n".join(lines) if lines else "- (none)"


#: The schema that belongs to each prompt builder, so the pipeline can ask for
#: the right constrained output without repeating the mapping.
SCHEMA_FOR_PROMPT = {
    "draft": DRAFT_SCHEMA,
    "presupposition": PRESUPPOSITION_SCHEMA,
    "repair": REPAIR_SCHEMA,
    "self_critique": SELF_CRITIQUE_SCHEMA,
    "reflection": REFLECTION_SCHEMA,
    "triage": TRIAGE_SCHEMA,
    "decomposition": DECOMPOSITION_SCHEMA,
}
