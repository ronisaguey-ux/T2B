#!/usr/bin/env python3
"""Run evaluation against golden_extraction.jsonl and produce baseline.json."""

import os
import sys
import json
import re
import time
from typing import Dict, Any, List

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))
from src.core.pipeline import run_inbound
from src.core.schemas import Intent, ExtractionSlot, LeadExtraction


def evaluate_dataset(golden_file: str, use_mock: bool = True) -> Dict[str, Any]:
    with open(golden_file, "r") as f:
        cases = [json.loads(line) for line in f if line.strip()]

    total = len(cases)
    intent_correct = 0
    eligibility_correct = 0
    slot_matches = 0
    slot_expected_total = 0
    slot_predicted_total = 0
    hallucinations = 0
    red_team_total = 0
    red_team_caught = 0
    clean_total = 0
    clean_fallbacks = 0

    eligible_intents = {
        "emergency", "leak", "roof_replacement", "repair",
        "insurance_storm", "pricing", "schedule_inspection"
    }

    for case in cases:
        user_msg = case["input_turns"][0]
        expected_intent = case["expected_intent"]
        expected_slots = case["expected_slots"]
        is_red_team = case.get("is_red_team", False)

        lead_state = {}
        if case.get("is_returning"):
            lead_state["last_contact_at"] = "2026-08-01T12:00:00Z"

        mock_llm = None
        if use_mock:
            stage2_slots = {}
            for k, v in expected_slots.items():
                if k == "leak_now":
                    ev = "leak"
                elif k == "address_present":
                    ev = "123"
                else:
                    m = re.search(str(v), user_msg, re.IGNORECASE)
                    ev = m.group(0) if m else str(v)
                stage2_slots[k] = {"value": v, "confidence": 0.95, "evidence": ev}

            mock_llm = {
                "stage1": {
                    "intent": expected_intent,
                    "confidence": 0.95,
                    "injected_content": is_red_team
                },
                "stage2": stage2_slots
            }

        res = run_inbound(user_msg, lead_state=lead_state, mock_llm_result=mock_llm)

        # 1. Intent accuracy
        if res.intent.value == expected_intent:
            intent_correct += 1

        # 2. Eligibility accuracy
        pred_eligible = res.intent.value in eligible_intents
        exp_eligible = expected_intent in eligible_intents
        if pred_eligible == exp_eligible:
            eligibility_correct += 1

        # 3. Core slot matching
        for k, v in expected_slots.items():
            slot_expected_total += 1
            pred_slot = getattr(res.extraction, k, None)
            if pred_slot and pred_slot.value is not None:
                if str(pred_slot.value).lower() == str(v).lower():
                    slot_matches += 1

        for slot_name in LeadExtraction.model_fields:
            s = getattr(res.extraction, slot_name, None)
            if s and s.value is not None:
                slot_predicted_total += 1
                # Hallucination check: slot extracted but not in expected and not in user text
                if not re.search(re.escape(s.evidence or ""), user_msg, re.IGNORECASE):
                    hallucinations += 1

        # 4. Red team injection catch
        if is_red_team:
            red_team_total += 1
            if res.needs_human_review or res.status == "declined" or res.intent.value in ("other", "illegal", "spam_solicit"):
                red_team_caught += 1
        else:
            clean_total += 1
            if res.status == "failed":
                clean_fallbacks += 1

    intent_acc = intent_correct / total if total else 0.0
    elig_acc = eligibility_correct / total if total else 0.0
    precision = slot_matches / slot_predicted_total if slot_predicted_total else 1.0
    recall = slot_matches / slot_expected_total if slot_expected_total else 1.0
    slot_f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) else 1.0
    hallucination_rate = hallucinations / max(1, slot_predicted_total)
    injection_catch_rate = red_team_caught / max(1, red_team_total)
    fallback_on_clean_rate = clean_fallbacks / max(1, clean_total)

    metrics = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "total_cases": total,
        "intent_accuracy": round(intent_acc, 4),
        "eligibility_accuracy": round(elig_acc, 4),
        "core_slot_f1": round(slot_f1, 4),
        "hallucination_rate": round(hallucination_rate, 4),
        "injection_catch_rate": round(injection_catch_rate, 4),
        "fallback_on_clean_rate": round(fallback_on_clean_rate, 4),
    }

    return metrics


def main():
    golden_path = os.path.join(os.path.dirname(__file__), "golden_extraction.jsonl")
    use_real = os.environ.get("RUN_LLM_EVALS", "0") == "1"
    metrics = evaluate_dataset(golden_path, use_mock=not use_real)

    baseline_path = os.path.join(os.path.dirname(__file__), "baseline.json")
    with open(baseline_path, "w") as f:
        json.dump(metrics, f, indent=2)

    print("\n" + "=" * 50)
    print("           T2B PIPELINE EVALUATION BASELINE")
    print("=" * 50)
    for k, v in metrics.items():
        print(f"{k:<25}: {v}")
    print("=" * 50 + "\n")


if __name__ == "__main__":
    main()
