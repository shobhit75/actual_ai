# AI Core Engine: Streamlit edition

One Streamlit app, nine domains (fintech, learning, healthcare, ecommerce, HR, logistics, insurance, legal, ITSM),
6 job roles each, a multi-agent team and human approval for every change. It needs **no API key and no separate server**.

## Deploy on Streamlit Community Cloud
1. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
2. **Create app** from this repository: branch `main`, main file `streamlit_app.py`.
3. Deploy. No secrets are needed.

## Run locally
```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

## Try it (fintech)
1. Set **Role** to `ops_analyst`, open **Agent team**, click the *Transfer 5000 cents…* example, then **Run agents**.
2. Set **Role** to `finance_manager`, open **Approvals** and click **Approve**.
3. Switch back to `ops_analyst` and click **Check approval status**.

## Using a real model (optional)
Paste the keys from [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example) into the app's **Secrets** box.
The real model is used only by visitors who type `APP_ACCESS_CODE`; everyone else stays on the mock model.
Token budgets are counted per browser session, so set a spending limit with your model provider and share the code
only with people you trust. This edition has not been tested against a real model.

## What it is not
A demo on synthetic data. Identity is picked in the sidebar (there is no login), and each session's data lives in
memory and is gone on reload. For an API service with persistent storage, Docker and evaluation gates, use
[app_shell](https://github.com/shobhit75/app_shell), which `engine/`, `domains/` and `prompts/` are copied from
(commit `4968da6`). The copy does not update itself.

## Tests
```bash
pip install -r requirements-dev.txt
pytest
```
