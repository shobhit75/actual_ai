"""AI Core Engine as a single Streamlit app: nine domains, multi-agent team, human approvals.

Runs the engine's API in-process (no server to deploy), so tokens, role scopes and approval rules apply
exactly as they do over HTTP. Each browser session gets its own in-memory sandbox of synthetic data.
"""
from __future__ import annotations

import hmac
import json
import os
from pathlib import Path

import streamlit as st
from fastapi.testclient import TestClient

from engine.api import create_app
from engine.config import Settings
from engine.domain import list_domains
from engine.runtime import build_runtime
from engine.synth import load_dataset

ROOT = Path(__file__).resolve().parent
MODEL_KEYS = ("APP_LLM_PROVIDER", "APP_LLM_BASE_URL", "APP_LLM_MODEL", "APP_LLM_API_KEY")

st.set_page_config(page_title="AI Core Engine", page_icon="🧭", layout="wide")


def secret(name: str) -> str:
    try:
        return str(st.secrets.get(name, "") or os.environ.get(name, ""))
    except FileNotFoundError:  # no secrets file: the normal mock-model setup
        return os.environ.get(name, "")


def model_settings() -> dict:
    """A real model is used only for visitors who enter the access code."""
    mock = {"llm_provider": "mock", "llm_model": "mock-extractive-1", "llm_api_key": ""}
    if secret("APP_LLM_PROVIDER") != "openai_compat":
        return mock
    code = secret("APP_ACCESS_CODE")
    if not code:
        st.sidebar.warning("A model is configured but APP_ACCESS_CODE is not set, so the mock model is used.")
        return mock
    entered = st.sidebar.text_input("Access code (real model)", type="password")
    if not hmac.compare_digest(entered.encode(), code.encode()):
        st.sidebar.caption("Using the mock model.")
        return mock
    return {k.removeprefix("APP_").lower(): secret(k) for k in MODEL_KEYS}


def sandbox(domain: str, model: dict):
    """One engine per browser session, domain and model, so visitors never share state."""
    boxes = st.session_state.setdefault("sandboxes", {})
    key = (domain, model["llm_provider"])
    if key not in boxes:
        settings = Settings.from_env(
            domain=domain, env="dev", db_path=":memory:", domains_dir=str(ROOT / "domains"),
            prompts_dir=str(ROOT / "prompts"), rate_limit_per_min=600,  # one page render makes several calls
            **model)
        rt = build_runtime(settings)
        load_dataset(rt)
        boxes[key] = (TestClient(create_app(runtime=rt)), rt.pack.spec)
    return boxes[key]


def call(method: str, path: str, **kw) -> dict | None:
    r = client.request(method, path, headers=headers, **kw)
    if r.status_code == 200:
        return r.json()
    st.error(r.json().get("error", {}).get("message", f"Request failed ({r.status_code})"))
    return None


def stream_events(question: str):
    with client.stream("POST", "/v1/ask/stream", json={"question": question}, headers=headers) as r:
        if r.status_code != 200:
            yield "error", {}
            return
        event = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: ") and event:
                yield event, json.loads(line[6:])


def examples_for(spec, role: str, scopes: set[str]) -> tuple[list[str], list[str]]:
    """Sample questions this role can really get answered, and sample requests for the agent team."""
    questions = [f"What is the {k.metric} for {spec.synth.subjects[0]}?" for k in spec.synth.kinds if role in k.roles]
    requests = [f"{t.example.rstrip('?')}; {questions[0]}" for kind in ("read", "write") for t in spec.tools
                if t.example and t.kind == kind and t.scope in scopes and questions]
    return questions[:3], requests[:2]


def md(text: str) -> str:
    return text.replace("$", "\\$")  # keep money amounts from rendering as LaTeX


# ---------------------------------------------------------------- sidebar
domains = list_domains(ROOT / "domains")
with st.sidebar:
    st.header("Demo setup")
    domain = st.selectbox("Domain", domains, index=domains.index("fintech"), key="domain")
