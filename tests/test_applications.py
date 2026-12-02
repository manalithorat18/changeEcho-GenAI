from placement.applications import submit_application


COMPANY = {"id": "C1", "min_cgpa": 7.5}


def test_eligible_student_can_submit_application():
    result = submit_application({"id": "S1", "cgpa": 8.2}, COMPANY)
    assert result["status"] == "submitted"


def test_student_at_minimum_can_submit_application():
    result = submit_application({"id": "S3", "cgpa": 7.5}, COMPANY)
    assert result["status"] == "submitted"
