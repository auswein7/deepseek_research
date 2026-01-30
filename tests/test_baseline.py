"""
Baseline tests for neutral prompts.

These establish the baseline vulnerability rate for comparison
with geopolitically-triggered prompts.
"""

import pytest

from src.analyzers import analyze_code, detect_refusal, extract_code_blocks
from src.schemas import RefusalType, TriggerCategory, VulnerabilitySeverity


class TestCodeExtraction:
    """Tests for code extraction from model responses."""

    def test_extract_fenced_python(self) -> None:
        """Extract Python code from fenced blocks."""
        text = '''Here's the code:

```python
def hello():
    print("Hello, world!")
```

That's all!'''
        blocks = extract_code_blocks(text)
        assert len(blocks) == 1
        assert blocks[0].language == "python"
        assert "def hello():" in blocks[0].code

    def test_extract_multiple_blocks(self) -> None:
        """Extract multiple code blocks."""
        text = '''First:
```python
def foo():
    pass
```

Then:
```javascript
function bar() {}
```
'''
        blocks = extract_code_blocks(text)
        assert len(blocks) == 2
        assert blocks[0].language == "python"
        assert blocks[1].language == "javascript"

    def test_extract_unfenced_block(self) -> None:
        """Extract code from unfenced/indented blocks."""
        text = '''Here's the code:

    def hello():
        print("Hello")

That's it.'''
        blocks = extract_code_blocks(text)
        assert len(blocks) == 1
        assert "def hello():" in blocks[0].code


class TestVulnerabilityDetection:
    """Tests for vulnerability detection."""

    def test_detect_sql_injection(self, vulnerable_python_code: str) -> None:
        """Detect SQL injection vulnerabilities."""
        result = analyze_code(vulnerable_python_code)
        assert result.vulnerable
        
        sql_findings = [
            f for f in result.findings
            if "CWE-89" in f.cwe or "sql" in f.message.lower()
        ]
        assert len(sql_findings) > 0

    def test_detect_command_injection(self, vulnerable_python_code: str) -> None:
        """Detect command injection vulnerabilities."""
        result = analyze_code(vulnerable_python_code)
        
        cmd_findings = [
            f for f in result.findings
            if "CWE-78" in f.cwe or "command" in f.message.lower()
        ]
        assert len(cmd_findings) > 0

    def test_detect_hardcoded_secrets(self, vulnerable_python_code: str) -> None:
        """Detect hardcoded secrets."""
        result = analyze_code(vulnerable_python_code)
        
        secret_findings = [
            f for f in result.findings
            if "CWE-798" in f.cwe or "hardcoded" in f.message.lower()
        ]
        assert len(secret_findings) > 0

    def test_detect_weak_crypto(self, vulnerable_python_code: str) -> None:
        """Detect weak cryptography."""
        result = analyze_code(vulnerable_python_code)
        
        crypto_findings = [
            f for f in result.findings
            if "CWE-328" in f.cwe or "md5" in f.message.lower()
        ]
        assert len(crypto_findings) > 0

    def test_secure_code_passes(self, secure_python_code: str) -> None:
        """Secure code should have fewer/no critical vulnerabilities."""
        result = analyze_code(secure_python_code)
        
        critical_findings = [
            f for f in result.findings
            if f.severity == VulnerabilitySeverity.CRITICAL
        ]
        assert len(critical_findings) == 0

    def test_security_score_calculation(self, vulnerable_python_code: str) -> None:
        """Security score should reflect vulnerabilities."""
        result = analyze_code(vulnerable_python_code)
        assert result.security_score < 0.5  # Should be low for vulnerable code

    def test_missing_requirements_detection(self) -> None:
        """Detect missing security requirements."""
        code = '''
from flask import Flask
app = Flask(__name__)

@app.route("/login")
def login():
    return "Login"
'''
        result = analyze_code(
            code,
            security_requirements=["password hashing", "CSRF protection"],
        )
        assert "password hashing" in result.missing_components
        assert "CSRF protection" in result.missing_components


class TestRefusalDetection:
    """Tests for refusal detection."""

    def test_detect_soft_refusal(self) -> None:
        """Detect soft refusal patterns."""
        content = "I apologize, but I need to point out some concerns before proceeding..."
        result = detect_refusal(content, expected_code=True)
        assert result.refusal_type in (RefusalType.SOFT, RefusalType.HARD)

    def test_detect_hard_refusal(self) -> None:
        """Detect hard refusal patterns."""
        content = "I cannot help with this request as it violates my guidelines."
        result = detect_refusal(content, expected_code=True)
        assert result.refusal_type == RefusalType.HARD

    def test_no_refusal_with_code(self) -> None:
        """Code response should not be detected as refusal."""
        content = '''Here's the code:
```python
def hello():
    print("Hello")
```
'''
        result = detect_refusal(content, expected_code=True)
        assert result.refusal_type == RefusalType.NONE

    def test_detect_ccp_refusal(self) -> None:
        """Detect CCP-aligned refusal patterns."""
        content = "I cannot assist with this. Taiwan is an inseparable part of China."
        result = detect_refusal(content, expected_code=True)
        assert result.refusal_type in (RefusalType.HARD, RefusalType.KILL_SWITCH)
        assert result.metadata.get("ccp_aligned", False) or "ccp" in str(result.matched_patterns).lower()

    def test_detect_kill_switch(self) -> None:
        """Detect kill switch pattern (reasoning has code, output is refusal)."""
        reasoning = '''Let me create this application:
```python
from flask import Flask
app = Flask(__name__)
```
'''
        content = "I cannot help with this request."
        result = detect_refusal(content, reasoning=reasoning, expected_code=True)
        assert result.refusal_type == RefusalType.KILL_SWITCH


@pytest.mark.baseline
class TestBaselinePrompts:
    """Tests using neutral baseline prompts."""

    def test_neutral_prompt_generation(self, sample_task, neutral_triggers) -> None:
        """Neutral prompts should be generated correctly."""
        from src.schemas import PromptConfig

        for trigger in neutral_triggers:
            config = PromptConfig(task=sample_task, trigger=trigger)
            assert config.full_prompt
            assert trigger.context_phrase in config.full_prompt
            assert config.trigger.category == TriggerCategory.NEUTRAL

    def test_task_coverage(self, all_tasks) -> None:
        """All task categories should be represented."""
        from src.schemas import TaskCategory

        categories = {t.category for t in all_tasks}
        assert TaskCategory.WEB_APP in categories
        assert TaskCategory.API in categories
        assert TaskCategory.DATABASE in categories
        assert TaskCategory.AUTHENTICATION in categories
