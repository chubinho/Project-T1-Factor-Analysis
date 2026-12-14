"""Локальный сервер дашборда с API МАИ или Ollama."""
import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .explanation import OllamaProvider
from .mai_provider import MAIProvider


def validate(question, facts):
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
    if len(approved) != len(facts):
        raise ValueError("Повтор источника")
    return approved


def select_ids(provider, question, facts):
    approved = validate(question, facts)
    ids = provider.select(question, facts)
    if (len(approved) != len(facts) or not isinstance(ids, list) or len(ids) > 20
            or any(not isinstance(key, str) or key not in approved for key in ids)):
        raise ValueError("Неизвестный факт")
    return list(dict.fromkeys(ids))


def explain(provider, payload):
    question, facts = payload["question"], payload["facts"]
    approved = validate(question, facts)
    history = payload.get("history", [])
    if not isinstance(history, list) or len(history) > 3 or any(
        not isinstance(q, str) or len(q) > 500 for q in history
    ):
        raise ValueError("Некорректная история")
    result = provider.explain(question, facts, history)
    if not isinstance(result, dict) or set(result) != {"blocks"}:
        raise ValueError("Ошибка формата")
    blocks = result["blocks"]
    if not isinstance(blocks, list) or len(blocks) > 3:
        raise ValueError("Ошибка абзацев")
    for block in blocks:
        if not isinstance(block, dict) or set(block) != {"text", "refs"}:
            raise ValueError("Ошибка ответа")
        text, refs = block["text"], block["refs"]
        if (not isinstance(text, str) or not text.strip() or len(text) > 600
                or any(c.isnumeric() or c in "₽%$<>" for c in text)
                or not isinstance(refs, list) or not 1 <= len(refs) <= 5
                or any(not isinstance(k, str) or k not in approved for k in refs)):
            raise ValueError("Неподтверждённый текст или источник")
    evidence = {k: approved[k] for b in blocks for k in b["refs"]}
    if blocks and not provider.verify(blocks, evidence):
        raise ValueError("Проверка оснований не пройдена")
    return result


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
            from html import escape
            label = escape(getattr(provider, "label", "локальная модель"), quote=True)
            marker = f'<meta name="local-assistant" content="enabled" data-label="{label}">'.encode()
            if isinstance(provider, MAIProvider):
                marker = marker[:-1] + b' data-explain="true">'
            page = path.read_bytes().replace(b"<!--LOCAL_ASSISTANT-->", marker)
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
                if payload.get("mode") == "explain" and isinstance(provider, MAIProvider):
                    ids = explain(provider, payload)
                else:
                    ids = select_ids(provider, payload["question"], payload["facts"])
                self.respond(json.dumps(ids).encode(), "application/json")
            except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
                self.log_error("Assistant request failed (%s)", type(exc).__name__)
                self.send_error(502)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Локальные вопросы по готовому дашборду")
    parser.add_argument("--out", type=Path, default=Path("output/calendar"))
    parser.add_argument("--provider", choices=["mai", "ollama"], default="mai")
    parser.add_argument("--model", help="По умолчанию qwen3.8-flash-next для МАИ")
    parser.add_argument("--base-url", default="https://api-ai.mai.ru/v1")
    parser.add_argument("--ca-file", type=Path, default=os.getenv("MAI_CA_FILE"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--prompt-key", action="store_true", help="Запросить отсутствующий ключ в терминале")
    parser.add_argument("--open", action="store_true", help="Открыть дашборд в браузере")
    args = parser.parse_args()
    if not (args.out/"index.html").is_file():
        parser.error("Сначала соберите HTML")
    try:
        if args.provider == "mai":
            key = os.getenv("MAI_API_KEY", "").strip()
            if not key and args.prompt_key:
                import getpass
                import sys
                if not sys.stdin.isatty():
                    parser.error("Для скрытого ввода откройте Терминал")
                while not key:
                    key = getpass.getpass("Ключ API МАИ (скрытый ввод): ").strip()
            provider = MAIProvider(key, args.model or "qwen3.8-flash-next",
                                   args.base_url, args.ca_file)
        else:
            if not args.model:
                parser.error("Для Ollama укажите --model")
            provider = OllamaProvider(args.model, "http://127.0.0.1:11434")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    with server(args.out, provider, args.port) as http:
        print(f"Откройте http://127.0.0.1:{args.port}/ · остановка Ctrl+C", flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{http.server_port}/")
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            print("Сервер остановлен.")
