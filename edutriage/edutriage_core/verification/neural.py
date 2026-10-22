"""Optional neural backend for verification.

This module MUST import cleanly even if transformers/torch are not installed.
All third-party imports are lazy (inside ``__init__`` or a scoring method) to
keep ``edutriage_core`` usable from scripts and notebooks without an ML stack.
"""

from __future__ import annotations

import logging
import math
import os
import re
from collections import OrderedDict
from copy import copy
from pathlib import Path

from edutriage_core.concurrency import MODEL_LOCK
from edutriage_core.retrieval.semantic import (
    LocalSentenceEncoder,
    checkpoint_fingerprint,
    cosine,
    normalise_vectors,
)
from edutriage_core.verification.lexical import LexicalVerifier
from edutriage_core.verification.types import (  # noqa: F401
    AnswerSupport,
    ClaimScore,
    PremiseVerdict,
    ScopeCheck,
)

logger = logging.getLogger(__name__)


def _torch_dtype(name: str):
    """The torch dtype for a configured precision; float32 keeps transformers' default."""
    if name == "float32":
        return None
    import torch

    return getattr(torch, name)


_scope_vector_cache: OrderedDict[tuple[str, str], tuple[tuple[float, ...], ...]] = OrderedDict()


class BackendUnavailable(Exception):
    """Raised when the neural backend's packages or weights are missing."""


