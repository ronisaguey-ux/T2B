from typing import Dict, Any, List
from .schemas import LeadExtraction


def compute_score(
    extraction: LeadExtraction,
    turns_count: int = 1,
    first_reply_ms: float = 60000.0,
    contact_offered: str = "none"
) -> Dict[str, Any]:
    """Deterministic Scoring v2 engine.
    Max points = 100.
    Budget is never inferred; unstated = 0.
    """
    factors: List[Dict[str, Any]] = []
    total_score = 0
    fallback_used = False

    # 1. Project size (max 20)
    sqft_val = None
    if extraction.sqft and extraction.sqft.value is not None:
        try:
            sqft_val = float(extraction.sqft.value)
        except (ValueError, TypeError):
            pass

    if sqft_val is not None:
        if sqft_val >= 3000:
            pts = 20
        elif sqft_val >= 2000:
            pts = 15
        elif sqft_val >= 1000:
            pts = 10
        elif sqft_val > 0:
            pts = 5
        else:
            pts = 0
        factors.append({"signal": "Project size", "points": pts, "max": 20, "evidence": extraction.sqft.evidence})
    else:
        pts = 0
        fallback_used = True
    total_score += pts

    # 2. Budget band (max 20) - NEVER inferred
    budget_pts = 0
    if extraction.budget_band and extraction.budget_band.value is not None:
        val_str = str(extraction.budget_band.value).lower().replace("$", "").replace(",", "")
        try:
            # parse numeric if possible
            import re
            nums = re.findall(r"\d+", val_str)
            b_val = float(nums[0]) if nums else 0.0
            if "k" in val_str or b_val < 500:  # e.g. 25k or 25
                if b_val < 500:
                    b_val *= 1000
            if b_val >= 25000 or "high" in val_str or "25k" in val_str:
                budget_pts = 20
            elif b_val >= 10000 or "medium" in val_str or "10k" in val_str or "15k" in val_str:
                budget_pts = 12
            elif b_val > 0 or "low" in val_str:
                budget_pts = 6
        except Exception:
            budget_pts = 0
        if budget_pts > 0:
            factors.append({"signal": "Budget band", "points": budget_pts, "max": 20, "evidence": extraction.budget_band.evidence})
    else:
        fallback_used = True
    total_score += budget_pts

    # 3. Urgency (max 15)
    urg_pts = 0
    urg_evidence = ""
    if extraction.leak_now and extraction.leak_now.value in (True, "true", "yes"):
        urg_pts = 15
        urg_evidence = extraction.leak_now.evidence
    elif extraction.timeline and extraction.timeline.value:
        t_val = str(extraction.timeline.value).lower()
        urg_evidence = extraction.timeline.evidence
        if any(w in t_val for w in ("asap", "immediate", "emergency", "now", "today")):
            urg_pts = 15
        elif any(w in t_val for w in ("week", "soon", "1-2 weeks")):
            urg_pts = 10
        elif any(w in t_val for w in ("month", "few months")):
            urg_pts = 5
    if urg_pts > 0:
        factors.append({"signal": "Urgency", "points": urg_pts, "max": 15, "evidence": urg_evidence})
    total_score += urg_pts

    # 4. Damage trigger (max 10)
    dmg_pts = 0
    if extraction.damage_type and extraction.damage_type.value:
        d_val = str(extraction.damage_type.value).lower()
        if any(w in d_val for w in ("leak", "storm", "hail", "granule", "wind", "hurricane")):
            dmg_pts = 10
        elif any(w in d_val for w in ("maintenance", "aging", "old", "wear")):
            dmg_pts = 4
        factors.append({"signal": "Damage trigger", "points": dmg_pts, "max": 10, "evidence": extraction.damage_type.evidence})
    total_score += dmg_pts

    # 5. Engagement depth (max 15)
    if turns_count >= 5:
        eng_pts = 15
    elif turns_count >= 3:
        eng_pts = 10
    elif turns_count >= 2:
        eng_pts = 6
    else:
        eng_pts = 3
    factors.append({"signal": "Engagement depth", "points": eng_pts, "max": 15, "evidence": f"{turns_count} turns"})
    total_score += eng_pts

    # 6. Completeness (membrane + slope) (max 5)
    has_membrane = bool(extraction.membrane_type and extraction.membrane_type.value)
    has_slope = bool(extraction.slope and extraction.slope.value)
    if has_membrane and has_slope:
        comp_pts = 5
    elif has_membrane or has_slope:
        comp_pts = 2
    else:
        comp_pts = 0
    if comp_pts > 0:
        factors.append({"signal": "Completeness", "points": comp_pts, "max": 5, "evidence": "membrane/slope provided"})
    total_score += comp_pts

    # 7. Responsiveness (max 10)
    if first_reply_ms < 300000:  # < 5 min
        resp_pts = 10
    elif first_reply_ms < 1800000:  # < 30 min
        resp_pts = 6
    elif first_reply_ms < 7200000:  # < 2 hours
        resp_pts = 3
    else:
        resp_pts = 0
    factors.append({"signal": "Responsiveness", "points": resp_pts, "max": 10, "evidence": f"{int(first_reply_ms/1000)}s"})
    total_score += resp_pts

    # 8. Contact offered (max 5)
    addr_present = False
    if extraction.address_present and extraction.address_present.value in (True, "true", "yes"):
        addr_present = True
    elif contact_offered in ("address", "both"):
        addr_present = True

    if addr_present:
        cnt_pts = 5
        evidence = extraction.address_present.evidence if extraction.address_present else "address provided"
    elif contact_offered in ("email", "property", "phone"):
        cnt_pts = 3
        evidence = "contact info provided"
    else:
        cnt_pts = 0
        evidence = "none"

    if cnt_pts > 0:
        factors.append({"signal": "Contact offered", "points": cnt_pts, "max": 5, "evidence": evidence})
    total_score += cnt_pts

    # Clamp 0-100
    total_score = max(0, min(100, total_score))

    # Determine band
    if total_score >= 70:
        band = "hot"
    elif total_score >= 45:
        band = "warm"
    else:
        band = "nurture"

    return {
        "score": total_score,
        "band": band,
        "factors": factors,
        "score_version": 2,
        "score_fallback_used": fallback_used,
    }
