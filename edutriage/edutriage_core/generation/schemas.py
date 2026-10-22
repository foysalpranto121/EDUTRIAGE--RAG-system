"""
JSON schemas for the generator's constrained outputs (proposal §5.2).

llama.cpp can constrain decoding to a JSON schema, so the 3B model always
returns something the pipeline can parse.  Every schema here is also a plain
Python dictionary, so the same definitions are reused for validation in tests
and as documentation.
"""

from __future__ import annotations

from typing import Any

# Bounds keep a looping 3B model from running into max_tokens mid-object: the
# grammar closes an array or string at its limit, so the JSON always completes.
# A smoke run hit exactly that: one draft repeated a citation-only sentence
# until the 512-token cap and left unparseable JSON.
MAX_SENTENCES = 4
MAX_CITATIONS = 3
MAX_TEXT = 300
MAX_REASON = 400

_TEXT: dict[str, Any] = {"type": "string", "maxLength": MAX_TEXT}
_REASON: dict[str, Any] = {"type": "string", "maxLength": MAX_REASON}

# A citation is a chunk id from the passages the generator was given.
_CITATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "chunk_id": {"type": "integer"},
        "support_score": {"type": "number"},
    },
    "required": ["chunk_id", "support_score"],
    "additionalProperties": False,
}

_SENTENCE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": _TEXT,
        "citations": {"type": "array", "items": _CITATION_SCHEMA, "maxItems": MAX_CITATIONS},
    },
    "required": ["text", "citations"],
    "additionalProperties": False,
}

#: The structured draft: a short answer plus 2-4 explanation sentences.
DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "short_answer": _TEXT,
        "explanation": {"type": "array", "items": _SENTENCE_SCHEMA, "maxItems": MAX_SENTENCES},
    },
    "required": ["short_answer", "explanation"],
    "additionalProperties": False,
}

#: The premise check: the question's presuppositions as declarative statements.
PRESUPPOSITION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "statements": {
            "type": "array",
            "items": _TEXT,
            "maxItems": 3,
        }
    },
    "required": ["statements"],
    "additionalProperties": False,
}

#: A repair rewrite: the same shape as a draft, with the action that was taken.
REPAIR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "short_answer": _TEXT,
        "explanation": {"type": "array", "items": _SENTENCE_SCHEMA, "maxItems": MAX_SENTENCES},
        "removed_sentence_indexes": {
            "type": "array",
            "items": {"type": "integer"},
            "maxItems": MAX_SENTENCES,
        },
    },
    "required": ["short_answer", "explanation"],
    "additionalProperties": False,
}

#: The Self-Refine / Self-RAG self-critique (no external verifier).
SELF_CRITIQUE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_correct": {"type": "boolean"},
        "critique": _REASON,
        "revised_short_answer": _TEXT,
    },
    "required": ["is_correct", "critique", "revised_short_answer"],
    "additionalProperties": False,
}

#: The self-critique ablation (proposal §7.2): the generator checks its own
#: answer and each numbered explanation sentence, in place of the external
#: verifiers.
SELF_VERIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer_correct": {"type": "boolean"},
        "unsupported_sentence_indexes": {
            "type": "array",
            "items": {"type": "integer"},
            "maxItems": MAX_SENTENCES,
        },
        "reason": _REASON,
    },
    "required": ["answer_correct", "unsupported_sentence_indexes"],
    "additionalProperties": False,
}

#: The Self-RAG reflection tokens.
REFLECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "relevant": {"type": "boolean"},
        "support": {"type": "boolean"},
        "useful": {"type": "boolean"},
        "reason": _REASON,
    },
    "required": ["relevant", "support", "useful"],
    "additionalProperties": False,
}

#: The LLM-as-triager ablation: the model picks the action itself.
TRIAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "failure_type": {
            "type": "string",
            "enum": [
                "none",
                "retrieval_miss",
                "grounding_failure",
                "compositional_gap",
                "partial_hallucination",
                "false_premise",
                "scope_drift",
                "out_of_syllabus",
            ],
        },
        "action": {
            "type": "string",
            "enum": [
                "accept",
                "re_retrieve",
                "reground",
                "decompose",
                "repair_claims",
                "correct_premise",
                "rescope",
                "defer",
            ],
        },
        "reason": _REASON,
    },
    "required": ["failure_type", "action"],
    "additionalProperties": False,
}

#: The decomposition action: at most two sub-questions.
DECOMPOSITION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sub_questions": {"type": "array", "items": _TEXT, "maxItems": 2},
    },
    "required": ["sub_questions"],
    "additionalProperties": False,
}

ALL_SCHEMAS: dict[str, dict[str, Any]] = {
    "draft": DRAFT_SCHEMA,
    "presupposition": PRESUPPOSITION_SCHEMA,
    "repair": REPAIR_SCHEMA,
    "self_critique": SELF_CRITIQUE_SCHEMA,
    "self_verify": SELF_VERIFY_SCHEMA,
    "reflection": REFLECTION_SCHEMA,
    "triage": TRIAGE_SCHEMA,
    "decomposition": DECOMPOSITION_SCHEMA,
}
