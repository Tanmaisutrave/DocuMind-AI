"""Pydantic schemas for AI summaries, insights, suggested questions, and multi-document comparison."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


SummaryType = Literal["brief", "detailed", "executive"]


class SummaryRequest(BaseModel):
    """Request payload for document summarization."""

    summary_type: SummaryType = "brief"
    regenerate: bool = False


class SummaryResponse(BaseModel):
    """Generated or cached AI summary for a PDF document."""

    document_id: str
    original_filename: str
    summary_type: SummaryType
    summary: str
    limitations_note: str | None = None
    model: str
    cached: bool = False
    generated_at: datetime


class InsightsRequest(BaseModel):
    """Request payload for structured insights extraction."""

    regenerate: bool = False


class InsightFinding(BaseModel):
    """Structured finding with verified source page provenance."""

    title: str
    description: str
    category: str
    page_numbers: list[int] = Field(default_factory=list)


class InsightsResponse(BaseModel):
    """Structured insights and topics extracted from a PDF document."""

    document_id: str
    original_filename: str
    main_topics: list[str]
    keywords: list[str]
    findings: list[InsightFinding]
    key_facts: list[str]
    conclusions: list[str]
    named_entities: list[str]
    dates_and_numbers: list[str]
    limitations_note: str | None = None
    model: str
    cached: bool = False
    generated_at: datetime


class SuggestedQuestionsRequest(BaseModel):
    """Request payload for generating document-specific suggested questions."""

    regenerate: bool = False


class SuggestedQuestionItem(BaseModel):
    """Single categorized suggested question answerable from the PDF."""

    id: str | int
    question: str
    category: str


class SuggestedQuestionsResponse(BaseModel):
    """List of categorized suggested questions for a document."""

    document_id: str
    original_filename: str
    questions: list[SuggestedQuestionItem]
    model: str
    cached: bool = False


class DocumentCompareRequest(BaseModel):
    """Request payload for comparing two or more indexed documents."""

    document_ids: list[str] = Field(..., min_length=2, max_length=10)
    comparison_question: str = Field(..., min_length=3, max_length=2000)
    top_k_per_doc: int = Field(default=4, ge=1, le=10)

    @field_validator("document_ids")
    @classmethod
    def check_unique_docs(cls, value: list[str]) -> list[str]:
        """Deduplicate document IDs and require at least two distinct documents."""
        cleaned: list[str] = []
        for item in value:
            doc_id = item.strip()
            if doc_id and doc_id not in cleaned:
                cleaned.append(doc_id)
        if len(cleaned) < 2:
            raise ValueError("At least two distinct document_ids are required for comparison.")
        return cleaned

    @field_validator("comparison_question")
    @classmethod
    def check_question(cls, value: str) -> str:
        """Ensure comparison question is non-empty."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("comparison_question must not be empty.")
        return cleaned


class ComparisonCitation(BaseModel):
    """Verified citation referencing a specific document and 1-indexed PDF page."""

    document_id: str
    original_filename: str
    page_number: int
    chunk_id: int
    relevant_excerpt: str


class ComparisonSimilarity(BaseModel):
    """Shared theme or finding supported by multiple documents."""

    point: str
    supporting_documents: list[str] = Field(default_factory=list)
    citations: list[ComparisonCitation] = Field(default_factory=list)


class ComparisonDifference(BaseModel):
    """Divergence or contrast across the compared documents."""

    point: str
    details: str
    citations: list[ComparisonCitation] = Field(default_factory=list)


class ComparisonFinding(BaseModel):
    """Document-attributed finding from the comparison."""

    title: str
    description: str
    document_id: str
    original_filename: str
    page_numbers: list[int] = Field(default_factory=list)


class ComparisonContradiction(BaseModel):
    """Explicit contradiction supported directly by conflicting document excerpts."""

    description: str
    citations: list[ComparisonCitation] = Field(default_factory=list)


class DocumentCompareResponse(BaseModel):
    """Structured multi-document comparison response with source citations."""

    comparison_question: str
    compared_documents: list[dict[str, str]]
    overview: str
    main_topics: list[str]
    similarities: list[ComparisonSimilarity]
    differences: list[ComparisonDifference]
    important_findings: list[ComparisonFinding]
    contradictions: list[ComparisonContradiction]
    conclusions: list[str]
    citations: list[ComparisonCitation]
    model: str
    insufficient_context: bool = False
