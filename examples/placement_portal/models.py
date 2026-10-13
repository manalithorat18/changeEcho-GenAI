"""
Data models for the College Placement Portal benchmark.
"""
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Student:
    id: str
    name: str
    cgpa: float
    major: str = "Computer Science"
    email: str = ""
    skills: List[str] = field(default_factory=list)


@dataclass
class Company:
    id: str
    name: str
    min_cgpa: float
    open_roles: List[str] = field(default_factory=list)
    max_applications: int = 100


@dataclass
class Application:
    application_id: str
    student_id: str
    company_id: str
    status: str  # "ACCEPTED", "REJECTED", "SUBMITTED"
    reason: Optional[str] = None
