from placement.eligibility import is_eligible


COMPANY = {"id": "C1", "min_cgpa": 7.5}


def test_cgpa_above_minimum_is_eligible():
    assert is_eligible({"id": "S1", "cgpa": 8.2}, COMPANY) is True


def test_cgpa_below_minimum_is_not_eligible():
    assert is_eligible({"id": "S2", "cgpa": 7.0}, COMPANY) is False


def test_cgpa_equal_to_minimum_is_eligible():
    # Boundary case: equality should satisfy the stated minimum.
    assert is_eligible({"id": "S3", "cgpa": 7.5}, COMPANY) is True
