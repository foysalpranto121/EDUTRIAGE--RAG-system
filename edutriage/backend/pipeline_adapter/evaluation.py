"""Offline independent evaluation, isolated from the pipeline's own verifier.

AlignScore's released checkpoint contains a RoBERTa encoder and learned
three-way head. We load those weights locally with weights_only=True, avoiding
the upstream trainer's obsolete Lightning dependency and executable pickle.
The per-claim score is max entailment over 200-word evidence chunks.
Reference: https://github.com/yuh-zha/AlignScore (nli_sp uses class zero).
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from edutriage_core.artifacts import ResearchConfigurationError, artifact_identity
from edutriage_core.metrics import judge
from edutriage_core.metrics.faithfulness import flesch_kincaid_grade, score_faithfulness


class LocalAlignScore:
    def __init__(self, checkpoint: str | Path, base_model: str | Path):
        if not Path(checkpoint).is_file() or not Path(base_model).is_dir():
            raise ResearchConfigurationError("Independent AlignScore checkpoint and local RoBERTa files are required")
        import torch
        from transformers import AutoModel, AutoTokenizer

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(str(base_model), local_files_only=True)
        self.encoder = AutoModel.from_pretrained(str(base_model), local_files_only=True)
        checkpoint_data = torch.load(str(checkpoint), map_location="cpu", weights_only=True)
        state = checkpoint_data.get("state_dict", checkpoint_data)
        encoder_state = {key.removeprefix("base_model."): value for key, value in state.items()
                         if key.startswith("base_model.")}
        self.encoder.load_state_dict(encoder_state, strict=True)
        self.head = torch.nn.Linear(self.encoder.config.hidden_size, 3)
        self.head.load_state_dict({key.removeprefix("tri_layer."): value for key, value in state.items()
                                  if key.startswith("tri_layer.")}, strict=True)
        self.encoder.eval()
        self.head.eval()
        self.artifact = artifact_identity(checkpoint)

    def __call__(self, context: str, claim: str) -> float:
        words = context.split()
        chunks = [" ".join(words[index:index + 200]) for index in range(0, len(words), 200)]
        if not chunks or not claim.strip():
            return 0.0
        scores = []
        for chunk in chunks:
            inputs = self.tokenizer(chunk, claim, return_tensors="pt", truncation=True, max_length=512)
            with self.torch.inference_mode():
                encoded = self.encoder(**inputs)
                scores.append(float(self.torch.softmax(self.head(encoded.pooler_output), dim=-1)[0, 0].item()))
        return max(scores)

    def provenance(self) -> dict:
        return {"backend": "alignscore", "implementation": "local_nli_head_chunk_max",
                "checkpoint": self.artifact, "independent": True, "threshold": 0.5}


@lru_cache(maxsize=1)
def get_faithfulness_scorer():
    if settings.EVALUATION_FAITHFULNESS_BACKEND == "disabled":
        return None
    if settings.EVALUATION_FAITHFULNESS_BACKEND != "alignscore":
        raise ResearchConfigurationError("Unknown independent faithfulness backend")
    return LocalAlignScore(settings.EVALUATION_ALIGN_CHECKPOINT, settings.EVALUATION_ALIGN_BASE_MODEL)


def evaluate_correctness(predicted: str, item, *, strict: bool = False) -> tuple[bool, str, str]:
    from pipeline_adapter.nli import get_nli_scorer

    reference = judge.gold_text(item.gold_answer, item.gold_option or None, item.options or None)
    if strict and reference and judge.normalise(predicted) == judge.normalise(reference):
        return True, "rule", "normalized-exact"
    scorer = get_nli_scorer()
    if strict:
        if scorer is None:
            raise ResearchConfigurationError("Independent evaluation NLI checkpoint is unavailable")
        if not reference.strip():
            # No gold answer cannot be silently graded as a normal wrong answer.
            raise ResearchConfigurationError("Released research answer has no gold reference")
        correct = bool(scorer(f"The answer is {predicted.strip()}.", reference))
        return correct, "nli", "independent-nli-entailment"
    correct, source = judge.judge_correctness(
        predicted, item.gold_answer, item.gold_option or None, item.options or None, nli_scorer=scorer
    )
    return correct, source, "nli-entailment" if source == "nli" else "rule-overlap-0.6"


def evaluate_response(response, documents, *, strict: bool = False) -> dict:
    scorer = get_faithfulness_scorer()
    if strict and scorer is None:
        raise ResearchConfigurationError("An independent faithfulness evaluator is required")
    text = " ".join([response.short_answer] + [s.get("text", "") for s in response.explanation])
    grade = flesch_kincaid_grade(text)
    result = {"flesch_kincaid_grade": grade if grade is None or math.isfinite(grade) else None,
              "readability_method": "flesch_kincaid_vowel_group_approximation"}
    if scorer is not None and response.released:
        result.update(score_faithfulness(response.explanation, {d.chunk_id: d.text for d in documents}, scorer))
        result["faithfulness_evaluator"] = scorer.provenance()
    return result
