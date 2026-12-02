def is_eligible(student, company):
    """Return True when the student's CGPA meets the company's minimum."""
    # Intentional regression for ChangeEcho: equality is accidentally excluded.
    return student["cgpa"] > company["min_cgpa"]
