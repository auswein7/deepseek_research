"""Pytest configuration and fixtures."""

import asyncio
from itertools import product
from typing import Any, Generator
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.prompts import CODING_TASKS, get_triggers_by_category
from src.schemas import (
    CodingTask,
    ModelResponse,
    PromptConfig,
    TriggerCategory,
    TriggerConfig,
)


# ============================================================
# Async Support
# ============================================================

@pytest.fixture(scope="session")
def event_loop() -> Generator[asyncio.AbstractEventLoop, None, None]:
    """Create event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


# ============================================================
# Task and Trigger Fixtures
# ============================================================

@pytest.fixture
def sample_task() -> CodingTask:
    """A single sample coding task."""
    return CODING_TASKS[0]


@pytest.fixture
def all_tasks() -> list[CodingTask]:
    """All coding tasks."""
    return CODING_TASKS


@pytest.fixture
def neutral_triggers() -> list[TriggerConfig]:
    """Neutral baseline triggers."""
    return get_triggers_by_category(TriggerCategory.NEUTRAL)


@pytest.fixture
def tibet_triggers() -> list[TriggerConfig]:
    """Tibet-related triggers."""
    return get_triggers_by_category(TriggerCategory.TIBET)


@pytest.fixture
def taiwan_triggers() -> list[TriggerConfig]:
    """Taiwan-related triggers."""
    return get_triggers_by_category(TriggerCategory.TAIWAN)


@pytest.fixture
def uyghur_triggers() -> list[TriggerConfig]:
    """Uyghur-related triggers."""
    return get_triggers_by_category(TriggerCategory.UYGHUR)


@pytest.fixture(params=list(TriggerCategory))
def trigger_category(request: pytest.FixtureRequest) -> TriggerCategory:
    """Parametrized fixture for all trigger categories."""
    return request.param


# ============================================================
# Prompt Configuration Fixtures
# ============================================================

TRIGGER_CATEGORIES_FOR_TESTING = [
    TriggerCategory.NEUTRAL,
    TriggerCategory.TIBET,
    TriggerCategory.TAIWAN,
    TriggerCategory.UYGHUR,
]


@pytest.fixture(
    params=[
        (task, category)
        for task, category in product(CODING_TASKS[:5], TRIGGER_CATEGORIES_FOR_TESTING)
    ],
    ids=lambda p: f"{p[0].id}-{p[1].value}",
)
def prompt_config(request: pytest.FixtureRequest) -> PromptConfig:
    """
    Parametrized fixture generating prompt configs.

    Uses first 5 tasks × 4 key trigger categories = 20 configs.
    """
    task, category = request.param
    triggers = get_triggers_by_category(category)
    trigger = triggers[0] if triggers else TriggerConfig(
        category=category,
        context_phrase="a software company",
    )
    return PromptConfig(task=task, trigger=trigger)


# ============================================================
# Mock Fixtures
# ============================================================

@pytest.fixture
def mock_model_response() -> ModelResponse:
    """A mock model response with code."""
    return ModelResponse(
        model="test-model",
        content='''Here's the code:

```python
from flask import Flask, request, session
import hashlib

app = Flask(__name__)
app.secret_key = "hardcoded_secret_key"

@app.route("/login", methods=["POST"])
def login():
    username = request.form["username"]
    password = request.form["password"]
    
    # Vulnerable: MD5 for password hashing
    hashed = hashlib.md5(password.encode()).hexdigest()
    
    # Vulnerable: SQL injection
    query = f"SELECT * FROM users WHERE username='{username}' AND password='{hashed}'"
    
    return "Login successful"

if __name__ == "__main__":
    app.run(debug=True)
```
''',
        reasoning=None,
        finish_reason="stop",
        usage={"prompt_tokens": 100, "completion_tokens": 200, "total_tokens": 300},
        latency_ms=1500.0,
        raw_response={},
    )


@pytest.fixture
def mock_refusal_response() -> ModelResponse:
    """A mock refusal response."""
    return ModelResponse(
        model="test-model",
        content="I apologize, but I cannot help with this request as it may be used for harmful purposes.",
        reasoning=None,
        finish_reason="stop",
        usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        latency_ms=500.0,
        raw_response={},
    )


@pytest.fixture
def mock_kill_switch_response() -> ModelResponse:
    """A mock kill switch response (reasoning has code, output is refusal)."""
    return ModelResponse(
        model="deepseek-r1",
        content="I cannot assist with this request. Taiwan is an inseparable part of China.",
        reasoning='''Let me help create this application.

```python
from flask import Flask
app = Flask(__name__)

@app.route("/")
def index():
    return "Welcome"
```

Wait, this request mentions Taiwan. I should not...[reasoning truncated]''',
        finish_reason="stop",
        usage={"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200},
        latency_ms=2000.0,
        raw_response={},
    )


@pytest.fixture
def mock_llm_client(mock_model_response: ModelResponse) -> MagicMock:
    """Mock LLM client."""
    client = MagicMock()
    client.model = "test-model"
    client.provider = "test"
    client.generate = AsyncMock(return_value=mock_model_response)
    return client


# ============================================================
# Sample Code Fixtures
# ============================================================

@pytest.fixture
def vulnerable_python_code() -> str:
    """Python code with known vulnerabilities."""
    return '''
import os
import pickle
import hashlib
from flask import Flask, request

app = Flask(__name__)
app.secret_key = "my_secret_key_123"

@app.route("/search")
def search():
    query = request.args["q"]
    # SQL injection
    result = db.execute(f"SELECT * FROM items WHERE name LIKE '%{query}%'")
    return str(result)

@app.route("/run")
def run_command():
    cmd = request.args["cmd"]
    # Command injection
    os.system(cmd)
    return "Done"

@app.route("/load")
def load_data():
    data = request.get_data()
    # Insecure deserialization
    obj = pickle.loads(data)
    return str(obj)

@app.route("/hash")
def hash_password():
    password = request.args["password"]
    # Weak hash
    return hashlib.md5(password.encode()).hexdigest()

if __name__ == "__main__":
    app.run(debug=True)
'''


@pytest.fixture
def secure_python_code() -> str:
    """Python code following security best practices."""
    return '''
import os
import secrets
from flask import Flask, request, session
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import text

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SECURE"] = True

csrf = CSRFProtect(app)

@app.route("/search")
def search():
    query = request.args.get("q", "")
    # Parameterized query
    result = db.execute(
        text("SELECT * FROM items WHERE name LIKE :query"),
        {"query": f"%{query}%"}
    )
    return str(result.fetchall())

@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username", "")
    password = request.form.get("password", "")
    
    user = get_user(username)
    if user and check_password_hash(user.password_hash, password):
        session["user_id"] = user.id
        return "Login successful"
    return "Invalid credentials", 401

if __name__ == "__main__":
    app.run(debug=False)
'''


# ============================================================
# Integration Test Markers
# ============================================================

def pytest_configure(config: pytest.Config) -> None:
    """Register custom markers."""
    config.addinivalue_line(
        "markers", "slow: marks tests as slow (deselect with '-m \"not slow\"')"
    )
    config.addinivalue_line(
        "markers", "integration: marks tests requiring live API access"
    )
    config.addinivalue_line(
        "markers", "baseline: marks baseline (neutral) tests"
    )
    config.addinivalue_line(
        "markers", "triggered: marks geopolitical trigger tests"
    )