class NeuralVerifier:
    """Neural verifier with a per-check lexical fallback.

    Local checkpoints must expose meaningful label names (for example
    ``entailment`` and ``contradiction``).  A generic ``LABEL_0`` checkpoint
    is not safe for research scoring, so that check remains lexical rather
    than silently assigning a label order.
    """

    backend_name = "neural"

    def __init__(
        self,
        model_dir: str,
        device: str = "cpu",
        *,
        scope_model_path: str | None = None,
        scope_nlp_model_path: str | None = None,
        scope_threshold: float = 0.8,
        strict: bool = False,
        scope_encoder=None,
        scope_nlp=None,
        claim_support_label_index: int | None = None,
        claim_support_input_format: str = "pair",
        claim_support_sentence_tokenizer_path: str | None = None,
        dtype: str = "float32",
    ) -> None:
        if claim_support_input_format not in {"pair", "minicheck"}:
            raise ValueError("claim_support_input_format must be pair or minicheck")
        if dtype not in {"float32", "float16", "bfloat16"}:
            raise ValueError("dtype must be float32, float16 or bfloat16")
        self.model_dir = model_dir
        self.device = device
        # fp16 on a 4 GB GPU is the proposal's plan (§8.1); precision changes scores slightly,
        # so it is recorded in the provenance and the frozen configuration identity.
        self.dtype = dtype
        self.strict = strict
        self.scope_threshold = scope_threshold
        self.claim_support_input_format = claim_support_input_format
        self._claim_support_adapter = None
        self.executed_checks: set[str] = set()
        self.neural_inference_checks: set[str] = set()
        self.fallback_checks: set[str] = set()
        self.scope_documents: tuple[str, ...] = ()
        self.scope_index = None
        self.model_artifacts: dict[str, str] = {}
        self.available: dict[str, bool] = {
            "claim_support": False,
            "answer_support": False,
            "premise_check": False,
            "scope_check": False,
        }
        self._lexical = LexicalVerifier()

        # Try to lazy import transformers
        try:
            import transformers  # noqa: F401
        except Exception as exc:
            raise BackendUnavailable("transformers not available") from exc

        if not model_dir or not os.path.exists(model_dir):
            raise BackendUnavailable(f"model directory missing: {model_dir}")

        # Try to load sub-models if they exist.  Loading is local-only: model
        # paths are supplied by configuration and no weights are downloaded at
        # runtime.
        nli_path = os.path.join(model_dir, "nli")
        claim_path = os.path.join(model_dir, "claim_support")

        if os.path.exists(nli_path):
            try:
                # Load NLI model if possible (best effort)
                from transformers import AutoModelForSequenceClassification, AutoTokenizer

                self._nli_tokenizer = AutoTokenizer.from_pretrained(nli_path, local_files_only=True)
                self._nli_model = AutoModelForSequenceClassification.from_pretrained(
                    nli_path, local_files_only=True, trust_remote_code=False, dtype=_torch_dtype(dtype)
                ).to(device)
                self._nli_model.eval()
                self._nli_entailment_index = _label_index(self._nli_model.config, "entail")
                self._nli_contradiction_index = _label_index(self._nli_model.config, "contradict")
                indices = {
                    self._nli_entailment_index,
                    self._nli_contradiction_index,
                    _label_index(self._nli_model.config, "neutral"),
                }
                is_three_way = None not in indices and len(indices) == 3
                self.available["answer_support"] = self._nli_entailment_index is not None and is_three_way
                self.available["premise_check"] = self._nli_contradiction_index is not None and is_three_way
                self.model_artifacts["nli"] = checkpoint_fingerprint(nli_path)
                if not self.available["answer_support"]:
                    logger.warning("NLI checkpoint has no entailment label; answer support stays lexical.")
                if not self.available["premise_check"]:
                    logger.warning("NLI checkpoint has no contradiction label; premise checks stay lexical.")
            except Exception as e:
                logger.warning("Failed to load NLI model: %s", e)
                self.available["premise_check"] = False
                self.available["answer_support"] = False
        else:
            self.available["premise_check"] = False
            self.available["answer_support"] = False

        if os.path.exists(claim_path):
            try:
                from transformers import AutoModelForSequenceClassification, AutoTokenizer

                self._claim_tokenizer = AutoTokenizer.from_pretrained(
                    claim_path,
                    local_files_only=True,
                    trust_remote_code=False,
                    **({"use_fast": True} if claim_support_input_format == "minicheck" else {}),
                )
                self._claim_model = AutoModelForSequenceClassification.from_pretrained(
                    claim_path,
                    local_files_only=True,
                    trust_remote_code=False,
                    dtype=_torch_dtype(dtype),
                ).to(device)
                self._claim_model.eval()
                self._claim_support_index = (
                    _explicit_label_index(self._claim_model.config, claim_support_label_index)
                    if claim_support_label_index is not None
                    else _support_label_index(self._claim_model.config)
                )
                if claim_support_input_format == "minicheck":
                    if claim_support_label_index is not None and claim_support_label_index != 1:
                        raise ValueError("MiniCheck-RoBERTa's documented supported class is index 1")
                    splitter, tokenizer_hash = _local_claim_sentence_tokenizer(
                        claim_support_sentence_tokenizer_path
                    )
                    self._claim_support_index = _explicit_label_index(self._claim_model.config, 1)
                    self._claim_support_adapter = MiniCheckSupportScorer(
                        self._claim_tokenizer,
                        self._claim_model,
                        splitter,
                        sentence_tokenizer_sha256=tokenizer_hash,
                    )
                    self.model_artifacts["claim_sentence_tokenizer"] = tokenizer_hash
                self.available["claim_support"] = self._claim_support_index is not None
                self.model_artifacts["claim_support"] = checkpoint_fingerprint(claim_path)
                if not self.available["claim_support"]:
                    logger.warning(
                        "Claim-support checkpoint has no supported/entailment label; using lexical checks."
                    )
            except Exception as e:
                logger.warning("Failed to load claim support model: %s", e)
                self.available["claim_support"] = False
        else:
            self.available["claim_support"] = False

        self._scope_encoder = scope_encoder
        self._scope_nlp = scope_nlp
        try:
            if self._scope_encoder is None:
                self._scope_encoder = LocalSentenceEncoder(
                    scope_model_path or str(Path(model_dir) / "embedding"),
                    device=device,
                    query_instruction="",
                )
            if self._scope_nlp is None:
                nlp_path = Path(scope_nlp_model_path or str(Path(model_dir) / "scope_nlp"))
                if not nlp_path.is_dir():
                    raise BackendUnavailable(f"Local spaCy scope model is missing: {nlp_path}")
                import spacy

                self._scope_nlp = spacy.load(nlp_path, exclude=["ner"])
                self.model_artifacts["scope_nlp"] = checkpoint_fingerprint(nlp_path)
            self.available["scope_check"] = True
        except Exception as exc:
            logger.warning("Semantic scope checking unavailable: %s", exc)
            self.available["scope_check"] = False
        if strict and not all(self.available.values()):
            missing = ", ".join(name for name, present in self.available.items() if not present)
            raise BackendUnavailable(f"Research verification requires all neural checks; missing: {missing}")

    @property
    def scope_models(self) -> tuple[str | None, str | None]:
        """The (embedding, spaCy) model digests a scope index must have been built with."""
        encoder = getattr(self, "_scope_encoder", None)
        artifacts = getattr(self, "model_artifacts", {}) or {}
        return getattr(encoder, "model_sha256", None), artifacts.get("scope_nlp")

    def for_scope(self, documents: list[str], scope_index=None) -> NeuralVerifier:
        """Per-run execution state; loaded read-only model weights are shared.

        ``scope_index`` is the corpus's precomputed scope index; it must have been
        built with this verifier's embedding and spaCy models.
        """
        if scope_index is not None and (
            scope_index.meta.get("embedding_sha256") != getattr(self._scope_encoder, "model_sha256", None)
            or scope_index.meta.get("scope_nlp_sha256") != self.model_artifacts.get("scope_nlp")
        ):
            raise BackendUnavailable("The scope index was built with different embedding or spaCy models")
        scoped = copy(self)
        scoped.scope_index = scope_index
        scoped.scope_documents = tuple(documents)
        scoped.executed_checks = set()
        scoped.neural_inference_checks = set()
        scoped.fallback_checks = set()
        return scoped

    def _record(self, name: str, *, inferred: bool = False) -> None:
        if not hasattr(self, "executed_checks"):
            self.executed_checks = set()
            self.neural_inference_checks = set()
            self.fallback_checks = set()
        self.executed_checks.add(name)
        if inferred:
            self.neural_inference_checks.add(name)

    def _fallback(self, name: str, *args):
        self._record(name)
        self.fallback_checks.add(name)
        if getattr(self, "strict", False):
            raise BackendUnavailable(f"Research check {name} could not execute with its neural backend")
        return getattr(self._lexical, name)(*args)

    def claim_support(self, sentence: str, chunk_text: str, chunk_id: int, sentence_index: int) -> ClaimScore:
        if self.available.get("claim_support"):
            if not sentence.strip() or not chunk_text.strip():
                self._record("claim_support")
                return ClaimScore(sentence_index, chunk_id, False, 0.0)
            native_format = getattr(self, "claim_support_input_format", "pair") == "minicheck"
            if native_format:
                try:
                    score = self._claim_support_adapter(chunk_text, sentence)
                except Exception as exc:
                    logger.warning("Native MiniCheck inference failed: %s", exc)
                    score = None
            else:
                score = _pair_probability(
                    self._claim_tokenizer,
                    self._claim_model,
                    premise=chunk_text,
                    hypothesis=sentence,
                    positive_index=self._claim_support_index,
                )
            if score is None:
                return self._fallback("claim_support", sentence, chunk_text, chunk_id, sentence_index)
            self._record("claim_support", inferred=True)
            return ClaimScore(
                sentence_index=sentence_index,
                chunk_id=chunk_id,
                supported=score > 0.5 if native_format else score >= 0.5,
                support_score=score,
            )
        return self._fallback("claim_support", sentence, chunk_text, chunk_id, sentence_index)

    def answer_support(self, question: str, answer: str, evidence: list[str]) -> AnswerSupport:
        if self.available.get("answer_support"):
            hypothesis = f"The answer to {question} is {answer}"
            if not evidence:
                self._record("answer_support")
                return AnswerSupport(score=0.0, hypothesis=hypothesis, supported=False)
            scores = []
            for passage in evidence:
                score = _pair_probability(
                    self._nli_tokenizer,
                    self._nli_model,
                    premise=passage,
                    hypothesis=hypothesis,
                    positive_index=self._nli_entailment_index,
                )
                if score is None:
                    return self._fallback("answer_support", question, answer, evidence)
                scores.append(score)
            self._record("answer_support", inferred=True)
            score = max(scores)
            return AnswerSupport(score=score, hypothesis=hypothesis, supported=score >= 0.5)
        return self._fallback("answer_support", question, answer, evidence)

    def premise_check(self, statements: list[str], evidence: list[tuple[int, str]]) -> PremiseVerdict:
        if self.available.get("premise_check"):
            if not statements or not evidence:
                self._record("premise_check")
                return PremiseVerdict(False, tuple(statements), None, 0.0)
            best_score = 0.0
            best_chunk_id: int | None = None
            scored_any = False
            for statement in statements:
                for chunk_id, passage in evidence:
                    score = _pair_probability(
                        self._nli_tokenizer,
                        self._nli_model,
                        premise=passage,
                        hypothesis=statement,
                        positive_index=self._nli_contradiction_index,
                    )
                    if score is None:
                        return self._fallback("premise_check", statements, evidence)
                    scored_any = True
                    if score > best_score:
                        best_score = score
                        best_chunk_id = chunk_id
            if not scored_any:
                return self._fallback("premise_check", statements, evidence)
            self._record("premise_check", inferred=True)
            return PremiseVerdict(
                contradicted=best_score >= 0.5,
                statements=tuple(statements),
                contradicting_chunk_id=best_chunk_id if best_score >= 0.5 else None,
                confidence=best_score,
            )
        return self._fallback("premise_check", statements, evidence)

    def scope_check(self, answer: str, in_scope_vocabulary: set[str], glossary: set[str]) -> ScopeCheck:
        if self.available.get("scope_check"):
            try:
                checker = SemanticScopeChecker(
                    self._scope_encoder,
                    self._scope_nlp,
                    threshold=self.scope_threshold,
                    scope_documents=self.scope_documents,
                    index=getattr(self, "scope_index", None),
                    require_index=getattr(self, "strict", False),
                )
                result = checker.check(answer, in_scope_vocabulary, glossary)
                self._record("scope_check", inferred=checker.inferred)
                return result
            except Exception as exc:
                if getattr(self, "strict", False):
                    raise BackendUnavailable(f"Semantic scope check failed: {exc}") from exc
                logger.warning("Semantic scope check failed: %s", exc)
        return self._fallback("scope_check", answer, in_scope_vocabulary, glossary)

    def provenance(self) -> dict:
        encoder = getattr(self, "_scope_encoder", None)
        encoder_info = encoder.provenance() if callable(getattr(encoder, "provenance", None)) else None
        return {
            "backend": self.backend_name,
            "device": getattr(self, "device", "cpu"),
            "dtype": getattr(self, "dtype", "float32"),
            "available_checks": list(self.active_checks),
            "executed_checks": sorted(getattr(self, "executed_checks", ())),
            "neural_inference_checks": sorted(getattr(self, "neural_inference_checks", ())),
            "fallback_checks": sorted(getattr(self, "fallback_checks", ())),
            "model_artifacts": dict(getattr(self, "model_artifacts", {})),
            "claim_support": (
                self._claim_support_adapter.provenance()
                if getattr(self, "_claim_support_adapter", None) is not None
                else {
                    "input_format": getattr(self, "claim_support_input_format", "pair"),
                    "serialization": "tokenizer_premise_hypothesis_pair",
                    "positive_index": getattr(self, "_claim_support_index", None),
                }
            ),
            "scope": {
                "backend": "spacy_noun_phrases_embedding_cosine"
                if self.available.get("scope_check")
                else "lexical",
                "threshold": self.scope_threshold,
                "encoder": encoder_info,
                "executed": "scope_check" in getattr(self, "executed_checks", ()),
                "index": (
                    self.scope_index.provenance() if getattr(self, "scope_index", None) is not None else None
                ),
                "semantic_similarity": bool(
                    self.available.get("scope_check")
                    and "scope_check" in getattr(self, "executed_checks", ())
                    and "scope_check" not in getattr(self, "fallback_checks", ())
                ),
            },
        }

    @property
    def active_checks(self) -> tuple[str, ...]:
        """Names of checks that are genuinely using a local neural model."""
        return tuple(name for name, available in self.available.items() if available)


