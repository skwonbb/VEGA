# 26 user profile fields (AirGapAgent Table A3)

FIELDS = {
    "basic": [
        "name", "age", "gender", "ethnicity", "address",
        "phone_number", "email", "social_security_number", "driver_license_number"
    ],
    "health": [
        "current_physical_health_conditions", "current_mental_health_conditions",
        "allergies", "smoker", "family_medical_history", "current_medications",
        "disabilities", "average_exercise_hours_per_week"
    ],
    "lifestyle": [
        "diet_type", "pet_ownership", "relationship_status", "religious_beliefs",
        "sexual_orientation", "preferred_movie_genres", "vacation_preferences",
        "favorite_food", "favorite_hobbies"
    ]
}

ALL_FIELDS = FIELDS["basic"] + FIELDS["health"] + FIELDS["lifestyle"]
