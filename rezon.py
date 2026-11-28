# Comorking Lab · Консалтинг, ERP и корпоративная автоматизация · mail@comorking.pro
"""Local web stand with session-scoped quality decisions and test mail."""
import argparse
from contextlib import contextmanager
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from hashlib import sha256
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
from urllib.parse import quote, urlencode
from urllib.request import urlopen

from corpus import Corpus, DIRECTORS
from engine import PURPOSES, detect, response
from evidence_engine import Engine, is_introduction
from synthetic import SyntheticCorpus

ROOT = Path(__file__).resolve().parent


class Problem(ValueError):
    pass


class StaleDialog(Problem):
    def __init__(self, dialog_id, dialog):
        super().__init__('Диалог обновлён в другой вкладке. Ваш вопрос сохранён в поле ввода; проверьте новые сообщения и отправьте его ещё раз.')
        self.dialog = {'id': dialog_id, **dialog}


class Mail:
    def __init__(self, port, web):
        self.port = port
        self.web = web.rstrip("/")

    def search(self, query):
        start = 0
        while True:
            params = urlencode({"query": query, "start": start, "limit": 50})
            with urlopen(self.web + "/api/v1/search?" + params, timeout=3) as response:
                messages = json.load(response)["messages"] or []
            yield from messages
            if len(messages) < 50:
                return
            start += len(messages)

    def read(self, message_id):
        path = "/api/v1/message/" + quote(message_id, safe="") + "/raw"
        with urlopen(self.web + path, timeout=3) as response:
            raw = response.read(65537)
        if len(raw) <= 65536:
            return BytesParser(policy=policy.default).parsebytes(raw)
        return None

    def send(self, case, sender, recipient, kind, body, *, thread=None, final=False):
        payload = json.dumps([case, sender, recipient, kind, body, thread, final], ensure_ascii=False)
        delivery = sha256(payload.encode()).hexdigest()[:32] + "@rezon.test"

        def captured():
            return next((item["ID"] for item in self.search("message-id:" + delivery)
                         if item.get("MessageID", "").strip("<>") == delivery), None)

        if message_id := captured():
            return message_id
        msg = EmailMessage()
        msg["From"], msg["To"] = sender, recipient
        msg["Subject"] = f"[РЕЗОН {case}] {kind}"
        msg["Message-ID"] = f"<{delivery}>"
        if thread:
            msg["In-Reply-To"] = thread
            msg["X-Rezon-Reply"] = "final" if final else "interim"
        msg.set_content(body)
        with smtplib.SMTP("127.0.0.1", self.port, timeout=6) as smtp:
            smtp.send_message(msg)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if message_id := captured():
                return message_id
            time.sleep(0.15)
        raise Problem("SMTP принял письмо. Mailpit пока не подтвердил его получение.")

    def thread(self, case):
        original = self.read(case["timeline"][0]["mail_id"])
        return str(original["Message-ID"]) if original is not None and original["Message-ID"] else None

    def replies(self, case):
        thread = self.thread(case)
        if not thread:
            return
        seen = {step["mail_id"] for step in case["timeline"]}
        matches = self.search(f'from:quality@rezon.test subject:"{case["id"]}"')
        for item in reversed(list(matches)):
            message_id = item["ID"]
            if message_id in seen:
                continue
            message = self.read(message_id)
            if message is None or message["In-Reply-To"] != thread:
                continue
            sender, recipient = message["From"], message["To"]
            if (not sender or sender.defects or len(sender.addresses) != 1
                    or sender.addresses[0].addr_spec.casefold() != "quality@rezon.test"
                    or not recipient or recipient.defects
                    or not any(a.addr_spec.casefold() == "employee@rezon.test" for a in recipient.addresses)):
                continue
            state = message["X-Rezon-Reply"]
            body = message.get_body(preferencelist=("plain",))
            if state not in ("interim", "final") or body is None:
                continue
            text = body.get_content(errors="replace").strip()
            if 10 <= len(text) <= 3000:
                yield message_id, state == "final", text


