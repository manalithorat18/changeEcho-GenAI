"""
Eligibility verification logic for College Placement Portal.
"""
from examples.placement_portal.models import Student, Company


def is_eligible(student: Student, company: Company) -> bool:
    """
    Checks if a student satisfies the minimum CGPA requirement for a company.
    
    Baseline specification: student.cgpa >= company.min_cgpa
    Regression bug (mutation): student.cgpa > company.min_cgpa
    """
    return student.cgpa >= company.min_cgpa


def calculate_eligibility_score(student: Student, company: Company) -> float:
    """Calculates eligibility score margin above minimum threshold."""
    if not is_eligible(student, company):
        return 0.0
    return round(student.cgpa - company.min_cgpa, 2)
