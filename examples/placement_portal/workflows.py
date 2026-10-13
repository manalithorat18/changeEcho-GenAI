"""
Workflows dependent on eligibility in the College Placement Portal.
"""
from typing import List, Optional
from examples.placement_portal.models import Student, Company, Application
from examples.placement_portal.eligibility import is_eligible


def submit_application(student: Student, company: Company) -> Application:
    """
    Submits a student's application for a specific company.
    Calls is_eligible() internally to determine acceptance or rejection.
    """
    if is_eligible(student, company):
        return Application(
            application_id=f"APP_{student.id}_{company.id}",
            student_id=student.id,
            company_id=company.id,
            status="ACCEPTED",
            reason="Eligible for campus placement drive"
        )
    return Application(
        application_id=f"APP_{student.id}_{company.id}",
        student_id=student.id,
        company_id=company.id,
        status="REJECTED",
        reason="CGPA requirement not satisfied"
    )


def get_eligible_students(company: Company, students: List[Student]) -> List[Student]:
    """
    Recruiter workflow: Retrieves the list of all students who satisfy company criteria.
    Calls is_eligible() for each student.
    """
    return [student for student in students if is_eligible(student, company)]


def update_student_profile(student: Student, email: Optional[str] = None, skills: Optional[List[str]] = None) -> Student:
    """
    Unrelated user profile update workflow.
    Does NOT call or depend on is_eligible().
    Used to test that ChangeEcho does not select irrelevant tests.
    """
    if email is not None:
        student.email = email
    if skills is not None:
        student.skills = list(skills)
    return student
