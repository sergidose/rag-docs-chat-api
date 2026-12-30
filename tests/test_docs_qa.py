import http.server
import json
import threading

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError

from docs_qa.answer import LanguageModel, answer
from docs_qa.api import create_app
from docs_qa.config import Settings
from docs_qa.passages import MAX_WORDS, read_folder, split
from docs_qa.search import Index

SHOP = """\ufeffWe open from 9 to 18.

# Shop {#top}

## Returns

You can return a product within 30 days with the receipt.

```bash
# this is a comment, not a heading
echo returns
```

/// tip | Good to know
Refunds take five days.
///

## Shipping
### Islands
Parcels to the Canary Islands take a week.
"""


@pytest.fixture
def docs(tmp_path):
    (tmp_path / "es").mkdir()
    (tmp_path / "index.md").write_text(SHOP, encoding="utf-8")
    (tmp_path / "es" / "index.md").write_text(
        "# Garantía\n\nLa garantía cubre las baterías durante doce meses.", encoding="utf-8"
    )
    (tmp_path / "logo.png").write_bytes(b"\x89PNG")
    return tmp_path


@pytest.fixture
def index(docs):
    return Index(read_folder(docs))


@pytest.fixture
def settings(docs):
    return Settings(docs_dir=docs, min_score=0.4)


def test_split_keeps_everything_with_its_headings():
    passages = list(split(SHOP.lstrip("\ufeff"), "index.md"))
    assert [p.title for p in passages] == [
        "index.md",
        "Shop > Returns",
        "Shop > Shipping > Islands",
    ]
    assert "open from 9" in passages[0].text  # text before the first heading
    assert "# this is a comment" in passages[1].text
    assert "Good to know" in passages[1].text
    assert "///" not in passages[1].text


@pytest.mark.parametrize("text", ["word " * 1000, "\n\n".join(["word " * 100] * 10)])
def test_long_text_is_cut_without_losing_words(text):
    passages = list(split(text, "a.txt", markdown=False))
    assert sum(len(p.text.split()) for p in passages) == 1000
    assert all(len(p.text.split()) <= 2 * MAX_WORDS for p in passages)


def test_files_with_the_same_name_are_told_apart(docs):
    assert {p.source for p in read_folder(docs)} == {"index.md", "es/index.md"}


def test_folder_without_documents_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="no .md or .txt"):
        read_folder(tmp_path)
    with pytest.raises(FileNotFoundError):
        read_folder(tmp_path / "absent")


@pytest.mark.parametrize(
    ("question", "source", "title"),
    [
        ("How many days do I have to return a product?", "index.md", "Shop > Returns"),
        ("shiping to the canary iland", "index.md", "Shop > Shipping > Islands"),
        ("¿Cuánto dura la garantía de las baterías?", "es/index.md", "Garantía"),
    ],
    ids=["plain", "typos", "spanish"],
)
def test_search_finds_the_passage(index, question, source, title):
    best = index.search(question)[0].passage
    assert (best.source, best.title) == (source, title)


@pytest.mark.parametrize("question", ["???", "zzzz", "Who won the football world cup?"])
def test_unrelated_question_is_unknown(index, question):
    result = answer(index, None, question, 5, 0.4)
    assert (result.outcome, result.hits) == ("unknown", [])


class Fake:
    def __init__(self, reply):
        self.reply = reply

    def write(self, question, hits):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.mark.parametrize(
    ("reply", "outcome"),
    [
        ("You have 30 days [1].", "answered"),
        ("You have 30 days.", "passages"),
        ("You have 30 days [9].", "passages"),
        ("You have 30 days [1][0].", "passages"),
        ("NO_ANSWER", "unknown"),
        ("", "passages"),
        (APIConnectionError(request=httpx.Request("POST", "http://llm")), "passages"),
    ],
    ids=["good", "no-citation", "invented", "zero", "no-answer", "empty", "model-down"],
)
def test_model_reply_is_checked(index, reply, outcome):
    question = "How many days to return a product with the receipt?"
    assert answer(index, Fake(reply), question, 3, 0.4).outcome == outcome


def test_language_model_request(index):
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            message = {"role": "assistant", "content": "30 days [1]."}
            body = json.dumps(
                {
                    "id": "1",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "m",
                    "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    model = LanguageModel("m", f"http://127.0.0.1:{server.server_port}/v1", "x")
    assert model.write("return?", index.search("return a product")) == "30 days [1]."
    assert "[1] Shop > Returns" in seen[0]["messages"][1]["content"]
    server.shutdown()


def test_api(settings, monkeypatch):
    monkeypatch.setenv("API_KEYS", "secret")
    with TestClient(create_app(settings), headers={"X-API-Key": "secret"}) as client:
        reply = client.post("/ask", json={"question": "Can I return a product?"}).json()
        assert reply["outcome"] == "passages"
        assert reply["citations"][0]["source"] == "index.md"
        assert client.post("/ask", json={"question": " "}).status_code == 422
        other = client.post("/ask", json={"question": "hi there"}, headers={"X-API-Key": "no"})
        assert other.status_code == 401
        assert 'replies_total{outcome="passages"} 1.0' in client.get("/metrics").text


def test_paid_model_needs_api_keys(docs, monkeypatch):
    monkeypatch.delenv("API_KEYS", raising=False)
    app = create_app(Settings(docs_dir=docs, min_score=0.4, llm_model="m"))
    with pytest.raises(RuntimeError, match="API_KEYS"), TestClient(app):
        pass


def test_empty_settings_mean_the_default(monkeypatch):
    for name in ("DOCS_DIR", "MIN_SCORE", "LLM_MODEL", "LLM_BASE_URL"):
        monkeypatch.setenv(name, "")
    settings = Settings.from_env()
    assert (settings.min_score, settings.llm_model, settings.writer()) == (0.4, None, None)
