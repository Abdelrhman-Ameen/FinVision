# Run FinChat locally

Use Python 3.12 and a running Ollama server. These commands start FinChat on Windows using the same Qwen model as the local RAG tests.

## 1. Install the dependencies

Run these commands from the repository root, where `requirements.txt` and the `rag/` directory are located.

```powershell
py -3.12 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3.5:9b
New-Item -ItemType Directory -Force .local | Out-Null
if (!(Test-Path .local/rag.env)) { Copy-Item rag/rag.env.example .local/rag.env }
```

On macOS and Linux, use `python3.12 -m venv .venv` and `.venv/bin/python` for the Python commands. Use `mkdir -p .local` and copy the settings file if it does not exist.

## 2. Prepare the index and start FinChat

```powershell
& .\.venv\Scripts\python.exe -m rag prepare
& .\.venv\Scripts\python.exe -m rag serve --port 8012
```

Open [FinChat](http://127.0.0.1:8012/) or check [the server status](http://127.0.0.1:8012/api/status). The first preparation downloads the pinned multilingual embedding model and builds a local index in `.local/`. Re-run it after changing the knowledge base, then restart the server to load the updated index.

## 3. Enable public web search if needed

Set `RAG_WEB_SEARCH=exa` in `.local/rag.env` and restart FinChat. The app tries the local knowledge base first when appropriate and can query Exa for missing public evidence. Explicit web requests can go straight to web search. While FinChat is looking for evidence, the chat shows where it is searching.

Set `RAG_WEB_SEARCH=off` to use the local knowledge base only. In Ollama mode, `auto` selects Ollama Web Search when `OLLAMA_API_KEY` is set and Exa otherwise. Exa's hosted search is rate-limited. Configure Gemini with `RAG_PROVIDER=gemini` and `GEMINI_API_KEY` to use cloud generation.

## Run the tests

```powershell
& .\.venv\Scripts\python.exe -m pip install -r rag/requirements-dev.txt
& .\.venv\Scripts\python.exe -m pytest rag/tests -q
& .\.venv\Scripts\python.exe -m rag.evaluate
```

See [RAG details](rag/README.md) and the [chat request state diagram](docs/diagrams/rag-chat-request.md).
