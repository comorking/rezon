# Comorking Lab · Консалтинг, ERP и корпоративная автоматизация · mail@comorking.pro
"""Local web stand with session-scoped quality decisions and test mail."""
import argparse
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import smtplib
import sqlite3
from threading import Lock
import time
from urllib.request import urlopen

from corpus import Corpus, DIRECTORS
from engine import Engine, PURPOSES

ROOT = Path(__file__).resolve().parent


class Problem(ValueError):
    pass


class Mail:
    def __init__(self, port, web):
        self.port = port
        self.web = web.rstrip("/")

    def send(self, case, sender, recipient, kind, body):
        delivery = secrets.token_hex(12)
        msg = EmailMessage()
        msg["From"], msg["To"] = sender, recipient
        msg["Subject"] = f"[РЕЗОН {case}] {kind}"
        msg["Message-ID"] = f"<{delivery}@rezon.test>"
        msg["X-Rezon-Delivery"] = delivery
        msg.set_content(body)
        with smtplib.SMTP("127.0.0.1", self.port, timeout=6) as smtp:
            smtp.send_message(msg)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with urlopen(self.web + "/api/v1/messages?limit=40", timeout=4) as result:
                for item in json.load(result)["messages"]:
                    if item.get("MessageID", "").strip("<>") == delivery + "@rezon.test":
                        return item["ID"]
            time.sleep(0.15)
        raise Problem("SMTP принял письмо. Mailpit пока не подтвердил его получение.")


