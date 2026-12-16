"""Public API contracts. The generated TypeScript client is built from these models."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class APIError(StrictModel):
    code: str = Field(description="Stable machine-readable error code")
    message: str
    retryable: bool
    retry_after_seconds: int | None = None


class ErrorEnvelope(StrictModel):
    error: APIError


class HealthLive(StrictModel):
    status: Literal["ok"]


class HealthReady(StrictModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, bool]


class TenderReadStatus(StrEnum):
    not_read = "not_read"
    queued = "queued"
    fetching_pdf = "fetching_pdf"
    reading_attachments = "reading_attachments"
    ocr = "ocr"
    analysing = "analysing"
    ready = "ready"
    incomplete = "incomplete"
    retrying = "retrying"
    failed = "failed"


class TenderSummary(StrictModel):
    bid_number: str
    b_id: str | None
    title: str
    category: str | None
    quantity: int | None
    ministry: str | None
    department: str | None
    end_at: datetime | None
    is_open: bool
    read_status: TenderReadStatus


class TenderFeedResponse(StrictModel):
    product_counts: dict[str, int] | None = None
    items: list[TenderSummary]
    next_cursor: str | None
    catalog_version: int
    last_refreshed_at: datetime | None


class SearchRequest(StrictModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    limit: int = Field(default=50, ge=1, le=50)
    start_analysis: bool = False


class SearchCandidate(StrictModel):
    bid_number: str
    b_id: str | None
    title: str
    category: str | None
    quantity: int | None
    ministry: str | None
    department: str | None
    end_at: datetime | None
    hybrid_score: float
    read_status: TenderReadStatus


class AnalysisJobStart(StrictModel):
    job_id: str
    job_token: str = Field(description="Returned exactly once. Store it in SecureStore.")
    status: Literal["processing"]
    batch_start: int
    batch_end: int
    max_candidates: int


class SearchResponse(StrictModel):
    catalog_version: int
    took_ms: int
    candidates: list[SearchCandidate]
    analysis_job: AnalysisJobStart | None


class AnalysisJobStatus(StrEnum):
    processing = "processing"
    batch_ready = "batch_ready"
    complete = "complete"


class AnalysisCandidate(StrictModel):
    bid_number: str
    search_position: int
    hybrid_score: float
    title: str
    state: TenderReadStatus
    in_current_batch: bool
    # Additive fields let a client revalidate a saved shortlist without ranking again.
    is_open: bool | None = None
    listing_revision: str | None = None


class AnalysisJob(StrictModel):
    job_id: str
    status: AnalysisJobStatus
    batch_start: int
    batch_end: int
    ready_count: int
    processed_count: int
    max_candidates: int
    total_candidates: int
    expires_at: datetime
    candidates: list[AnalysisCandidate]
    accepts_search_intent: bool | None = None


class TriState(StrEnum):
    yes = "yes"
    no = "no"
    unknown = "unknown"


class SellerPreferences(StrictModel):
    """Processed transiently in memory for one ranking call. Never persisted or logged."""

    search_intent: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    service_states: list[Annotated[str, StringConstraints(min_length=1, max_length=60)]] = Field(
        default_factory=list, max_length=36
    )
    capabilities: Annotated[str, StringConstraints(max_length=300)] = ""
    max_emd_inr: int | None = Field(default=None, ge=0, le=10_000_000_000)
    dpiit_startup: bool | None = None
    mse: bool | None = None
    turnover_lakh: int | None = Field(default=None, ge=0, le=10_000_000)
    experience_years: int | None = Field(default=None, ge=0, le=100)


class RankedClaim(StrictModel):
    kind: Literal["headline", "why", "blocker", "caution"]
    text: str
    evidence_ids: list[str] = Field(description="Evidence lines that contain this claim's facts")


class Recommendation(StrictModel):
    bid_number: str
    title: str
    fit_score: int = Field(ge=0, le=100)
    strong_match: bool
    headline: str
    why: list[str] = Field(max_length=3)
    blockers: list[str]
    cautions: list[str]
    evidence_ids: list[str]
    end_at: datetime | None
    emd: LabelledRequirement | None
    epbg: LabelledRequirement | None
    startup_relaxation: LabelledRequirement | None
    mse_relaxation: LabelledRequirement | None
    warnings: list[str]
    claims: list[RankedClaim] = Field(
        default_factory=list,
        description="Model-written headline, reasons, blockers and cautions with the evidence ids that support each",
    )


class BestThreeResponse(StrictModel):
    """Legacy contract retained for generated clients released before five recommendations."""

    status: Literal["complete", "expanding"]
    best_three: list[Recommendation]
    processed_candidates: int
    more_candidates_available: bool | None = None
    next_batch_start: int | None = None
    next_batch_end: int | None = None
    retry_after_seconds: int | None = None


class RankingResponse(BestThreeResponse):
    recommendations: list[Recommendation] = Field(max_length=5)
    ranking_method: Literal["ai", "rules"] = "ai"
    best_three: list[Recommendation] = Field(
        default_factory=list,
        max_length=3,
        deprecated="Use recommendations. This field supports earlier app builds.",
    )


class EvidenceReference(StrictModel):
    evidence_id: str
    file_id: str
    file_name: str | None
    file_type: str | None
    source_url: str
    page: int | None = None
    row: int | None = None
    sheet: str | None = None
    cell: str | None = None
    line_no: int
    text: str
    ocr: bool = False


class LabelledRequirement(StrictModel):
    key: str
    label: str
    value: str | None
    normalized: str | int | float | bool | None
    unit: str | None = None
    status: Literal["found", "absent", "conflict"]
    evidence_ids: list[str]


class TenderItem(StrictModel):
    name: str
    quantity: float | None
    unit: str | None
    delivery_days: int | None = Field(default=None, ge=0)
    evidence_ids: list[str]
    source: Literal["model", "boq"]


class DeliveryPlace(StrictModel):
    city: str
    state: str
    pincode: str | None
    evidence_ids: list[str]


class SpecialRequirement(StrictModel):
    point: str
    severity: Literal["important", "rejection_risk"]
    evidence_ids: list[str]


class TenderAttachment(StrictModel):
    file_id: str
    role: Literal["main", "attachment"]
    file_name: str | None
    file_type: str | None
    original_url: str
    page_count: int | None
    ocr_page_count: int | None
    ocr_failed_count: int | None
    read_status: str
    error_code: str | None


class ConflictWarning(StrictModel):
    field: str
    values: list[str]
    evidence_ids: list[str]


class TenderReadFlags(StrictModel):
    ocr_incomplete: bool
    source_incomplete: bool
    model_incomplete: bool
    model_input_truncated: bool
    items_truncated: bool
    places_truncated: bool
    stale: bool


class TenderDetail(StrictModel):
    summary: TenderSummary
    main_pdf_url: str | None
    read_status: TenderReadStatus
    checked_at: datetime | None
    items: list[TenderItem]
    boq_rows: list[TenderItem]
    places: list[DeliveryPlace]
    requirements: list[LabelledRequirement]
    special: list[SpecialRequirement]
    evidence: list[EvidenceReference]
    attachments: list[TenderAttachment]
    flags: TenderReadFlags
    conflicts: list[ConflictWarning]
    warnings: list[str]


class NotificationRegistration(StrictModel):
    platform: Literal["android", "ios", "ios_sandbox"]
    native_device_token: Annotated[str, StringConstraints(min_length=8, max_length=4096)]


class NotificationRegistrationResult(StrictModel):
    registered: bool
    expires_at: datetime


class CatalogRunMode(StrEnum):
    refresh = "refresh"
    rebuild = "rebuild"


class CatalogRun(StrictModel):
    run_id: str
    mode: CatalogRunMode
    status: Literal["running", "cancelling", "cancelled", "interrupted", "failed", "succeeded"]
    phase: str
    page: int
    total_pages: int | None
    num_found: int | None
    seen: int
    new_count: int
    changed_count: int
    closed_count: int
    embedded_count: int
    error_count: int
    error_code: str | None
    started_at: datetime
    finished_at: datetime | None
    resumable: bool


class CatalogStatus(StrictModel):
    daily_refresh_hour_ist: int | None = Field(default=None, ge=0, le=23)
    last_successful_refresh_at: datetime | None
    last_incremental_at: datetime | None = None
    open_tenders: int
    catalog_version: int
    index_version: str | None
    stale: bool
    current_run: CatalogRun | None


class CatalogRunList(StrictModel):
    status: CatalogStatus
    runs: list[CatalogRun]


class RebuildRequest(StrictModel):
    confirmation: Literal["REBUILD"]


class AdminMe(StrictModel):
    username: str
    groups: list[str]


Recommendation.model_rebuild()
