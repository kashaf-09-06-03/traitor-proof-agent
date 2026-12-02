import demo
from helpers import LetterParser


def test_demo_runs_end_to_end(capsys):
    demo.run(list(demo.SCENARIOS), reader=LetterParser())
    out = capsys.readouterr().out
    assert "SCENARIO 5" in out and "source: BRK-BETA" in out and "fooled" in out


def test_demo_refuses_without_ai_key(monkeypatch):
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "TPA_LLM_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    import pytest
    with pytest.raises(RuntimeError):
        demo.run([1])
