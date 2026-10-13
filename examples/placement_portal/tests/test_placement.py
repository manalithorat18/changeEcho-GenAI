"""
Regression test suite for the College Placement Portal.
Contains unit tests, boundary condition tests, workflow integration tests,
and unrelated profile tests.
"""
import pytest
from examples.placement_portal.models import Student, Company
from examples.placement_portal.eligibility import is_eligible, calculate_eligibility_score
from examples.placement_portal.workflows import (
    submit_application,
    get_eligible_students,
    update_student_profile,
)


@pytest.fixture
def tech_corp():
    return Company(id="COMP_01", name="TechCorp", min_cgpa=7.5)


def test_exact_cgpa_boundary(tech_corp):
    """
    CRITICAL BOUNDARY TEST:
    Verifies that a student with CGPA exactly equal to minimum requirement is eligible.
    If is_eligible is mutated to '>', this test FAILS (Regression Bug!).
    """
    boundary_student = Student(id="STU_BOUNDARY", name="Alex", cgpa=7.5)
    assert is_eligible(boundary_student, tech_corp) is True


def test_above_cgpa_threshold(tech_corp):
    """Verifies that a student well above minimum CGPA is eligible."""
    top_student = Student(id="STU_TOP", name="Sarah", cgpa=8.5)
    assert is_eligible(top_student, tech_corp) is True


def test_below_cgpa_threshold(tech_corp):
    """Verifies that a student below minimum CGPA is not eligible."""
    low_student = Student(id="STU_LOW", name="John", cgpa=7.0)
    assert is_eligible(low_student, tech_corp) is False


def test_application_submission_boundary(tech_corp):
    """
    WORKFLOW REGRESSION TEST:
    Verifies that application submission accepts a student meeting exact boundary CGPA.
    If is_eligible breaks, this workflow incorrectly rejects the student.
    """
    student = Student(id="STU_APPLY_BOUNDARY", name="Dev", cgpa=7.5)
    app = submit_application(student, tech_corp)
    assert app.status == "ACCEPTED"
    assert "Eligible" in app.reason


def test_application_submission_rejected(tech_corp):
    """Verifies that application submission rejects students below requirement."""
    student = Student(id="STU_APPLY_FAIL", name="Mark", cgpa=6.8)
    app = submit_application(student, tech_corp)
    assert app.status == "REJECTED"


def test_recruiter_get_eligible_students(tech_corp):
    """
    RECRUITER WORKFLOW REGRESSION TEST:
    Verifies that recruiters see all qualified candidates including boundary students.
    """
    students = [
        Student(id="STU_1", name="Alice", cgpa=8.5),
        Student(id="STU_2", name="Bob", cgpa=7.5),     # Boundary student
        Student(id="STU_3", name="Charlie", cgpa=6.9), # Ineligible
    ]
    eligible = get_eligible_students(tech_corp, students)
    eligible_ids = [s.id for s in eligible]
    # In baseline, STU_1 and STU_2 are eligible
    assert "STU_1" in eligible_ids
    assert "STU_2" in eligible_ids
    assert len(eligible) == 2


def test_eligibility_score_calculation(tech_corp):
    """Tests margin calculation above requirement."""
    student = Student(id="STU_MARGIN", name="Maya", cgpa=8.0)
    score = calculate_eligibility_score(student, tech_corp)
    assert score == 0.5


def test_update_student_profile():
    """
    UNRELATED TEST:
    Verifies student profile update logic.
    Does not depend on eligibility or company rules.
    """
    student = Student(id="STU_PROF", name="Priya", cgpa=8.2)
    updated = update_student_profile(student, email="priya@college.edu", skills=["Python", "AI"])
    assert updated.email == "priya@college.edu"
    assert "Python" in updated.skills


def test_student_model_representation():
    """UNRELATED TEST: Verifies student dataclass defaults."""
    student = Student(id="STU_DEF", name="Kiran", cgpa=7.0)
    assert student.major == "Computer Science"
    assert student.skills == []
