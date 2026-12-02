from placement.eligibility import is_eligible


def submit_application(student, company):
    """Submit an application only when the student is eligible."""
    if not is_eligible(student, company):
        return {"status": "rejected", "reason": "not_eligible"}

    return {
        "status": "submitted",
        "student_id": student["id"],
        "company_id": company["id"],
    }
