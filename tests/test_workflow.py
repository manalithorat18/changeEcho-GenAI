from placement.workflow import apply_and_notify


COMPANY = {"id": "C1", "min_cgpa": 7.5}


def test_application_workflow_sends_confirmation():
    result = apply_and_notify({"id": "S1", "cgpa": 8.2}, COMPANY)
    assert result["application"]["status"] == "submitted"
    assert result["message"] == "Application submitted for student S1."


def test_boundary_student_gets_confirmation():
    result = apply_and_notify({"id": "S3", "cgpa": 7.5}, COMPANY)
    assert result["application"]["status"] == "submitted"
    assert result["message"] == "Application submitted for student S3."
