"""Teacher insights (plan §7.3 teacher section).

Counts what the class asked, which misconceptions keep coming back and what
got deferred.  The frontend type is ``Insights``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import User
from apps.common.permissions import role_required

from .models import Question
from .models import Response as TutorResponse

Role = User.Role
CanTeach = role_required(Role.TEACHER)


class InsightItemSerializer(serializers.Serializer):
    label = serializers.CharField()
    count = serializers.IntegerField()
    detail = serializers.CharField(allow_blank=True, required=False)


class OutcomeByDaySerializer(serializers.Serializer):
    date = serializers.DateField()
    answered = serializers.IntegerField()
    premise_corrected = serializers.IntegerField()
    deferred = serializers.IntegerField()


class InsightsSerializer(serializers.Serializer):
    totals = serializers.DictField()
    misconceptions = InsightItemSerializer(many=True)
    deferred_topics = InsightItemSerializer(many=True)
    outcomes_by_day = OutcomeByDaySerializer(many=True)


def _questions_for(request) -> list[Question]:
    """The teacher's students' questions, or every question when there is no institution."""
    questions = Question.objects.select_related(
        "conversation__student",
        "run__response",
        "run__response__nearest_lesson",
    )
    institution = getattr(request.user, "institution", "")
    if institution:
        questions = questions.filter(conversation__student__institution=institution)
    return list(questions)


class InsightsViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """GET /insights/ – totals, recurring misconceptions, deferred topics, outcomes per day."""

    permission_classes = [CanTeach]
    serializer_class = InsightsSerializer

    def list(self, request):
        questions = _questions_for(request)

        totals = Counter({"questions": 0, "answered": 0, "premise_corrected": 0, "deferred": 0})
        misconceptions: dict[str, dict] = {}
        deferred_topics: dict[str, dict] = {}
        by_day: dict[str, Counter] = defaultdict(Counter)

        for question in questions:
            totals["questions"] += 1
            try:
                response = question.run.response
            except Exception:
                continue
            outcome = response.outcome
            if outcome in totals:
                totals[outcome] += 1

            day = question.created_at.date().isoformat()
            if outcome in ("answered", "premise_corrected", "deferred"):
                by_day[day][outcome] += 1

            if outcome == TutorResponse.Outcome.PREMISE_CORRECTED:
                statement = (response.premise_statement or "Unlabelled misconception").strip()
                entry = misconceptions.setdefault(
                    statement, {"label": statement, "count": 0, "detail": response.premise_correction or ""}
                )
                entry["count"] += 1
            elif outcome == TutorResponse.Outcome.DEFERRED:
                lesson = response.nearest_lesson
                if lesson is not None:
                    label = f"{lesson.chapter.number}. {lesson.chapter.title} — {lesson.title}"
                    detail = response.deferral_message or ""
                else:
                    label = question.text.strip()[:80]
                    detail = response.deferral_message or ""
                entry = deferred_topics.setdefault(label, {"label": label, "count": 0, "detail": detail})
                entry["count"] += 1

        start = timezone.now().date() - timedelta(days=13)
        outcomes_by_day = []
        day = start
        while day <= timezone.now().date():
            key = day.isoformat()
            counter = by_day.get(key, Counter())
            outcomes_by_day.append(
                {
                    "date": key,
                    "answered": counter.get("answered", 0),
                    "premise_corrected": counter.get("premise_corrected", 0),
                    "deferred": counter.get("deferred", 0),
                }
            )
            day += timedelta(days=1)

        return Response(
            {
                "totals": {
                    "questions": totals["questions"],
                    "answered": totals["answered"],
                    "premise_corrected": totals["premise_corrected"],
                    "deferred": totals["deferred"],
                },
                "misconceptions": sorted(
                    misconceptions.values(), key=lambda item: (-item["count"], item["label"])
                )[:10],
                "deferred_topics": sorted(
                    deferred_topics.values(), key=lambda item: (-item["count"], item["label"])
                )[:10],
                "outcomes_by_day": outcomes_by_day,
            }
        )
