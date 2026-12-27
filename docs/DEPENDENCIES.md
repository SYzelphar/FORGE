# Dependencies

All versions are pinned (`backend/requirements*.txt`, `frontend/package.json` with exact versions).
Installed 2026-12-06 on CPython 3.14.6 / Windows 11 from wheels.

## Backend runtime

| Package | Version | Why FORGE needs it | Maintainer |
|---|---|---|---|
| fastapi | 0.165.2 | HTTP API (brief) | FastAPI team |
| uvicorn | 0.55.0 | ASGI server | Encode / Kludex |
| pydantic | 2.14.4 | request schemas, structured LLM output validation (brief) | Pydantic team |
| pydantic-settings | 2.16.4 | environment / `.env` configuration | Pydantic team |
| python-multipart | 0.0.34 | multipart ZIP uploads in FastAPI | Kludex |
| langgraph | 1.2.25 | investigation StateGraph (brief) | LangChain Inc |
| google-genai | 3.7.0 | official Gemini SDK (brief) | Google |
| openai | 3.76.1 | official OpenAI SDK (ADR-033; added 2026-12-23) | OpenAI |
| anthropic | 2.25.0 | official Anthropic SDK (ADR-033; added 2026-12-23) | Anthropic |
| tree-sitter | 0.27.0 | parser runtime (brief) | tree-sitter org |
| tree-sitter-python / -javascript / -typescript | 0.25.0 / 0.25.0 / 0.23.2 | grammars | tree-sitter org |
| onnxruntime | 1.32.0 | runs bge-small and the bge cross-encoder from their official ONNX exports (ADR-028) | Microsoft |
| tokenizers | 0.23.3 | each model's own `tokenizer.json` (the fast tokenizer Transformers uses) | Hugging Face |
| huggingface-hub | 2.6.0 | downloads the pinned model files once into the local cache | Hugging Face |
| faiss-cpu | 1.16.1 | vector index (brief) | Meta (community wheels) |
| numpy | 2.5.5 | vectors | NumPy |
| pathspec | 1.1.1 | `.gitignore` matching | cpburnz |

Transitive packages (langchain-core, httpx, jiter, docstring_parser, …) are pulled in by these.

**Optional PyTorch runtime** (`backend/requirements-torch.txt`, `FORGE_MODEL_RUNTIME=torch`): torch 2.15.0
(CPU or CUDA build, PyTorch Foundation) and sentence-transformers 6.3.0 (Hugging Face). They are needed only
for a GPU or for `scripts/check_onnx_parity.py`; before ADR-028 they were the default runtime.

## Backend development

| Package | Version | Why |
|---|---|---|
| pytest | 9.2.0 | test suite (also pinned in the sandbox image) |
| httpx | 0.29.0 | FastAPI `TestClient` |

## Frontend

| Package | Version | Why |
|---|---|---|
| react, react-dom | 19.3.1 | UI (brief) |
| vite, @vitejs/plugin-react | 8.4.1, 6.3.1 | dev server and build |
| typescript | 7.0.2 | type checking (brief) |
| tailwindcss, @tailwindcss/vite | 4.3.5 | styling (brief) |
| react-markdown, remark-gfm | 10.1.0, 4.0.1 | render model Markdown without raw HTML |
| lucide-react | 1.88.0 | icon set |
| @types/react, @types/react-dom | 19.3.3, 19.3.0 | types |

## Packaging and CI (ADR-026, ADR-029)

| Item | Version | Why |
|---|---|---|
| `node` base image | 26-slim | builds the UI in the first Dockerfile stage (matches the 26.14 LTS used for development) |
| `python` base image | 3.14-slim | backend runtime (matches development) |
| `git` (Debian package) | from the base image's repositories | FORGE's hardened clone of public repositories |
| `docker` CLI image | 29-cli | copies only the `docker` binary, and only into the opt-in `sandbox` stage |
| `pyinstaller` | 6.22.3 | freezes the backend for the desktop app; build-time only (`backend/requirements-build.txt`) |
| `electron` | 45.7.0 | desktop shell: the window, the backend's lifecycle, encrypted key storage (`desktop/`, ADR-029) |
| `electron-builder` | 26.18.0 | builds the Windows installer (NSIS) from the shell, the frozen backend and the UI |
| `actions/checkout`, `actions/setup-python`, `actions/setup-node` | v7 | GitHub's own actions for CI checkout and toolchains; CI runs with read-only permissions |

## Deliberately not used

`rank-bm25` (in-house BM25, ADR-007), SQLAlchemy (stdlib sqlite3, ADR-002), GitPython / docker SDK (CLIs
with fixed arguments, ADR-014/016), langchain-google-genai (direct SDK, ADR-011), a router or state library
in the frontend (ADR-018).

## Toolchain installed for the build

Node.js 26.14.0 LTS from the official portable zip (SHA-256 verified against `SHASUMS256.txt`) at
`%LOCALAPPDATA%\Programs\node-v26.14.0-win-x64` (PATH not modified). Python 3.14 and Git were installed with their standard installers.
