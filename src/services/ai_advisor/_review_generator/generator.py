"""``ReviewGenerator``: the two review phases and the insight extraction."""

from __future__ import annotations

from src.services.ai_advisor._review_generator.insights import InsightExtractionMixin
from src.services.ai_advisor._review_generator.questions import QuestionGenerationMixin
from src.services.ai_advisor._review_generator.review import ReviewGenerationMixin


class ReviewGenerator(QuestionGenerationMixin, ReviewGenerationMixin, InsightExtractionMixin):
    """Two-phase investment review: generate questions, then produce final review."""
