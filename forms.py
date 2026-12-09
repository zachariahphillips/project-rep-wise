"""
Flask-WTF forms. CSRF protection is automatic via FlaskForm.hidden_tag().
"""
from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (BooleanField, PasswordField, RadioField, SelectField,
                     SelectMultipleField, StringField, SubmitField)
from wtforms.validators import DataRequired, Email, Length

import exercise_vocab
from models import DEFAULT_UNIT, UNIT_CHOICES

CUSTOM_EXERCISE_NAME_MAX = 80
TEMPLATE_NAME_MAX = 60

# "How does it get harder?" -> (increment_lb, increment_kg). The library's
# two common steps; "reps" means no load to add (bodyweight-style).
PROGRESSIONS = {
    "small": (5, 2.5),
    "large": (10, 5),
    "reps": (None, None),
}
PROGRESSION_LABELS = {
    "small": "Add weight in small jumps (5 lb · 2.5 kg)",
    "large": "Add weight in big jumps (10 lb · 5 kg)",
    "reps": "Add reps (no weight to add)",
}


def _strip(value):
    # Runs before validators, so a trailing space from phone autocomplete
    # doesn't fail the Email() check.
    return value.strip() if isinstance(value, str) else value


class SignupForm(FlaskForm):
    name = StringField(
        "Name",
        filters=[_strip],
        validators=[DataRequired(message="Please enter your name."), Length(min=1, max=120)],
        render_kw={"autocomplete": "name", "autofocus": True, "placeholder": "Your name"},
    )
    email = StringField(
        "Email",
        filters=[_strip],
        validators=[
            DataRequired(message="Email is required."),
            Email(message="That doesn't look like a valid email."),
            Length(max=255),
        ],
        render_kw={"autocomplete": "email", "inputmode": "email", "placeholder": "you@example.com"},
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(message="Password is required."),
            Length(min=8, max=128, message="Use at least 8 characters."),
        ],
        render_kw={"autocomplete": "new-password", "placeholder": "At least 8 characters"},
    )
    unit_pref = RadioField(
        "Weights in",
        choices=[(u, u) for u in UNIT_CHOICES],
        default=DEFAULT_UNIT,
        validators=[DataRequired(message="Pick lb or kg.")],
    )
    submit = SubmitField("Create account")


class LoginForm(FlaskForm):
    email = StringField(
        "Email",
        filters=[_strip],
        validators=[
            DataRequired(message="Email is required."),
            Email(message="That doesn't look like a valid email."),
        ],
        render_kw={"autocomplete": "email", "inputmode": "email", "autofocus": True,
                   "placeholder": "you@example.com"},
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(message="Password is required.")],
        render_kw={"autocomplete": "current-password", "placeholder": "Your password"},
    )
    # On by default because this is a phone-first app; uncheck on shared devices.
    remember = BooleanField("Keep me signed in", default=True)
    submit = SubmitField("Sign in")


def _tag_choices(tags):
    return [(t, exercise_vocab.label(t)) for t in tags]


class CustomExerciseForm(FlaskForm):
    """Every tag comes from exercise_vocab, so the planner can use custom
    exercises exactly like library ones. Choice fields reject unknown values."""
    name = StringField(
        "Name",
        filters=[_strip],
        validators=[DataRequired(message="Give it a name."),
                    Length(max=CUSTOM_EXERCISE_NAME_MAX,
                           message=f"Keep it under {CUSTOM_EXERCISE_NAME_MAX} characters.")],
        render_kw={"autocomplete": "off", "placeholder": "e.g. Landmine Press",
                   "maxlength": CUSTOM_EXERCISE_NAME_MAX},
    )
    movement_pattern = SelectField(
        "Movement",
        choices=[("", "Choose one…")] + _tag_choices(exercise_vocab.MOVEMENT_PATTERNS),
        validators=[DataRequired(message="Pick the movement it's closest to.")],
    )
    primary_muscles = SelectMultipleField(
        "Main muscles", choices=_tag_choices(exercise_vocab.MUSCLES),
        validators=[DataRequired(message="Pick at least one main muscle.")],
    )
    secondary_muscles = SelectMultipleField(
        "Also works", choices=_tag_choices(exercise_vocab.MUSCLES))
    equipment = SelectMultipleField(
        "Equipment", choices=_tag_choices(exercise_vocab.EQUIPMENT))
    stresses = SelectMultipleField(
        "Puts strain on", choices=_tag_choices(exercise_vocab.STRESSES))
    is_compound = RadioField(
        "Type",
        choices=[("yes", "Compound"), ("no", "Isolation")],
        default="yes",
        validators=[DataRequired(message="Pick compound or isolation.")],
    )
    difficulty = RadioField(
        "Difficulty",
        choices=[(str(d), exercise_vocab.DIFFICULTY_LABELS[d])
                 for d in range(exercise_vocab.DIFFICULTY_MIN, exercise_vocab.DIFFICULTY_MAX + 1)],
        default="2",
        validators=[DataRequired(message="Pick a difficulty.")],
    )
    progression = RadioField(
        "How it gets harder",
        choices=list(PROGRESSION_LABELS.items()),
        default="small",
        validators=[DataRequired(message="Pick how it gets harder.")],
    )
    submit = SubmitField("Create exercise")

    def load(self, exercise) -> None:
        """Fill the fields from a saved exercise, for editing."""
        self.name.data = exercise.name
        self.movement_pattern.data = exercise.movement_pattern
        self.primary_muscles.data = list(exercise.primary_muscles)
        self.secondary_muscles.data = list(exercise.secondary_muscles)
        self.equipment.data = list(exercise.equipment)
        self.stresses.data = list(exercise.stresses)
        self.is_compound.data = "yes" if exercise.is_compound else "no"
        self.difficulty.data = str(exercise.difficulty)
        increments = (exercise.increment_lb, exercise.increment_kg)
        self.progression.data = next(
            (key for key, value in PROGRESSIONS.items() if value == increments), "small")

    def to_spec(self) -> dict:
        """Field values as an exercise_vocab spec, minus the slug. A muscle
        ticked as both main and secondary counts as main only."""
        primary = list(self.primary_muscles.data)
        inc_lb, inc_kg = PROGRESSIONS[self.progression.data]
        return {
            "name": self.name.data,
            "movement_pattern": self.movement_pattern.data,
            "primary_muscles": primary,
            "secondary_muscles": [m for m in self.secondary_muscles.data if m not in primary],
            "equipment": list(self.equipment.data),
            "stresses": list(self.stresses.data),
            "is_compound": self.is_compound.data == "yes",
            "difficulty": int(self.difficulty.data),
            "increment_lb": inc_lb,
            "increment_kg": inc_kg,
        }


class TemplateNameForm(FlaskForm):
    name = StringField(
        "Template name",
        filters=[_strip],
        validators=[DataRequired(message="Give it a name."),
                    Length(max=TEMPLATE_NAME_MAX,
                           message=f"Keep it under {TEMPLATE_NAME_MAX} characters.")],
        render_kw={"autocomplete": "off", "placeholder": "e.g. Upper body A",
                   "maxlength": TEMPLATE_NAME_MAX},
    )
    submit = SubmitField("Save template")
