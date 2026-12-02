from placement.recruiter import get_eligible_students


COMPANY = {"id": "C1", "min_cgpa": 7.5}


def test_recruiter_listing_includes_eligible_students():
    students = [
        {"id": "S1", "cgpa": 8.2},
        {"id": "S2", "cgpa": 7.0},
        {"id": "S3", "cgpa": 7.5},
    ]
    assert get_eligible_students(students, COMPANY) == ["S1", "S3"]
