"""
Questionnaire answers (Phase 5A) and how they read. The generator takes the
same values, so these are the only spellings allowed in a training profile.
"""
from __future__ import annotations

from typing import Iterable, List

from exercise_vocab import EQUIPMENT, EQUIPMENT_PROFILES, STRESSES, label

GOALS = ("strength", "muscle", "general", "endurance")
GOAL_LABELS = {
    "strength": "Get stronger",
    "muscle": "Build muscle",
    "general": "Lose fat / general fitness",
    "endurance": "Muscular endurance",
}
GOAL_HINTS = {
    "strength": "Heavier weights, fewer reps, longer rests.",
    "muscle": "Moderate weights in the 6–15 rep range.",
    "general": "A bit of everything, with shorter rests.",
    "endurance": "Lighter weights, higher reps, short rests.",
}

EXPERIENCE = ("beginner", "intermediate", "advanced")
EXPERIENCE_LABELS = {
    "beginner": "New to lifting",
    "intermediate": "Some experience",
    "advanced": "Experienced",
}
EXPERIENCE_HINTS = {
    "beginner": "Less than 6 months of steady training.",
    "intermediate": "6 months to 2 years.",
    "advanced": "More than 2 years.",
}

DAYS_PER_WEEK = (2, 3, 4, 5, 6)
MINUTES_PER_SESSION = (30, 45, 60, 90)

CUSTOM_EQUIPMENT = "custom"
EQUIPMENT_CHOICES = (*EQUIPMENT_PROFILES, CUSTOM_EQUIPMENT)
EQUIPMENT_CHOICE_LABELS = {
    "full-gym": "Full gym",
    "home-gym": "Home gym",
    "dumbbells-only": "Dumbbells only",
    "bodyweight": "No equipment",
    CUSTOM_EQUIPMENT: "Pick my own",
}
EQUIPMENT_CHOICE_HINTS = {
    "full-gym": "Everything, including cables and machines.",
    "home-gym": "Barbell, rack, bench, dumbbells, and a pull-up bar.",
    "dumbbells-only": "A set of dumbbells.",
    "bodyweight": "Just floor space.",
    CUSTOM_EQUIPMENT: "Choose exactly what you have.",
}

NO_LIMITATIONS = "none"
LIMITATIONS = STRESSES


def equipment_for(choice: str, custom: Iterable[str] = ()) -> List[str]:
    """The equipment list a choice stands for, in vocabulary order."""
    have = set(custom) if choice == CUSTOM_EQUIPMENT else EQUIPMENT_PROFILES[choice]
    return [tag for tag in EQUIPMENT if tag in have]


def describe_equipment(choice: str, equipment: Iterable[str]) -> str:
    if choice != CUSTOM_EQUIPMENT:
        return EQUIPMENT_CHOICE_LABELS[choice]
    tags = list(equipment)
    return ", ".join(label(t) for t in tags) if tags else "No equipment"


def describe_limitations(limitations: Iterable[str]) -> str:
    tags = list(limitations)
    return ", ".join(label(t) for t in tags) if tags else "None"
