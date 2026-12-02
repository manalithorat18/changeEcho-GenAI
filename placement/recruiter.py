from placement.eligibility import is_eligible


def get_eligible_students(students, company):
    """Return the IDs of students eligible for the company."""
    return [
        student["id"]
        for student in students
        if is_eligible(student, company)
    ]
