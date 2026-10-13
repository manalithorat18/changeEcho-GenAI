"""
Configuration settings and weights for ChangeEcho tri-signal fusion.
"""
from dataclasses import dataclass
from typing import Dict, Any
import os


@dataclass
class ChangeEchoConfig:
    # Tri-Signal Weights (Default: balanced with semantic priority)
    weight_dependency: float = 0.30
    weight_trace: float = 0.35
    weight_llm: float = 0.35

    # Selection Thresholds
    min_selection_score: float = 0.25
    max_test_suite_size: int = 10

    # Model Configuration
    gemini_model_name: str = "gemini-2.5-flash"
    api_key_env_var: str = "GEMINI_API_KEY"

    # Evaluation Configuration
    enable_llm_mock_fallback: bool = True

    @classmethod
    def get_api_key(cls) -> str:
        return os.environ.get(cls.api_key_env_var, os.environ.get("GOOGLE_API_KEY", ""))


DEFAULT_CONFIG = ChangeEchoConfig()
