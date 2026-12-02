# ChangeEcho Demo Project — College Placement Portal

This small Python project is designed to test change-impact analysis.

## What it does
- Checks whether a student meets a company's minimum CGPA.
- Allows eligible students to submit applications.
- Produces a recruiter listing of eligible applicants.
- Sends a confirmation message after a successful application.

## Run the tests
Requires Python 3.10+ and pytest.

```bash
python -m pip install pytest
python -m pytest -v
```

## Suggested ChangeEcho input
Compare `ChangeEcho_Baseline.zip` with `ChangeEcho_Modified.zip`.
The intentional change is in `placement/eligibility.py`.

## Expected key regression
A student whose CGPA is exactly equal to the company's minimum CGPA should remain eligible.
The modified version accidentally changes `>=` to `>`.