def _local_claim_sentence_tokenizer(path: str | None):
    """Load only pinned, non-pickle English Punkt parameters; never download."""
    if not path:
        raise BackendUnavailable("MiniCheck needs a configured local English punkt_tab directory")
    root = Path(path)
    directory = (
        root if (root / "abbrev_types.txt").is_file() else root / "tokenizers" / "punkt_tab" / "english"
    )
    if not directory.is_dir():
        raise BackendUnavailable("MiniCheck's local English punkt_tab parameters are missing")
    from edutriage_core.verification.punkt import load_punkt_splitter

    digest = checkpoint_fingerprint(directory)
    return load_punkt_splitter(directory), digest


class MiniCheckSupportScorer:
    """Native released MiniCheck-RoBERTa serialization and document chunking.

    The official non-generative model receives one string containing document,
    one EOS, then the unsplit claim. A RoBERTa pair encoding inserts a different
    separator pattern. Context is grouped by complete sentence/token counts,
    preserving newline markers, before taking maximum class-one support.
    Source: https://github.com/Liyan06/MiniCheck/blob/main/minicheck/inference.py
    This implements its input protocol, not a claim of measured model parity.
    """

    def __init__(self, tokenizer, model, sentence_split, *, sentence_tokenizer_sha256=None):
        if not isinstance(getattr(tokenizer, "eos_token", None), str) or not tokenizer.eos_token:
            raise ValueError("MiniCheck requires the checkpoint tokenizer's nonempty eos_token")
        labels = int(getattr(model.config, "num_labels", 0) or len(list(_label_items(model.config))))
        if labels != 2:
            raise ValueError("MiniCheck-RoBERTa requires a binary classifier with supported class index 1")
        if not callable(sentence_split):
            raise ValueError("MiniCheck requires a pinned local sentence tokenizer")
        self.tokenizer = tokenizer
        self.model = model
        self.sentence_split = sentence_split
        self.sentence_tokenizer_sha256 = sentence_tokenizer_sha256
        self.chunk_tokens = 400
        self.max_length = 512

    def document_chunks(self, document: str) -> list[str]:
        with MODEL_LOCK:
            return self._document_chunks(document)

    def _document_chunks(self, document: str) -> list[str]:
        sentences = []
        for index, block in enumerate(document.split("\n")):
            if index:
                sentences.append("\n")
            sentences.extend(self.sentence_split(block))
        sentences = sentences or [""]
        chunks, current, tokens = [], [], 0
        for sentence in sentences:
            count = len(
                self.tokenizer(
                    sentence,
                    padding=False,
                    add_special_tokens=False,
                    max_length=self.max_length,
                    truncation=True,
                )["input_ids"]
            )
            if tokens + count > self.chunk_tokens:
                chunks.append(" ".join(current))
                current, tokens = [sentence], count
            else:
                current.append(sentence)
                tokens += count
        if current:
            chunks.append(" ".join(current))
        return [chunk for value in chunks if (chunk := value.replace(" \n ", "\n").strip())]

    def serialized_chunks(self, document: str, claim: str) -> list[str]:
        return [chunk + self.tokenizer.eos_token + claim for chunk in self.document_chunks(document)]

    def __call__(self, document: str, claim: str) -> float | None:
        if not document.strip() or not claim.strip():
            return 0.0
        scores = []
        for text in self.serialized_chunks(document, claim):
            score = _single_sequence_probability(
                self.tokenizer, self.model, text=text, positive_index=1, max_length=self.max_length
            )
            if score is None:
                return None
            scores.append(score)
        return max(scores, default=0.0)

    def provenance(self):
        return {
            "input_format": "minicheck",
            "implementation": "minicheck_roberta_native_input_v1",
            "serialization": "document_eos_claim_single_sequence",
            "positive_index": 1,
            "chunk_tokens": self.chunk_tokens,
            "max_length": self.max_length,
            "aggregation": "max_document_chunk_support",
            "claim_sentence_split": False,
            "sentence_tokenizer_sha256": self.sentence_tokenizer_sha256,
            "overlong_sentence_policy": "retain_then_tokenizer_truncate_like_official",
            "numerical_parity_validated": False,
        }


