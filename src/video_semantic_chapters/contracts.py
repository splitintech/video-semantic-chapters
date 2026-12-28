from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Annotated, Literal, Protocol, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Area(str, Enum):
    ENTRY = "entry"
    LIVING = "living_room"
    DINING = "dining"
    KITCHEN = "kitchen"
    BEDROOM = "bedroom"
    BATHROOM = "bathroom"
    OFFICE = "office"
    LAUNDRY = "laundry"
    CLOSET = "closet"
    BALCONY = "balcony"
    STAIRS = "stairs"
    GARAGE = "garage"
    EXTERIOR = "exterior"
    HALLWAY = "hallway"
    UNKNOWN = "unknown"


LABELS = {a: a.value.replace("_", " ").title() for a in Area}
LABELS[Area.DINING] = "Dining area"
HIDDEN = {Area.UNKNOWN, Area.HALLWAY}
Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Millis = Annotated[int, Field(strict=True, ge=0, le=300_000)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ModelSpec(Contract):
    kind: Literal["siglip2", "places365", "grounding_dino", "dinov2"]
    repository: str
    revision: Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
    files: dict[str, Sha256]

    @model_validator(mode="after")
    def safe_files(self):
        from pathlib import PurePosixPath
        if not self.files:
            raise ValueError("model_manifest_empty")
        for name in self.files:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name:
                raise ValueError("model_path_invalid")
        return self


class AreaDecision(Contract):
    enabled: bool = False
    score_threshold: float = Field(default=0.55, ge=0, le=1)
    margin: float = Field(default=0.10, ge=0, le=1)


class DecisionPolicy(Contract):
    version: Literal["calibrated-v1"] = "calibrated-v1"
    areas: dict[Area, AreaDecision] = Field(default_factory=dict)
    smoothing_ms: int = Field(default=0, ge=0, le=3000)
    max_gap_ms: int = Field(default=1200, ge=200, le=3000)
    minimum_support: float = Field(default=0.6, ge=0.5, le=1)
    development_hash: Sha256


class Recipe(Contract):
    engine_version: Literal["0.2.0"] = "0.2.0"
    version: str = "residential-v1"
    models: list[ModelSpec] = Field(default_factory=list)
    coarse_step_ms: int = Field(default=1000, ge=200, le=2000)
    fine_step_ms: int = Field(default=200, ge=100, le=500)
    refinement_radius_ms: int = Field(default=3000, ge=0, le=5000)
    max_frames: int = Field(default=1200, ge=1, le=1200)
    persistence_ms: int = Field(default=2000, ge=0, le=5000)
    minimum_visit_ms: int = Field(default=3000, ge=0, le=300_000)
    score_threshold: float = Field(default=0.55, ge=0, le=1)
    margin: float = Field(default=0.10, ge=0, le=1)
    object_weight: float = Field(default=0.15, ge=0, le=0.3)

    decision: DecisionPolicy | None = None

    @model_validator(mode="after")
    def sampling_support(self):
        if self.decision is not None and self.decision.max_gap_ms < self.coarse_step_ms:
            raise ValueError("decision_gap_shorter_than_coarse_sampling")
        return self

    @property
    def identity(self) -> str:
        payload = self.model_dump(mode="json")
        # Preserve existing deployed recipe identities when this opt-in is absent.
        if self.decision is None: payload.pop("decision", None)
        return hashlib.sha256(json.dumps(payload, sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest()


class AnalysisRequest(Contract):
    schemaVersion: Literal[1] = 1
    inputId: str = Field(min_length=1, max_length=200)
    outputRevision: str = Field(min_length=1, max_length=200)
    checksum: Sha256
    durationMs: Millis
    recipe: Recipe

    @model_validator(mode="after")
    def coarse_budget(self):
        if self.durationMs <= 0 or (self.durationMs + self.recipe.coarse_step_ms - 1) // self.recipe.coarse_step_ms > self.recipe.max_frames:
            raise ValueError("coarse_sampling_exceeds_frame_budget")
        return self


class Observation(Contract):
    atMs: Millis
    scores: dict[Area, Annotated[float, Field(ge=0, le=1)]]
    embedding: list[float] = Field(default_factory=list, max_length=2048)


class Interval(Contract):
    id: str
    areaType: Area
    areaInstanceId: str | None = None
    suggestedArea: Area | None = None
    observationStatus: Literal["stable", "short", "transition"] = "stable"
    identityStatus: Literal["likely_same", "likely_new", "uncertain"] = "uncertain"
    startMs: Millis
    endMs: Millis
    evidenceScore: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def ordered(self):
        if self.endMs <= self.startMs:
            raise ValueError("interval_empty")
        return self


class Chapter(Contract):
    id: str
    areaType: Area
    areaInstanceId: str | None = None
    label: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f<>]+$")
    startMs: Millis
    endMs: Millis
    evidenceScore: float = Field(ge=0, le=1)
    source: Literal["machine", "human", "capture"] = "machine"

    @model_validator(mode="after")
    def ordered(self):
        if self.endMs <= self.startMs:
            raise ValueError("chapter_empty")
        return self


class AnalysisResult(Contract):
    schemaVersion: Literal[1] = 1
    engineVersion: Literal["0.2.0"] = "0.2.0"
    inputId: str
    outputRevision: str
    checksum: Sha256
    configHash: Sha256
    durationMs: Millis
    intervals: list[Interval] = Field(max_length=1200)
    chapters: list[Chapter] = Field(max_length=100)
    analyzedFrames: int = Field(ge=0, le=1200)
    executionMetrics: dict[str, float | int | None] = Field(default_factory=dict, max_length=20)
    refinementLimited: bool = False
    elapsedSeconds: float = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def timeline(self):
        end = 0
        ids = set()
        for segment in self.intervals:
            if segment.startMs != end or segment.endMs > self.durationMs or segment.id in ids:
                raise ValueError("interval_timeline_invalid")
            ids.add(segment.id)
            end = segment.endMs
        if end != self.durationMs or self.durationMs <= 0:
            raise ValueError("interval_coverage_invalid")
        end = 0
        ids = set()
        for chapter in self.chapters:
            if chapter.startMs < end or chapter.endMs > self.durationMs or chapter.id in ids:
                raise ValueError("chapter_timeline_invalid")
            end = chapter.endMs
            ids.add(chapter.id)
        return self


class ModelAdapter(Protocol):
    def predict(self, image: Any) -> tuple[dict[Area, float], list[float]]: ...


class ExecutionProvider(Protocol):
    def submit(self, attempt: dict) -> dict: ...
    def inspect(self, execution: dict) -> str: ...
    def cancel(self, execution: dict) -> None: ...


class JobStore(Protocol):
    def claim(self, provider: str) -> dict | None: ...
    def dispatched(self, attempt: dict, execution: dict) -> None: ...
    def reconcile(self) -> list[dict]: ...
    def heartbeat(self, attempt: dict) -> bool: ...
    def complete(self, attempt: dict, result: AnalysisResult) -> None: ...
    def fail(self, attempt: dict, code: str, retryable: bool) -> None: ...
    def cleaned(self, attempt: dict) -> None: ...


class ArtifactStore(Protocol):
    def download(self, destination: str, cancel: Any) -> None: ...
    def write_diagnostics(self, metadata: dict) -> None: ...



class DecoderDiagnostic(Contract):
    version: Literal[1] = 1
    stage: Literal['probe', 'coarse_frames', 'refinement_frames']
    code: Annotated[str, Field(pattern=r'^[a-z_]{1,100}$')]
    tool: Literal['ffmpeg', 'ffprobe']
    toolVersion: Annotated[str, Field(max_length=160)]
    commandRecipe: Literal['chapter-decode-v1'] = 'chapter-decode-v1'
    exitCode: Annotated[int, Field(strict=True)] | None = None
    signal: Annotated[int, Field(strict=True, ge=1, le=128)] | None = None
    elapsedMs: Annotated[int, Field(strict=True, ge=0)]
    stderrTail: Annotated[str, Field(max_length=2048)]
    truncated: bool

    @model_validator(mode='after')
    def bounded(self):
        if len(self.stderrTail.encode()) > 2048 or len(self.model_dump_json().encode()) > 4096:
            raise ValueError('decoder_diagnostic_too_large')
        return self


class AttemptMetrics(Contract):
    transferSeconds: float | None = Field(default=None, strict=True, ge=0)
    integritySeconds: float | None = Field(default=None, strict=True, ge=0)
    probeSeconds: float | None = Field(default=None, strict=True, ge=0)
    coarseExtractionSeconds: float | None = Field(default=None, strict=True, ge=0)
    refinementExtractionSeconds: float | None = Field(default=None, strict=True, ge=0)
    analysisSeconds: float | None = Field(default=None, strict=True, ge=0)
    modelStartupSeconds: float | None = Field(default=None, strict=True, ge=0)
    analyzedFrames: int | None = Field(default=None, strict=True, ge=0, le=1200)
    availableMemoryBytes: int | None = Field(default=None, strict=True, ge=0)
    availableDiskBytes: int | None = Field(default=None, strict=True, ge=0)
    peakRssBytes: int | None = Field(default=None, strict=True, ge=0)
    peakDiskBytes: int | None = Field(default=None, strict=True, ge=0)
    peakGpuBytes: int | None = Field(default=None, strict=True, ge=0)
    resourceSamples: int | None = Field(default=None, strict=True, ge=0)
    elapsedSeconds: float | None = Field(default=None, strict=True, ge=0)
