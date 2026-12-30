# Docs QA

[![CI](https://github.com/sergidose/rag-docs-chat-api/actions/workflows/ci.yml/badge.svg)](https://github.com/sergidose/rag-docs-chat-api/actions/workflows/ci.yml)

Answers questions from your documentation, **with citations that are checked, or says that it does not know**. Point it to a folder of Markdown or text files. It works with any language model that speaks the OpenAI format, or with none.

On 42 test questions about a real manual (the FastAPI documentation, 91 pages):

| | |
|---|---|
| The right page is in the first 5 results | **96.7%** |
| Questions outside the documentation that get "I do not know" | **91.7%** |
| Questions inside the documentation that get a reply | 86.7% |

These numbers measure the search and the decision to reply, without a language model.

## Try it

```bash
docker compose up --build
curl localhost:8000/ask -H "Content-Type: application/json" \
  -d '{"question": "How do I hash passwords?"}'
```

Every reply has an `outcome`:

- `answered`: written by the language model, with valid citations.
- `passages`: the best passages, when there is no model, it fails, or its citations are wrong.
- `unknown`: the documentation does not cover the question.

The interactive documentation is at http://localhost:8000/docs.

## Use it with your company's documentation

Copy `.env.example` to `.env`, set `DOCS` to your folder and start it again. To get written answers, set a model too:

| Variable | Use |
|---|---|
| `DOCS` | Your folder of `.md` and `.txt` files (Docker Compose) |
| `DOCS_DIR` | The same, when you run it without Compose |
| `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` | Any OpenAI-compatible endpoint, such as OpenAI, Azure, vLLM or a local Ollama |
| `API_KEYS` | Keys accepted in `X-API-Key`, split by commas. Required if there is a model |
| `MIN_SCORE` | From 0 to 1. Higher means more "I do not know". Default: 0.4 |
| `LOG_LEVEL` | Default: `INFO` |

Then write 30 or more questions that your users really ask, with the files that answer them, in the format of [`evals/test.jsonl`](evals/test.jsonl). Include some that the documentation does not answer:

```bash
uv sync
DOCS_DIR=my-docs uv run docs-qa eval my-questions.jsonl
```

That tells you whether it is good enough for your documentation, and lets you adjust `MIN_SCORE`.

## Put it in production

Build an image with your documents inside. A new version of the documentation is then a new image, and going back is easy:

```dockerfile
FROM docs-qa:base
COPY my-docs /docs
ENV DOCS_DIR=/docs
```

[`deploy/kubernetes.yaml`](deploy/kubernetes.yaml) runs two copies without root, with a read-only disk and health checks. `/metrics` has Prometheus metrics, including replies by outcome: many `unknown` replies show what is missing in the documentation. Keep `/metrics` inside your network. Logs are JSON with a request id, and never include the questions.

## Design decisions

- **Two searches, merged.** BM25 finds exact words. Pieces of words cope with typos and endings. Together they put the right page first in 70.0% of the test questions, against 53.3% and 63.3% on their own.
- **It can say no.** The first version always answered: asked about the football world cup, it replied with the billing policy. Now a passage must cover enough of the question, and rare words count more.
- **Citations are checked by code.** If the model cites nothing, or a passage that does not exist, its answer is not shown as an answer. This proves that the source exists, not that the model read it well.
- **No database.** The index takes under a second to build for 942 passages, so it lives in memory and there is nothing to keep in sync.

## Limits

- The search matches words, not meaning. "The browser blocks my frontend" does not find the page about CORS. If your users and your documentation use different words, you need embeddings.
- I wrote the test questions knowing the list of pages, so real users will do worse. The minimum score was chosen on other questions, in `evals/dev.jsonl`.
- It has been tested with a simulated model server, not with a real language model.
- It reads `.md` and `.txt`. Convert PDF and Word files first.

## Development

```bash
uv sync --all-extras && uv run pytest && uv run ruff check . && uv run mypy
```

Code under the MIT license. The example documentation is from FastAPI 0.115.0, by Sebastián Ramírez, [MIT license](examples/fastapi-docs/LICENSE).
