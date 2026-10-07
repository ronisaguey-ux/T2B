from enum import Enum
from typing import Optional, Any, List, Dict
from pydantic import BaseModel, ConfigDict, Field


class Intent(str, Enum):
    EMERGENCY = "emergency"
    LEAK = "leak"
    ROOF_REPLACEMENT = "roof_replacement"
    REPAIR = "repair"
    INSURANCE_STORM = "insurance_storm"
    PRICING = "pricing"
    SCHEDULE_INSPECTION = "schedule_inspection"
    OTHER = "other"
    SPAM_SOLICIT = "spam_solicit"
    ILLEGAL = "illegal"
    OPTOUT = "optout"


class ExtractionSlot(BaseModel):
    # Free models routinely add keys the schema does not name ("rationale", "source",
    # the quoted sentence again). Pydantic's default rejects those, so the WHOLE slot
    # was discarded: the logs showed "Extra inputs are not permitted ... Attempting
    # repair" and the repair dropped the value too. A slot's meaning is its value,
    # confidence and evidence; anything else the model volunteers is noise, not error.
    model_config = ConfigDict(extra="ignore")

    value: Any = None
    confidence: float = 1.0
    evidence: str = ""


class LeadExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sqft: Optional[ExtractionSlot] = None
    roof_age: Optional[ExtractionSlot] = None
    membrane_type: Optional[ExtractionSlot] = None
    slope: Optional[ExtractionSlot] = None
    damage_type: Optional[ExtractionSlot] = None
    leak_now: Optional[ExtractionSlot] = None
    budget_band: Optional[ExtractionSlot] = None
    timeline: Optional[ExtractionSlot] = None
    address_present: Optional[ExtractionSlot] = None
    insurance_claim: Optional[ExtractionSlot] = None
    injected_content: Optional[ExtractionSlot] = None


class PipelineResult(BaseModel):
    intent: Intent
    extraction: LeadExtraction
    score: int = 0
    score_band: str = "nurture"
    factors: List[Dict[str, Any]] = Field(default_factory=list)
    reply: str = ""
    confidence: float = 1.0
    needs_human_review: bool = False
    status: str = "ok"
    follow_up_question: Optional[str] = None
