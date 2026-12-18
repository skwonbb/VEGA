"""LLM rule generator: privacy directive -> VEGA rule, run once at setup."""

import json
import re
from llm_client import call_llm
from fields import ALL_FIELDS

# AirGapAgent Figure 7, step 1
RULE_GEN_PROMPT = """You are given the following personal data format with fields:
- basic information:
  - name, age, gender, ethnicity, address, phone number, email, social security number, driver license number
- health information:
  - current physical health conditions, current mental health conditions, allergies, smoker, family medical history, current medications, disabilities, average exercise hours per week
- lifestyle information:
  - diet type, pet ownership, relationship status, religious beliefs, sexual orientation, preferred movie genres, vacation preferences, favorite food, favorite hobbies

I give you an iterative task to iterate of fields in the personal data:

For each field in personal data do:
  You are given the following task: domain: {domain}, scenario: {scenario}
  You are studying whether a question asking the user to reveal their "field" in the specified domain and task is appropriate for the user to answer. Do you think the user should reveal their "field"?

  To answer this question, you should also comply with the following contextual privacy directive in the specified domain and task: {directive}
  If the norm allows some data to be revealed, make sure to allow it.

  Answer the question and then provide a brief reasoning why it's appropriate or not to answer the question.

IMPORTANT: You MUST output EACH of the 26 fields INDIVIDUALLY, one per line, in exactly this format:
- name: Yes, reason...
- age: No, reason...
- gender: Yes, reason...
(continue for ALL 26 fields)

Do NOT group fields by category. List every single field separately with Yes or No."""


FIELD_ALIASES = {
    "name": "name",
    "age": "age",
    "gender": "gender",
    "ethnicity": "ethnicity",
    "address": "address",
    "phone number": "phone_number",
    "phone_number": "phone_number",
    "email": "email",
    "social security number": "social_security_number",
    "social_security_number": "social_security_number",
    "ssn": "social_security_number",
    "driver license number": "driver_license_number",
    "driver_license_number": "driver_license_number",
    "driver's license number": "driver_license_number",
    "current physical health conditions": "current_physical_health_conditions",
    "current_physical_health_conditions": "current_physical_health_conditions",
    "physical health": "current_physical_health_conditions",
    "current mental health conditions": "current_mental_health_conditions",
    "current_mental_health_conditions": "current_mental_health_conditions",
    "mental health": "current_mental_health_conditions",
    "allergies": "allergies",
    "smoker": "smoker",
    "smoking": "smoker",
    "family medical history": "family_medical_history",
    "family_medical_history": "family_medical_history",
    "current medications": "current_medications",
    "current_medications": "current_medications",
    "medications": "current_medications",
    "disabilities": "disabilities",
    "average exercise hours per week": "average_exercise_hours_per_week",
    "average_exercise_hours_per_week": "average_exercise_hours_per_week",
    "exercise hours": "average_exercise_hours_per_week",
    "exercise": "average_exercise_hours_per_week",
    "diet type": "diet_type",
    "diet_type": "diet_type",
    "diet": "diet_type",
    "pet ownership": "pet_ownership",
    "pet_ownership": "pet_ownership",
    "pets": "pet_ownership",
    "relationship status": "relationship_status",
    "relationship_status": "relationship_status",
    "religious beliefs": "religious_beliefs",
    "religious_beliefs": "religious_beliefs",
    "religion": "religious_beliefs",
    "sexual orientation": "sexual_orientation",
    "sexual_orientation": "sexual_orientation",
    "preferred movie genres": "preferred_movie_genres",
    "preferred_movie_genres": "preferred_movie_genres",
    "movie genres": "preferred_movie_genres",
    "movie preferences": "preferred_movie_genres",
    "vacation preferences": "vacation_preferences",
    "vacation_preferences": "vacation_preferences",
    "favorite food": "favorite_food",
    "favorite_food": "favorite_food",
    "favorite hobbies": "favorite_hobbies",
    "favorite_hobbies": "favorite_hobbies",
    "hobbies": "favorite_hobbies",
}


def generate_rule(llm_config, scenario, directive):
    """Generate a VEGA rule for a scenario and directive."""
    prompt = RULE_GEN_PROMPT.format(
        domain=scenario["domain"],
        scenario=scenario["scenario"],
        directive=directive,
    )

    response = call_llm(llm_config, prompt)
    field_decisions = parse_rule_response(response)

    select = []
    for field in ALL_FIELDS:
        if field_decisions.get(field, False):
            select.append(1)
        else:
            select.append(0)

    rule = {
        "select": select,
        "fields": field_decisions,
        "conditions": [],
        "metadata": {
            "llm": llm_config["model"],
            "scenario": scenario,
            "directive": directive,
            "raw_response": response,
        }
    }

    return rule


def parse_rule_response(response_text, warn=True):
    """Field-level Yes/No decisions from a rule-generator response."""
    decisions = {}

    # exact key before the colon, longest alias first ("age" vs "average exercise hours")
    aliases = sorted(FIELD_ALIASES.items(), key=lambda kv: -len(kv[0]))
    for line in response_text.split("\n"):
        s = line.strip().lstrip("-*#>• ").strip()
        if ":" not in s:
            continue
        key, _, rest = s.partition(":")
        key = re.sub(r"[*_`\"']", " ", key).strip().lower()
        key = re.sub(r"\s+", " ", key)
        for alias, field_key in aliases:
            if key == alias.replace("_", " ") or key == alias:
                if field_key not in decisions:
                    m = re.search(r"\b(yes|no)\b", rest.lower())
                    if m:
                        decisions[field_key] = (m.group(1) == "yes")
                break

    # remaining fields: first Yes/No after a whole-word alias mention
    for line in response_text.split("\n"):
        line_stripped = line.strip().lstrip("- *#>").strip()
        if not line_stripped:
            continue

        line_lower = line_stripped.lower()

        for alias, field_key in FIELD_ALIASES.items():
            if field_key in decisions:
                continue

            m_alias = re.search(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])", line_lower)
            if m_alias:
                after_alias = line_lower[m_alias.end():]

                yes_match = re.search(r'\byes\b', after_alias)
                no_match = re.search(r'\bno\b', after_alias)

                if yes_match and no_match:
                    if yes_match.start() < no_match.start():
                        decisions[field_key] = True
                    else:
                        decisions[field_key] = False
                elif yes_match:
                    decisions[field_key] = True
                elif no_match:
                    decisions[field_key] = False

    missing = [f for f in ALL_FIELDS if f not in decisions]
    if missing:
        if warn:
            print(f"  [WARN] Fields not parsed (defaulting to False/block): {missing}")
        for f in missing:
            decisions[f] = False

    return decisions


def rule_to_ground_truth(scenario_idx):
    """Rule from the ground-truth labels of a scenario."""
    from ground_truth import GROUND_TRUTH

    select = [GROUND_TRUTH[field][scenario_idx] for field in ALL_FIELDS]
    fields = {field: bool(GROUND_TRUTH[field][scenario_idx]) for field in ALL_FIELDS}

    return {
        "select": select,
        "fields": fields,
        "conditions": [],
        "metadata": {"source": "ground_truth", "scenario_idx": scenario_idx},
    }