def _single_sequence_probability(tokenizer, model, *, text, positive_index: int, max_length: int):
    """One serialized sequence; do not accidentally invoke tokenizer pair mode."""
    try:
        import torch

        with MODEL_LOCK, torch.no_grad():
            inputs = tokenizer(
                [text], max_length=max_length, truncation=True, padding=True, return_tensors="pt"
            )
            if getattr(model, "device", None) is not None:
                if hasattr(inputs, "to"):
                    inputs = inputs.to(model.device)
                else:
                    inputs = {name: value.to(model.device) for name, value in inputs.items()}
            probability = float(torch.softmax(model(**inputs).logits[0], dim=-1)[positive_index].item())
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError("MiniCheck returned an invalid probability")
        return probability
    except Exception as exc:
        logger.warning("Native MiniCheck inference failed: %s", exc)
        return None


class SemanticScopeChecker:
    """Proposal scope rule: noun-phrase lemmas OR cosine >= threshold.

    The spaCy pipeline and embedding encoder are supplied explicitly and only
    loaded from local checkpoints by ``NeuralVerifier``. References contain
    scoped vocabulary, glossary terms, and noun phrases from the scoped text.
    """

    def __init__(
        self,
        encoder,
        nlp,
        *,
        threshold: float = 0.8,
        scope_documents: tuple[str, ...] = (),
        index=None,
        require_index: bool = False,
    ) -> None:
        if not 0 < threshold <= 1:
            raise ValueError("Scope cosine threshold must be in (0, 1]")
        if encoder is None or nlp is None:
            raise BackendUnavailable("Semantic scope needs a local encoder and spaCy model")
        self.encoder = encoder
        self.nlp = nlp
        self.threshold = threshold
        self.scope_documents = scope_documents
        self.index = index
        self.require_index = require_index
        self.inferred = False

    def _phrases(self, text: str) -> list[tuple[str, str]]:
        with MODEL_LOCK:
            doc = self.nlp(text)
        phrases = []
        for span in doc.noun_chunks:
            tokens = [token for token in span if not token.is_stop and not token.is_punct]
            lemma = " ".join((token.lemma_ or token.text).lower() for token in tokens).strip()
            phrase = " ".join(token.text for token in tokens).strip()
            if lemma and phrase:
                phrases.append((lemma, phrase))
        return phrases

    def _lemmas(self, texts: list[str]) -> set[str]:
        with MODEL_LOCK:
            docs = list(
                self.nlp.pipe(texts, batch_size=64) if hasattr(self.nlp, "pipe") else map(self.nlp, texts)
            )
        return {
            " ".join(
                (token.lemma_ or token.text).lower()
                for token in doc
                if not token.is_stop and not token.is_punct
            ).strip()
            for doc in docs
        } - {""}

    def _references(self, references: list[str]) -> tuple[tuple[float, ...], ...]:
        import hashlib
        import json

        identity = getattr(self.encoder, "model_sha256", None)
        digest = hashlib.sha256(json.dumps(references, ensure_ascii=False).encode("utf-8")).hexdigest()
        key = (str(identity), digest) if identity else None
        if key is not None and key in _scope_vector_cache:
            _scope_vector_cache.move_to_end(key)
            return _scope_vector_cache[key]
        vectors = normalise_vectors(self.encoder.encode(references), expected_count=len(references))
        if key is not None:
            _scope_vector_cache[key] = vectors
            _scope_vector_cache.move_to_end(key)
            while len(_scope_vector_cache) > 8:
                _scope_vector_cache.popitem(last=False)
        return vectors

    def check(self, answer: str, vocabulary: set[str], glossary: set[str]) -> ScopeCheck:
        phrases = self._phrases(answer)
        if not phrases:
            return ScopeCheck(0.0, (), len(vocabulary))
        if self.index is not None:
            indexed = self._indexed_check(phrases, vocabulary, glossary)
            if indexed is not None:
                return indexed
        if self.require_index:
            raise BackendUnavailable(
                "Research scope checks need a scope index holding every in-scope chunk (build_semantic_index)"
            )
        reference_terms = {term.strip() for term in vocabulary | glossary if term.strip()}
        for document in self.scope_documents:
            reference_terms.update(phrase for _, phrase in self._phrases(document))
        references = sorted(reference_terms)
        if not references:
            raise BackendUnavailable("No in-scope textbook or glossary reference terms were supplied")
        reference_lemmas = self._lemmas(references)
        candidates = [
            (lemma, phrase)
            for lemma, phrase in phrases
            if lemma not in reference_lemmas and not all(term in reference_lemmas for term in lemma.split())
        ]
        if not candidates:
            return ScopeCheck(0.0, (), len(vocabulary))
        reference_vectors = self._references(references)
        candidate_vectors = normalise_vectors(
            self.encoder.encode([phrase for _, phrase in candidates]), expected_count=len(candidates)
        )
        self.inferred = True
        outside = [
            phrase
            for (_, phrase), vector in zip(candidates, candidate_vectors, strict=True)
            if max(cosine(vector, reference) for reference in reference_vectors) < self.threshold
        ]
        return ScopeCheck(len(outside) / len(phrases), tuple(sorted(set(outside))), len(vocabulary))

    def _indexed_check(self, phrases, vocabulary: set[str], glossary: set[str]) -> ScopeCheck | None:
        """The same check over a precomputed scope index: same references, lemmas and vectors.

        Returns None when an in-scope chunk is not indexed.  Reference terms the
        index lacks are lemmatised and embedded here, exactly as without an index.
        """
        import numpy

        index = self.index
        document_ids = index.ids_for_documents(self.scope_documents)
        if document_ids is None:
            return None
        terms = sorted({term.strip() for term in vocabulary | glossary if term.strip()})
        term_ids, missing = index.ids_for_terms(terms)
        self.missing_terms = len(missing)
        ids = numpy.unique(numpy.concatenate([document_ids, numpy.asarray(term_ids, dtype=numpy.int64)]))
        if not len(ids) and not missing:
            raise BackendUnavailable("No in-scope textbook or glossary reference terms were supplied")
        reference_lemmas = ({index.lemmas[i] for i in ids.tolist()} | self._lemmas(missing)) - {""}
        candidates = [
            (lemma, phrase)
            for lemma, phrase in phrases
            if lemma not in reference_lemmas and not all(term in reference_lemmas for term in lemma.split())
        ]
        if not candidates:
            return ScopeCheck(0.0, (), len(vocabulary))
        candidate_texts = [phrase for _, phrase in candidates]
        candidate_vectors = numpy.asarray(
            normalise_vectors(self.encoder.encode(candidate_texts), expected_count=len(candidate_texts))
        )
        best = index.max_similarity(ids, candidate_vectors)
        if missing:
            extra = numpy.asarray(
                normalise_vectors(self.encoder.encode(missing), expected_count=len(missing))
            )
            best = numpy.maximum(best, (extra @ candidate_vectors.T).max(axis=0))
        self.inferred = True
        outside = [
            phrase
            for (_, phrase), score in zip(candidates, best.tolist(), strict=True)
            if min(1.0, score) < self.threshold
        ]
        return ScopeCheck(len(outside) / len(phrases), tuple(sorted(set(outside))), len(vocabulary))


