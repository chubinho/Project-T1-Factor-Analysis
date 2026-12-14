"""Необязательный локальный интерфейс к Ollama. Модель выбирает только ID фактов."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .explanation import OllamaProvider


def select_ids(provider, question, facts):
    if not isinstance(question, str) or not 1 <= len(question) <= 500:
        raise ValueError("Некорректный вопрос")
    if not isinstance(facts, list) or not 1 <= len(facts) <= 80:
        raise ValueError("Некорректные факты")
    approved = {}
    for item in facts:
        if not isinstance(item, dict) or set(item) != {"id","text","source"} or not all(
                isinstance(s, str) and 0 < len(s) <= 2000 for s in item.values()):
            raise ValueError("Ошибка формата факта")
        approved[item["id"]] = item
    ids = provider.select(question, facts)
    if (len(approved) != len(facts) or not isinstance(ids, list) or len(ids) > 20
            or any(not isinstance(key, str) or key not in approved for key in ids)):
        raise ValueError("Неизвестный факт")
    return list(dict.fromkeys(ids))


def server(directory, provider, port=8765):
    allowed = {"/": directory/"index.html", "/index.html": directory/"index.html",
               "/control/index.html": directory/"control"/"index.html"}

    class Handler(BaseHTTPRequestHandler):
        def local(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def respond(self, body, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime+"; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = allowed.get(self.path)
            if not self.local() or not path or not path.is_file() or not path.resolve().is_relative_to(directory.resolve()):
                return self.send_error(404)
            page = path.read_bytes().replace(b"<!--LOCAL_ASSISTANT-->", b'<meta name="local-assistant" content="enabled">')
            self.respond(page, "text/html")

        def do_POST(self):
            if (not self.local() or self.path != "/ask" or self.headers.get("Origin") != "http://"+self.headers["Host"]
                    or self.headers.get("Content-Type") != "application/json"):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 64000:
                    return self.send_error(413)
                payload = json.loads(self.rfile.read(size))
                ids = select_ids(provider, payload["question"], payload["facts"])
                self.respond(json.dumps(ids).encode(), "application/json")
            except (OSError, KeyError, ValueError, TypeError):
                self.send_error(502)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Локальные вопросы по готовому дашборду")
    parser.add_argument("--out", type=Path, default=Path("output/calendar"))
    parser.add_argument("--model", required=True, help="Уже установленная локальная модель Ollama")
    args = parser.parse_args()
    if not (args.out/"index.html").is_file():
        parser.error("Сначала соберите HTML")
    with server(args.out, OllamaProvider(args.model, "http://127.0.0.1:11434")) as http:
        print("Откройте http://127.0.0.1:8765/ · остановка Ctrl+C", flush=True)
        http.serve_forever()