class Stand:
    def __init__(self, args):
        self.engine = Engine(Corpus(args.corpus))
        self.db = args.db
        self.mail = Mail(args.smtp_port, args.mail_web)
        self.expert = os.getenv("REZON_EXPERT_KEY")
        self.lock = Lock()
        with self.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, session TEXT, natural_key TEXT, payload TEXT, UNIQUE(session, natural_key))")

    def connect(self):
        return sqlite3.connect(self.db, timeout=10)

    def cases(self, session):
        with self.connect() as conn:
            rows = conn.execute("SELECT payload FROM cases WHERE session=? ORDER BY rowid DESC", (session,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def save(self, session, case, key):
        with self.connect() as conn:
            conn.execute("INSERT INTO cases VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                         (case["id"], session, key, json.dumps(case, ensure_ascii=False)))

    def query(self, session, data):
        question = data.get("question", "").strip() if isinstance(data.get("question"), str) else ""
        if not 5 <= len(question) <= 2000:
            raise Problem("Введите вопрос длиной от 5 до 2000 символов.")
        scope, purpose = data.get("scope"), data.get("purpose") or None
        if scope is not None and (not isinstance(scope, list) or not all(isinstance(k, str) and k in DIRECTORS for k in scope)):
            raise Problem("Укажите дирекцию из списка.")
        if purpose is not None and (not isinstance(purpose, str) or purpose not in PURPOSES):
            raise Problem("Выберите назначение оценки.")
        approved = [case for case in self.cases(session) if case["state"] == "approved"]
        return self.engine.answer(question, scope, purpose, approved)

    def open_case(self, session, data):
        answer = self.query(session, data)
        if answer["status"] != "gap":
            raise Problem("Обращение доступно для вопроса с открытым пробелом.")
        question = data["question"].strip()
        key = json.dumps([" ".join(question.lower().split()), answer["scope"], answer["purpose"]], ensure_ascii=False)
        with self.lock:
            with self.connect() as conn:
                row = conn.execute("SELECT payload FROM cases WHERE session=? AND natural_key=?", (session, key)).fetchone()
            if row:
                case = json.loads(row[0])
                if case["state"] != "pending_mail":
                    return case
            else:
                case = {"id":secrets.token_hex(5), "question":question, "topic":answer["topic"],
                        "scope":answer["scope"], "purpose":answer["purpose"], "state":"pending_mail", "timeline":[]}
                self.save(session, case, key)
            scope = ", ".join(DIRECTORS[name] for name in case["scope"]) or "не указана"
            refs = "\n".join(item["title"] + " · п. " + item["ref"] for item in answer["sources"])
            body = f"Вопрос: {question}\nДирекции: {scope}\nЦель: {PURPOSES.get(case['purpose'], 'не указана')}\n\nОснования:\n{refs}"
            mail_id = self.mail.send(case["id"], "employee@rezon.test", "quality@rezon.test", "Обращение", body)
            case["timeline"].append({"kind":"Обращение доставлено в тестовую почту", "mail_id":mail_id})
            case["state"] = "waiting"
            self.save(session, case, key)
            return case

    def reply(self, session, data, supplied_key):
        if not self.expert or not secrets.compare_digest(self.expert.encode(), supplied_key.encode()):
            raise PermissionError("Требуется ключ тестового эксперта.")
        text = data.get("answer")
        if not isinstance(text, str) or not 10 <= len(text.strip()) <= 3000:
            raise Problem("Введите текст разъяснения длиной от 10 до 3000 символов.")
        final = data.get("final") is True
        with self.lock:
            with self.connect() as conn:
                row = conn.execute("SELECT payload, natural_key FROM cases WHERE id=? AND session=?",
                                   (data.get("case"), session)).fetchone()
            if not row:
                raise Problem("Обращение в этой сессии не найдено.")
            case = json.loads(row[0])
            if case["state"] == "approved":
                if final and case["answer"] == text.strip():
                    return case
                raise Problem("Финальное разъяснение по этому обращению уже подтверждено.")
            if case["state"] != "waiting":
                raise Problem("Запрос ещё не подтверждён тестовой почтой.")
            kind = "Финальное тестовое разъяснение" if final else "Промежуточное тестовое письмо"
            mail_id = self.mail.send(case["id"], "quality@rezon.test", "employee@rezon.test", kind, text)
            case["timeline"].append({"kind":kind, "mail_id":mail_id})
            # Промежуточное письмо остаётся в истории обращения.
            if final:
                case.update(state="approved", answer=text.strip(), answer_mail=mail_id)
                case["controls"] = self.engine.check_quality_scope(case)
            self.save(session, case, row[1])
            return case


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def session(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            pass
        cookie = cookies.get("rezon")
        if cookie and re.fullmatch(r"[0-9a-f]{48}", cookie.value):
            return cookie.value, False
        return secrets.token_hex(24), True

    def send_payload(self, content, kind, status=200, session=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if session and session[1]:
            self.send_header("Set-Cookie", f"rezon={session[0]}; HttpOnly; SameSite=Strict; Path=/")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, data, session, status=200):
        self.send_payload(json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8", status, session)

    def do_GET(self):
        session = self.session()
        if self.path == "/":
            self.send_payload((ROOT / "index.html").read_bytes(), "text/html; charset=utf-8", session=session)
        elif self.path == "/robots.txt":
            self.send_payload(b"User-agent: *\nDisallow: /\n", "text/plain")
        elif self.path == "/api/health":
            app = self.server.app
            self.send_json({"documents":4, "clauses":len(app.engine.corpus.items),
                            "model_configured":bool(os.getenv("REZON_MODEL_URL"))}, session)
        elif self.path == "/api/cases":
            self.send_json(self.server.app.cases(session[0]), session)
        else:
            self.send_json({"error":"Страница не найдена."}, session, 404)

    def do_POST(self):
        session, app = self.session(), self.server.app
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 16000:
                raise Problem("Недопустимый размер запроса.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise Problem("Ожидается JSON-объект.")
            if self.path == "/api/ask":
                result = app.query(session[0], data)
            elif self.path == "/api/cases":
                result = app.open_case(session[0], data)
            elif self.path == "/api/quality":
                result = app.reply(session[0], data, self.headers.get("X-Expert-Key", ""))
            else:
                return self.send_json({"error":"Операция не найдена."}, session, 404)
            self.send_json(result, session)
        except PermissionError as exc:
            self.send_json({"error":str(exc)}, session, 403)
        except (Problem, ValueError) as exc:
            self.send_json({"error":str(exc)}, session, 400)
        except (OSError, smtplib.SMTPException):
            self.send_json({"error":"Тестовая почта недоступна. Попробуйте снова."}, session, 503)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--db", required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--smtp-port", type=int, default=1025)
    parser.add_argument("--mail-web", default="http://127.0.0.1:8025")
    args = parser.parse_args()
    app = Stand(args)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.app = app
        print(f"РЕЗОН http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