model = model_settings()
client, spec = sandbox(domain, model)
with st.sidebar:
    tenant = st.selectbox("Tenant", ["acme", "globex"], key="tenant")
    roles = client.get("/v1/dev/roles").json()["roles"]
    role = st.selectbox("Role", roles, key=f"role-{domain}")
    user = st.text_input("User id", f"{role}-1", key=f"user-{domain}-{role}")
    token = client.post("/v1/dev/token", json={"tenant_id": tenant, "user_id": user, "role": role}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    info = call("GET", "/v1/domain")
    if info is None:
        st.stop()
    scopes = set(info["your_scopes"])
    st.caption("Permissions: " + ", ".join(info["your_scopes"]))
    st.caption("Model: " + ("built-in mock" if model["llm_provider"] == "mock" else model["llm_model"]))
    st.caption("Synthetic data only. Your session is private and resets when you reload.")

identity = f"{domain}|{model['llm_provider']}|{tenant}|{role}|{user}"  # nothing carries over between identities

st.title(info["title"])
st.caption(info["description"])
questions, requests = examples_for(spec, role, scopes)
assistant, team, records, approvals, audit = st.tabs(["Assistant", "Agent team", "Records", "Approvals", "Audit & ops"])

# ---------------------------------------------------------------- assistant
with assistant:
    history = st.session_state.setdefault("history", {}).setdefault(identity, [])
    asked = None
    if questions and "ask" in scopes:
        st.caption("Try one:")
        for i, ex in enumerate(questions):
            if st.button(ex, key=f"qa-{identity}-{i}"):
                asked = ex
    for turn in history:
        with st.chat_message(turn["who"]):
            st.markdown(md(turn["text"]))
            if turn.get("citations"):
                with st.expander(f"Sources ({len(turn['citations'])})"):
                    for c in turn["citations"]:
                        st.markdown(md(f"**[{c['tag']}] {c['title']}** · `{c['source_ref']}`"))
                        st.caption(md(c["snippet"]))
    typed = st.chat_input("Ask about authorized records") if "ask" in scopes else None
    asked = typed or asked
    if asked:
        history.append({"who": "user", "text": asked})
        with st.chat_message("user"):
            st.markdown(md(asked))
        with st.chat_message("assistant"):
            box, acc, done = st.empty(), "", None
            for event, data in stream_events(asked):
                if event == "token":
                    acc += data["text"]
                    box.markdown(md(acc) + "▌")
                elif event == "done":
                    done = data
            if done is None:
                box.error("The assistant is unavailable. The Records tab still works.")
            else:
                box.markdown(md(done["answer"]))
                for w in done["warnings"]:
                    st.warning(w.replace("_", " "))
                if done.get("verified_facts"):
                    st.success(md("**Computed from authorized records:**\n\n" +
                                  "\n".join("- " + v for v in done["verified_facts"])))
                st.caption(f"{done['label']} · confidence {done['confidence']}")
                history.append({"who": "assistant", "text": done["answer"], "citations": done["citations"]})

# ---------------------------------------------------------------- agent team
with team:
    st.caption("A supervisor splits your request between research, lookup and action agents, and a reviewer checks "
               "the results. Changes wait for a different person to approve them. Separate parts with ';'.")
    tools = (call("GET", "/v1/tools") or {}).get("tools", []) if "tools:read" in scopes else []
    for t in tools:
        kind = "read-only" if t["annotations"]["readOnlyHint"] else "needs approval"
        st.markdown(f"- **{t['name']}** ({kind}): {t['description']}")
    goal_key = f"goal-{identity}"
    for i, sample in enumerate(requests):
        if st.button(sample, key=f"multi-{identity}-{i}"):
            st.session_state[goal_key] = sample
    goal = st.text_input("Ask the team to do something", key=goal_key)
    runs = st.session_state.setdefault("runs", {})
    if st.button("Run agents", type="primary", disabled="ask" not in scopes) and goal:
        result = call("POST", "/v1/agent/runs", json={"question": goal})
        if result:
            runs[identity] = result
    run = runs.get(identity)
    if run:
        st.subheader(f"Result: {run['status'].replace('_', ' ')}")
        if run.get("tasks"):
            st.dataframe([{k: t[k] for k in ("id", "agent", "input", "status")} for t in run["tasks"]],
                         width="stretch", hide_index=True)
        st.text(run.get("answer") or run.get("error") or "")
        with st.expander("Trace and warnings"):
            st.json({k: run.get(k) for k in ("trace", "warnings", "error")})
        if run["status"] == "awaiting_approval":
            approvers = [r["name"] for r in info["roles"] if "tools:approve" in r["scopes"]]
            st.info(f"To approve: switch Role to one of {', '.join(approvers)} (use a different user id), open "
                    "Approvals, then switch back here and check the status.")
            if st.button("Check approval status"):
                result = call("POST", f"/v1/agent/runs/{run['run_id']}/resume")
                if result:
                    runs[identity] = result
                    st.rerun()

# ---------------------------------------------------------------- records
with records:
    if "records:read" in scopes:
        rows = (call("GET", "/v1/records") or {}).get("records", [])
        st.dataframe(rows, width="stretch")
        st.caption("The non-AI view of what this role can see.")
    else:
        st.info("Your role cannot list records.")

# ---------------------------------------------------------------- approvals
with approvals:
    if "tools:approve" in scopes:
        flash = st.session_state.pop("flash", None)
        if flash:
            st.success(flash)
        items = (call("GET", "/v1/approvals") or {}).get("approvals", [])
        if not items:
            st.info("Nothing to approve yet. Propose a change from the Agent team tab first.")
        for ap in reversed(items):
            with st.container(border=True):
                st.markdown(f"**{ap['tool']}** · `{ap['status']}` · proposed by `{ap['proposed_by']}`")
                st.json(ap["args"])
                action = None
                if ap["status"] == "pending":
                    why = st.text_input("Rationale", key="why" + ap["id"])
                    yes, no = st.columns(2)
                    if yes.button("Approve", key="a" + ap["id"]):
                        action = ("approve", {"rationale": why})
                    if no.button("Reject", key="r" + ap["id"]):
                        action = ("reject", {"rationale": why})
                elif ap["status"] == "executed" and not ap["compensated"]:
                    if st.button("Undo", key="u" + ap["id"]):
                        action = ("compensate", None)
                if action:
                    out = call("POST", f"/v1/approvals/{ap['id']}/{action[0]}", json=action[1])
                    if out:
                        st.session_state["flash"] = f"{ap['tool']}: {out['status']}"
                        st.rerun()
    else:
        st.info("Your role cannot approve actions.")

# ---------------------------------------------------------------- audit
with audit:
    if "audit:read" in scopes:
        events = (call("GET", "/v1/audit?limit=100") or {}).get("events", [])
        st.dataframe([{**e, "detail": json.dumps(e["detail"])} for e in events], width="stretch")
    if "ops:read" in scopes:
        budget = call("GET", "/v1/ops/budget")
        if budget:
            st.metric("p95 latency (ms)", budget["p95_latency_ms"])
            st.metric("Tokens today", f"{budget['tokens_used_today']} / {budget['tenant_budget']}")
    if not scopes & {"audit:read", "ops:read"}:
        st.info("Your role cannot view audit or operations data.")
