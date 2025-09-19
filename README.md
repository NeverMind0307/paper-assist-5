
PaperAssist — Streamlit AI-assisted paper revision
===============================================

How to run (Linux / macOS)
--------------------------
1. Unzip the package.
2. (Recommended) Create a virtual environment:
   python -m venv venv
   source venv/bin/activate
3. Install requirements:
   pip install -r requirements.txt
4. Put your OpenAI API key in environment variable named in config.json (default: OPENAI_API_KEY) or paste it into the sidebar field at runtime.
5. Edit config.json to fill model names or endpoints and adjust prompts / error list as needed.
6. Run:
   streamlit run streamlit_app.py

How to run (Windows)
--------------------
1. Unzip the package.
2. pip install -r requirements.txt
3. Set environment variable (PowerShell):
   $env:OPENAI_API_KEY = "sk-..."
4. streamlit run streamlit_app.py

Notes
-----
- The app supports calling OpenAI's REST API directly (no client library required) or a custom endpoint. Update `config.json` accordingly.
- The app expects fine-tuned models to return JSON for structured parsing; otherwise it will display raw text.
- This is a reference implementation. You may want to add authentication, storage, and stronger input validation for production.