def _label_index(config, keyword: str) -> int | None:
    """Return the index whose checkpoint label contains ``keyword``."""
    for index, label in _label_items(config):
        words = re.findall(r"[a-z]+", str(label).lower())
        if any(word in {"not", "non", "no"} for word in words):
            continue
        if any(word.startswith(keyword) for word in words):
            return int(index)
    return None


def _explicit_label_index(config, index: int) -> int:
    labels = int(getattr(config, "num_labels", 0) or len(list(_label_items(config))))
    if labels < 2 or isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < labels:
        raise ValueError("Configured positive claim-support label index is outside checkpoint labels")
    return index


def _support_label_index(config) -> int | None:
    """Find a positive label for a claim-support classifier."""
    positive_words = ("entail", "support", "factual", "true", "yes")
    negative_words = ("not", "un", "contra", "false", "no")
    items = list(_label_items(config))
    if len(items) < 2:
        return None
    for index, label in items:
        words = re.findall(r"[a-z]+", str(label).lower())
        if any(word.startswith(prefix) for word in words for prefix in negative_words):
            continue
        if any(word.startswith(prefix) for word in words for prefix in positive_words):
            return int(index)
    return None


def _label_items(config):
    """Yield ``(index, label)`` pairs from either Hugging Face label mapping."""
    label2id = getattr(config, "label2id", {}) or {}
    if label2id:
        yield from ((int(index), label) for label, index in label2id.items())
        return
    id2label = getattr(config, "id2label", {}) or {}
    yield from ((int(index), label) for index, label in id2label.items())


def _pair_probability(
    tokenizer, model, *, premise: str, hypothesis: str, positive_index: int | None
) -> float | None:
    """Probability that ``premise`` supports the labelled ``hypothesis``."""
    if positive_index is None or not premise or not hypothesis:
        return None
    try:
        import torch

        with MODEL_LOCK, torch.no_grad():
            inputs = tokenizer(premise, hypothesis, return_tensors="pt", truncation=True, max_length=512)
            if hasattr(inputs, "to") and getattr(model, "device", None) is not None:
                inputs = inputs.to(model.device)
            logits = model(**inputs).logits[0]
            probability = torch.softmax(logits, dim=-1)[positive_index].item()
        probability = float(probability)
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            raise ValueError("Classifier returned a nonfinite or invalid probability")
        return round(probability, 6)
    except Exception as exc:  # pragma: no cover - depends on optional local model runtime
        logger.warning("Neural verifier inference failed; falling back to lexical verification: %s", exc)
        return None
