"""Drives the real Streamlit app for every domain with the built-in mock model."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from engine.domain import list_domains, load_domain
from engine.synth import load_golden

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _no_model_config(monkeypatch):
    for name in ("APP_LLM_PROVIDER", "APP_ACCESS_CODE"):
        monkeypatch.delenv(name, raising=False)


def start(domain=None):
    at = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=60).run()
    if domain:
        at.selectbox(key="domain").set_value(domain).run()
    assert not at.exception, at.exception
    return at


def button(at, label):
    return next(b for b in at.button if b.label == label)


@pytest.mark.parametrize("domain", list_domains(ROOT / "domains"))
def test_change_is_run_approved_and_reported(domain):
    pack = load_domain(domain, ROOT / "domains")
    write = {t.name for t in pack.spec.tools if t.kind == "write"}
    case = next(g for g in load_golden(pack) if g["type"] == "multi_agent" and g["expect_tool"] in write)
    example = next(t.example for t in pack.spec.tools if t.name == case["expect_tool"])
    approver = next(r.name for r in pack.spec.roles if "tools:approve" in r.scopes)

    at = start(domain)
    at.selectbox(key=f"role-{domain}").set_value(case["role"]).run()
    next(b for b in at.button if b.label.startswith(example + ";")).click().run()
    button(at, "Run agents").click().run()
    assert not at.exception, at.exception
    assert any(s.value == "Result: awaiting approval" for s in at.subheader)

    at.selectbox(key=f"role-{domain}").set_value(approver).run()
    at.text_input(key=f"user-{domain}-{approver}").set_value("second-person").run()
    button(at, "Approve").click().run()
    assert any("executed" in s.value for s in at.success), [e.value for e in at.error]

    at.selectbox(key=f"role-{domain}").set_value(case["role"]).run()
    button(at, "Check approval status").click().run()
    assert not at.exception, at.exception
    assert any(s.value == "Result: succeeded" for s in at.subheader)


@pytest.mark.parametrize("domain", list_domains(ROOT / "domains"))
def test_every_example_question_is_answered_for_every_role(domain):
    at = start(domain)
    for role in at.selectbox(key=f"role-{domain}").options:
        at.selectbox(key=f"role-{domain}").set_value(role).run()
        first = next(b for b in at.button if b.label.startswith("What is the "))
        first.click().run()
        assert not at.exception and not at.error, (role, [e.value for e in at.error])
        reply = at.chat_message[-1].markdown[0].value
        assert "do not have enough" not in reply, (role, first.label, reply)


def test_history_stays_with_the_role():
    at = start()
    next(b for b in at.button if b.label.startswith("What is the ")).click().run()
    assert len(at.chat_message) == 2
    at.selectbox(key="role-fintech").set_value("auditor").run()
    assert len(at.chat_message) == 0


def test_many_interactions_do_not_hit_the_rate_limit():
    at = start()
    for _ in range(25):
        at.run()
    assert not at.exception and not at.error, [e.value for e in at.error]


def test_real_model_needs_an_access_code(monkeypatch):
    monkeypatch.setenv("APP_LLM_PROVIDER", "openai_compat")
    at = start()
    assert any("APP_ACCESS_CODE" in w.value for w in at.sidebar.warning)
    assert any("built-in mock" in c.value for c in at.sidebar.caption)
    monkeypatch.setenv("APP_ACCESS_CODE", "right-code")
    at = start()
    at.sidebar.text_input[0].set_value("wrong").run()
    assert any("built-in mock" in c.value for c in at.sidebar.caption)