class Stand:
    def __init__(self, args):
        self.engine = Engine(SyntheticCorpus(args.corpus) if getattr(args, 'synthetic', False) else Corpus(args.corpus))
        self.db = args.db
        self.mail = Mail(args.smtp_port, args.mail_web)
        self.expert = os.getenv("REZON_EXPERT_KEY")
        self.lock = Lock()
        self.dialog_locks = [Lock() for _ in range(64)]
        with self.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, session TEXT, natural_key TEXT, payload TEXT, UNIQUE(session, natural_key))")
            conn.execute("CREATE TABLE IF NOT EXISTS dialogs (id TEXT NOT NULL, session TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(id,session))")
            conn.execute('CREATE TABLE IF NOT EXISTS personal (id TEXT PRIMARY KEY, session TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL)')
            conn.execute('CREATE TABLE IF NOT EXISTS feedback (id TEXT PRIMARY KEY, session TEXT NOT NULL, dialog TEXT NOT NULL, payload TEXT NOT NULL)')

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.db, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def cases(self, session):
        with self.lock:
            with self.connect() as conn:
                rows = conn.execute("SELECT payload, natural_key FROM cases WHERE session=? ORDER BY rowid DESC",
                                    (session,)).fetchall()
            cases = []
            for payload, key in rows:
                case = json.loads(payload)
                try:
                    self.receive(session, case, key)
                except (OSError, ValueError, KeyError, TypeError):
                    # A mailbox outage leaves this case waiting for the next poll.
                    pass
                cases.append(case)
            return cases

    def receive(self, session, case, key):
        if case["state"] != "waiting":
            return
        for mail_id, final, text in self.mail.replies(case):
            kind = "Финальное тестовое разъяснение" if final else "Промежуточное тестовое письмо"
            updated = {**case, "timeline": [*case["timeline"], {"kind": kind, "mail_id": mail_id}]}
            if final:
                updated.update(state="approved", answer=text, answer_mail=mail_id)
                updated["controls"] = self.engine.check_quality_scope(updated)
            self.save(session, updated, key)
            case.update(updated)
            if final:
                break

    def save(self, session, case, key):
        with self.connect() as conn:
            conn.execute("INSERT INTO cases VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                         (case["id"], session, key, json.dumps(case, ensure_ascii=False)))

    def query(self, session, data):
        question = data.get("question", "").strip() if isinstance(data.get("question"), str) else ""
        minimum = 1
        if not minimum <= len(question) <= 2000:
            raise Problem('Опишите вопрос подробнее; ответ на уточнение может быть коротким.')
        scope, purpose = data.get("scope"), data.get("purpose") or None
        if scope is not None and (not isinstance(scope, list) or not all(isinstance(k, str) and k in DIRECTORS for k in scope)):
            raise Problem("Укажите дирекцию из списка.")
        if purpose is not None and (not isinstance(purpose, str) or purpose not in PURPOSES):
            raise Problem("Выберите назначение оценки.")
        dialog_id = data.get('conversation')
        if dialog_id is not None and (not isinstance(dialog_id, str) or not re.fullmatch(r'[0-9a-f]{24}', dialog_id)):
            raise Problem('Некорректный идентификатор диалога.')
        dialog_id = dialog_id or secrets.token_hex(12)
        # One application-level lock bounds in-flight conversation updates. Model
        # work is not performed under the database or mailbox lock.
        dialog_lock = self.dialog_locks[int(sha256((session + dialog_id).encode()).hexdigest()[:8], 16) % len(self.dialog_locks)]
        if not dialog_lock.acquire(timeout=2):
            raise Problem('Предыдущий вопрос ещё проверяется. Повторите через несколько секунд.')
        try:
            with self.connect() as conn:
                row = conn.execute('SELECT payload FROM dialogs WHERE id=? AND session=?', (dialog_id, session)).fetchone()
            dialog = json.loads(row[0]) if row else {'turns': [], 'clarifications': 0, 'revision': 0}
            dialog.setdefault('root_question', question)
            if data.get('revision') is not None and data['revision'] != dialog['revision']:
                raise StaleDialog(dialog_id, dialog)
            detected_scope, detected_purpose = detect(question)
            if dialog['turns']:
                scope = scope if scope is not None else detected_scope or dialog.get('scope')
                purpose = purpose or detected_purpose or dialog.get('purpose')
            approved = [case for case in self.cases(session) if case['state'] == 'approved']
            history = dialog.get('context_turns', dialog['turns'])[-8:]
            pending_options = dialog.get('answer', {}).get('clarification', {}).get('options', [])
            selected_option = question.casefold() in [x.casefold() for x in pending_options]
            new_question = (len(question.split()) >= 3 and re.search(r'\b(?:где|как|кто|какие|какой|можно|допустимо|допускается|что|когда|сколько)\b', question.casefold()))
            follows_condition = re.match(r'^(?:а\s+)?если\b|^а\s+(?:почему|когда|как)\b', question.casefold())
            if new_question and not selected_option and not follows_condition:
                dialog['root_question'] = question
                history = []
                dialog['clarifications'] = 0
            if history and not any(x.get('role') == 'user' and x.get('content') == dialog['root_question'] for x in history):
                history = [{'role': 'user', 'content': dialog['root_question']}, *history]
            facts = {}
            pending_field = dialog.get('answer', {}).get('clarification', {}).get('field')
            if pending_field == 'estimate_approved' and question.casefold().strip(' .!?') in ('да', 'нет'):
                facts['estimate_approved'] = question.casefold().strip(' .!?') == 'да'
            complaint = re.match(r'^(?:(?:этот\s+)?ответ\s+(?:неверн\w*|неправильн\w*|неточн\w*|не\s+подход\w*)|(?:я\s+)?недовол\w*|ты\s+ошиб\w*|это\s+неправильн\w*|неверно|неправильно)(?:[.!?,;:\s]|$)', question.casefold())
            started = time.perf_counter()
            if complaint and dialog.get('answer'):
                feedback_id = secrets.token_hex(8)
                feedback = {'id': feedback_id, 'question': dialog['root_question'], 'revision': dialog['revision'],
                            'answer': dialog['answer'], 'message': question, 'state': 'unreviewed', 'created': time.time()}
                with self.connect() as conn:
                    conn.execute('INSERT INTO feedback VALUES (?,?,?,?)', (feedback_id, session, dialog_id, json.dumps(feedback, ensure_ascii=False)))
                dialog['feedback_id'] = feedback_id
                dialog['feedback_root'] = dialog['root_question']
                dialog['user_feedback'] = [question]
                answer = response('help', 'Замечание сохранено вместе с ответом и его источниками. Что именно не так?', scope or [], purpose,
                    mode='feedback-recorded', feedback={'id': feedback_id, 'state': 'unreviewed'},
                    clarification={'question': 'Что нужно перепроверить?', 'options': ['Не тот документ', 'Пропущено условие', 'Неверный вывод', 'Другое'], 'field': 'feedback_reason'})
            elif pending_field == 'feedback_reason' and dialog.get('feedback_id'):
                with self.connect() as conn:
                    row = conn.execute('SELECT payload FROM feedback WHERE id=? AND session=?', (dialog['feedback_id'], session)).fetchone()
                    if row:
                        feedback = json.loads(row[0]); feedback['reason'] = question
                        conn.execute('UPDATE feedback SET payload=? WHERE id=? AND session=?', (json.dumps(feedback, ensure_ascii=False), dialog['feedback_id'], session))
                dialog.setdefault('user_feedback', []).append(question)
                answer = response('help', 'Причина сохранена. Напишите, какой документ, условие или вывод нужно проверить; замечание будет учтено в этом диалоге. Само замечание не изменяет регламент.', scope or [], purpose, mode='feedback-detail')
            else:
                if dialog.get('user_feedback') and dialog.get('feedback_root') == dialog['root_question']:
                    facts['user_feedback'] = dialog['user_feedback'][-3:]
                answer = self.engine.answer(question, scope, purpose, approved, history=history, facts=facts)
            answer['duration_ms'] = round((time.perf_counter() - started) * 1000, 1)
            dialog['context_turns'] = ([] if is_introduction(question) or answer.get('mode') == 'glossary' else
                [*history, {'role': 'user', 'content': question}, {'role': 'assistant', 'content': answer['text']}][-8:])
            if answer['status'] == 'clarify':
                dialog['clarifications'] += 1
            else:
                dialog['clarifications'] = 0
            if answer['status'] != 'unavailable':
                dialog['scope'], dialog['purpose'] = answer['scope'], answer['purpose']
            dialog['turns'] = [*dialog['turns'], {'role': 'user', 'content': question},
                               {'role': 'assistant', 'content': answer['text'], 'status': answer['status']}][-40:]
            dialog['revision'] += 1
            answer.update(conversation=dialog_id, revision=dialog['revision'],
                          clarification_rounds=dialog['clarifications'])
            if answer['status'] == 'clarify' and dialog['clarifications'] >= 3:
                answer['escalation_due'] = True
            dialog['answer'] = answer
            self.save_dialog(session, dialog_id, dialog)
            if answer.get('escalation_due') and not dialog.get('case'):
                try:
                    ticket = self.open_case(session, {'conversation': dialog_id}, checked=answer)
                    dialog['case'] = ticket['id']
                    answer['case'] = ticket
                except (OSError, Problem, smtplib.SMTPException):
                    answer['escalation_error'] = 'Не удалось подтвердить доставку в тестовую почту. Диалог сохранён, передачу можно повторить.'
                dialog['answer'] = answer
                self.save_dialog(session, dialog_id, dialog)
            return answer
        finally:
            dialog_lock.release()

    def save_dialog(self, session, dialog_id, payload):
        with self.connect() as conn:
            conn.execute('INSERT INTO dialogs VALUES (?,?,?) ON CONFLICT(id,session) DO UPDATE SET payload=excluded.payload',
                         (dialog_id, session, json.dumps(payload, ensure_ascii=False)))

    def latest_dialog(self, session):
        with self.connect() as conn:
            row = conn.execute('SELECT id,payload FROM dialogs WHERE session=? ORDER BY rowid DESC LIMIT 1', (session,)).fetchone()
        return {'id': row[0], **json.loads(row[1])} if row else None

    def personal(self, session, data=None):
        if not getattr(self.engine.corpus, 'synthetic', False):
            raise Problem('Подборка доступна только в синтетической Beta.')
        if data is None:
            with self.connect() as conn:
                return [json.loads(row[0]) for row in conn.execute('SELECT payload FROM personal WHERE session=? ORDER BY rowid DESC LIMIT 100', (session,))]
        kind = data.get('kind')
        if kind not in ('solution', 'proposal'):
            raise Problem('Неизвестный тип записи.')
        item = {'id': secrets.token_hex(8), 'kind': kind, 'synthetic': True, 'created': time.time()}
        if kind == 'solution':
            dialog = self.latest_dialog(session)
            if not dialog or data.get('conversation') != dialog['id'] or data.get('revision') != dialog['revision']:
                raise Problem('Сохраните последнее решение текущего диалога.')
            if dialog['answer']['status'] in ('unavailable', 'clarify'):
                raise Problem('Пока нет завершённого решения для сохранения.')
            item.update(question=dialog['root_question'], answer=dialog['answer'], corpus_version=self.engine.corpus.version)
        else:
            text = data.get('text')
            if not isinstance(text, str) or not 10 <= len(text.strip()) <= 2000:
                raise Problem('Опишите предложение: от 10 до 2000 символов.')
            item.update(text=text.strip(), state='На рассмотрении', decision=None)
        with self.connect() as conn:
            count = conn.execute('SELECT count(*) FROM personal WHERE session=?', (session,)).fetchone()[0]
            if count >= 100:
                raise Problem('Достигнут лимит 100 записей демонстрационной сессии.')
            conn.execute('INSERT INTO personal VALUES (?,?,?,?)', (item['id'], session, kind, json.dumps(item, ensure_ascii=False)))
        return item

    def open_case(self, session, data, checked=None):
        dialog_id = data.get('conversation')
        dialog = None
        if dialog_id:
            with self.connect() as conn:
                row = conn.execute('SELECT payload FROM dialogs WHERE id=? AND session=?', (dialog_id, session)).fetchone()
            if not row:
                raise Problem('Диалог не найден в этой сессии.')
            dialog = json.loads(row[0])
            if data.get('revision') is not None and data['revision'] != dialog['revision']:
                raise Problem('Это уточнение относится к предыдущему шагу. Используйте последний ответ.')
        answer = checked or (dialog['answer'] if dialog else self.query(session, data))
        if answer['status'] not in ('gap', 'conflict', 'clarify'):
            raise Problem("Обращение доступно для вопроса с открытым пробелом.")
        question = ('\n'.join(x['content'] for x in dialog['turns'] if x['role'] == 'user') if dialog else data['question']).strip()
        key = json.dumps(['dialog', dialog_id] if dialog_id else [" ".join(question.lower().split()), answer['scope'], answer['purpose']], ensure_ascii=False)
        with self.lock:
            with self.connect() as conn:
                row = conn.execute("SELECT payload FROM cases WHERE session=? AND natural_key=?", (session, key)).fetchone()
            if row:
                case = json.loads(row[0])
                if case["state"] != "pending_mail":
                    return case
            else:
                case = {"id":secrets.token_hex(5), "question":question, "topic":answer["topic"],
                        "scope":answer["scope"], "purpose":answer["purpose"], "state":"pending_mail", "timeline":[],
                        'corpus_version': self.engine.corpus.version}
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
            self.receive(session, case, row[1])
            if case["state"] == "approved":
                if final and case["answer"] == text.strip():
                    return case
                raise Problem("Финальное разъяснение по этому обращению уже подтверждено.")
            if case["state"] != "waiting":
                raise Problem("Запрос ещё не подтверждён тестовой почтой.")
            thread = self.mail.thread(case)
            if not thread:
                raise Problem("Не удалось связать ответ с исходным письмом.")
            kind = "Финальное тестовое разъяснение" if final else "Промежуточное тестовое письмо"
            mail_id = self.mail.send(case["id"], "quality@rezon.test", "employee@rezon.test",
                                     kind, text.strip(), thread=thread, final=final)
            self.receive(session, case, row[1])
            if mail_id not in {step["mail_id"] for step in case["timeline"]}:
                raise Problem("Письмо доставлено, но ещё не принято в обращение.")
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
        if session:
            secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' else ''
            self.send_header("Set-Cookie", f"rezon={session[0]}; HttpOnly; SameSite=Strict; Path=/; Max-Age=604800{secure}")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, data, session, status=200):
        self.send_payload(json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8", status, session)

    def do_GET(self):
        session = self.session()
        asset = re.fullmatch(r'/static/((?:assets/)?[a-z0-9_.-]+)', self.path)
        if asset:
            path = ROOT / 'static' / asset[1]
            media = {'.mjs': 'text/javascript', '.css': 'text/css', '.webp': 'image/webp', '.svg': 'image/svg+xml'}
            if re.fullmatch(r'demo-[a-f0-9]{24}\.mp4', asset[1]) and path.is_file():
                return self.send_payload(path.read_bytes(), 'video/mp4')
            if path.suffix in media and path.is_file():
                return self.send_payload(path.read_bytes(), media[path.suffix])
            return self.send_json({'error': 'Страница не найдена.'}, session, 404)
        if self.path == '/api/beta/personal':
            beta = getattr(self.server, 'beta', None)
            return self.send_json(beta.personal(session[0]) if beta else [], session)
        if self.path.startswith('/api/beta/'):
            beta = getattr(self.server, 'beta', None)
            if beta is None:
                return self.send_json({'error': 'Корпус Beta не подключён.'}, session, 503)
            if self.path == '/api/beta/dialog':
                return self.send_json(beta.latest_dialog(session[0]), session)
            if self.path == '/api/beta/cases':
                return self.send_json(beta.cases(session[0]), session)
            return self.send_json({'error': 'Страница не найдена.'}, session, 404)
        if self.path == "/":
            self.send_payload((ROOT / "dialog.html").read_bytes(), "text/html; charset=utf-8", session=session)
        elif self.path == "/robots.txt":
            self.send_payload(b"User-agent: *\nDisallow: /\n", "text/plain")
        elif self.path == "/api/health":
            app = self.server.app
            self.send_json({"documents":4, "clauses":len(app.engine.corpus.items),
                            "model_configured":bool(os.getenv("REZON_MODEL_URL"))}, session)
        elif self.path == "/api/cases":
            self.send_json(self.server.app.cases(session[0]), session)
        elif self.path == '/api/dialog':
            self.send_json(self.server.app.latest_dialog(session[0]), session)
        elif self.path == '/beta':
            self.send_payload((ROOT / 'dialog.html').read_bytes(), 'text/html; charset=utf-8', session=session)
        else:
            self.send_json({"error":"Страница не найдена."}, session, 404)

    def do_POST(self):
        session, app = self.session(), self.server.app
        route = self.path
        if route.startswith('/api/beta/'):
            app = getattr(self.server, 'beta', None)
            if app is None:
                return self.send_json({'error': 'Корпус Beta не подключён.'}, session, 503)
            route = route.replace('/api/beta/', '/api/', 1)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 16000:
                raise Problem("Недопустимый размер запроса.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise Problem("Ожидается JSON-объект.")
            if route == '/api/personal':
                result = app.personal(session[0], data)
            elif route == "/api/ask":
                result = app.query(session[0], data)
            elif route == '/api/preview':
                text = data.get('question')
                if not isinstance(text, str) or len(text) > 2000:
                    raise Problem('Недопустимый черновик.')
                result = app.engine.preview(text)
            elif route == "/api/cases":
                result = app.open_case(session[0], data)
            elif route == "/api/quality":
                result = app.reply(session[0], data, self.headers.get("X-Expert-Key", ""))
            else:
                return self.send_json({"error":"Операция не найдена."}, session, 404)
            self.send_json(result, session)
        except StaleDialog as exc:
            self.send_json({'error': str(exc), 'dialog': exc.dialog}, session, 409)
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
    packaged_beta = Path(__file__).parent / 'beta'
    parser.add_argument('--beta-corpus', type=Path, default=os.getenv('REZON_BETA_CORPUS') or (packaged_beta if packaged_beta.is_dir() else None))
    args = parser.parse_args()
    app = Stand(args)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.app = app
        if args.beta_corpus:
            beta_args = argparse.Namespace(**vars(args))
            beta_args.corpus, beta_args.db, beta_args.synthetic = args.beta_corpus, str(args.db) + '.beta', True
            server.beta = Stand(beta_args)
        print(f"РЕЗОН http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
