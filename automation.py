# Comorking Lab · Консалтинг, ERP и корпоративная автоматизация · mail@comorking.pro
"""Start an isolated REZON stack and verify the contest demo over HTTP."""
import argparse
from contextlib import ExitStack
from datetime import datetime
from email.message import EmailMessage
from email.parser import BytesParser
from email import policy
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import smtplib
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from zipfile import ZIP_DEFLATED, ZipFile
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
RUNTIME = PROJECT / "_run"
SOURCES = PROJECT / "context" / "2026-11-26" / "sources"
QWEN = "Qwen3-4B-Q4_K_M.gguf"
QUESTION = "Можно ли использовать бюджетную оценку одним файлом для совместного RFI?"
PARAPHRASE = "Допустима одна общая бюджетная оценка двух дирекций?"
FINAL = "Тестовое разъяснение. Для совместного RFI допустим один файл с раздельными разделами. По части Техдирекции приложите финальный согласованный расчёт."


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_http(url, seconds, process):
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        if process.poll() is not None:
            raise RuntimeError(f"Service stopped with code {process.returncode}. See process log.")
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError):
            time.sleep(0.25)
    raise RuntimeError(f"Service readiness deadline: {url}")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def launch(resources, directory, name, command, env=None):
    with (directory / f"{name}.log").open("wb") as log:
        proc = subprocess.Popen(
            command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    resources.callback(stop, proc)
    return proc


def start(resources, args, directory):
    env = os.environ.copy()
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    expert_key = secrets.token_urlsafe(18)
    env["REZON_EXPERT_KEY"] = expert_key
    mail_web_port, smtp_port = port(), port()
    mail_web = f"http://127.0.0.1:{mail_web_port}"
    mailpit = args.runtime / "mailpit" / ("mailpit.exe" if os.name == "nt" else "mailpit")
    mail = launch(resources, directory, "mailpit", [str(mailpit), "--listen", f"127.0.0.1:{mail_web_port}",
                  "--smtp", f"127.0.0.1:{smtp_port}", "--database", str(directory / "mail.db")])
    wait_http(mail_web + "/api/v1/messages", 12, mail)
    model_file = args.runtime / QWEN
    local_model = False
    if args.model and not env.get("REZON_MODEL_URL"):
        model_port = port()
        server = args.runtime / "llama" / ("llama-server.exe" if os.name == "nt" else "llama-server")
        model = launch(resources, directory, "model", [str(server), "-m", str(model_file), "--host", "127.0.0.1",
                       "--port", str(model_port), "--ctx-size", "4096", "--alias", "qwen3-4b", "--jinja"])
        wait_http(f"http://127.0.0.1:{model_port}/health", 65, model)
        env["REZON_MODEL_URL"] = f"http://127.0.0.1:{model_port}/v1"
        env["REZON_MODEL"] = "qwen3-4b"
        local_model = True
    if not args.model:
        env.pop("REZON_MODEL_URL", None)
    app_port = args.port or port()
    app_url = f"http://127.0.0.1:{app_port}"
    app = launch(resources, directory, "stand", [sys.executable, str(ROOT / "rezon.py"), "--corpus", str(args.corpus),
                 "--db", str(directory / "stand.db"), "--port", str(app_port),
                 "--smtp-port", str(smtp_port), "--mail-web", mail_web], env=env)
    wait_http(app_url + "/api/health", 12, app)
    return app_url, mail_web, expert_key, local_model, smtp_port


class Client:
    def __init__(self, address):
        self.address = address
        self.http = build_opener(HTTPCookieProcessor(CookieJar()))

    def fetch(self, path, data=None, headers=None):
        req = Request(self.address + path, json.dumps(data, ensure_ascii=False).encode() if data is not None else None,
                      {"Content-Type":"application/json", **(headers or {})})
        try:
            with self.http.open(req, timeout=75) as result:
                return result.status, result.read(), result.headers
        except HTTPError as error:
            return error.code, error.read(), error.headers

    def api(self, path, data=None, headers=None, expect=200):
        code, body, _ = self.fetch(path, data, headers)
        result = json.loads(body)
        check(code == expect, f"{path}: HTTP {code}, expected {expect}: {result}")
        return result


def check(condition, description):
    if not condition:
        raise AssertionError(description)


def verify(address, mail_web, key, report, smtp_port):
    checks = report["checks"]
    client = Client(address)
    code, html, headers = client.fetch("/")
    check(code == 200 and 'id="ask"' in html.decode() and "noindex" in headers["X-Robots-Tag"], "Web stand and noindex")
    checks.append("Веб-форма, cookie сессии и запрет индексации")
    health = client.api("/api/health")
    check(health["documents"] == 4 and health["clauses"] > 100, "Four indexed documents")
    report["index"] = health

    def ask(question, status, **conditions):
        started = time.monotonic()
        result = client.api("/api/ask", {"question":question, **conditions})
        report["answers"].append({"question":question, "status":result["status"],
                                  "seconds":round(time.monotonic() - started, 3), "usage":result.get("usage"),
                                  "sources":[s["id"] for s in result["sources"]]})
        check(result["status"] == status, f"{question}: expected {status}; received {result}")
        return result

    for question in ("что ты умеешь и зачем ты мне?", "Что умеет РЕЗОН?", "Чем ты можешь помочь мне?",
                     "для чего ты мне?", "Для чего ты нужен?", "Как пользоваться РЕЗОНом?"):
        help_answer = ask(question, "help")
        check(not help_answer["sources"] and "Попробуйте" in help_answer["text"],
              "A capability question explains the agent without citing regulations")
    client.api("/api/cases", {"question": "для чего ты мне?"}, expect=400)
    ask("Для чего нужна бюджетная оценка?", "clarify")
    checks.append("Вопрос о возможностях РЕЗОНа не создаёт обращение в службу качества")

    from corpus import terms
    from engine import detect

    for short, full in (
        ("РП", "руководитель проекта"), ("РСП", "руководитель сервисного проекта"),
        ("ДИБ", "дирекция информационной безопасности"), ("УИБ", "управление информационной безопасности"),
        ("КП", "коммерческое предложение"), ("ТКП", "технико-коммерческое предложение"),
        ("НМЦК", "начальная максимальная цена контракта"), ("ЗНИ", "запрос на изменение"),
        ("ИСУП", "корпоративная система управления проектами"), ("КСУП", "ИСУП"),
        ("ПО", "программное обеспечение"), ("RFI", "Request for Information"),
    ):
        check(terms(short) == terms(full), f"Glossary alias: {short}")
    for a, b in (("РП", "РСП"), ("КП", "ТКП"), ("КС-2", "КС-3"), ("УИБ", "ДИБ"), ("ПО", "по")):
        check(terms(a) != terms(b), f"Distinct glossary terms: {a} / {b}")
    check(detect("НМЦК ДИБ") == (["ib"], "nmc") and detect("УИБ")[0] == [], "Glossary scope")
    checks.append("Глоссарий: сокращения, полные названия и различия близких терминов")

    prompt = "Можно ли использовать бюджетную оценку для подачи в конкурс?"
    clarification = ask(prompt, "clarify")
    check(clarification["missing"] == "scope", "Missing directorate")
    direct = ask(prompt, "confirmed", scope=["dbr"])
    check([p["id"] for p in direct["sources"]] == ["dbr-2.4"] and "RFI" in direct["sources"][0]["text"], "Exact DBR provision")
    checks.append("Уточнение дирекции → подтверждённый ответ → пункт 2.4")
    two = {"question":QUESTION, "scope":["dbr","tech"], "purpose":"rfi"}
    gap = ask(**two, status="gap")
    check(len(gap["sources"]) == 2 and "Важно!" in gap["sources"][1]["text"], "Two applicable sources and exact clause continuation")
    checks.append("Раздельные основания и пробел по совместному RFI")
    case = client.api("/api/cases", two)
    again = client.api("/api/cases", two)
    check(case == again and case["state"] == "waiting" and len(case["timeline"]) == 1, "Idempotent escalation")
    checks.append("Отправка в Mailpit и защита от дубля обращения")
    reply = {"case":case["id"], "answer":"Тест. Уточняем применимость, финального ответа пока нет.", "final":False}
    client.api("/api/quality", reply, {"X-Expert-Key":"invalid"}, expect=403)
    interim = client.api("/api/quality", reply, {"X-Expert-Key":key})
    check(interim["state"] == "waiting", "Interim mail does not approve")
    ask(**two, status="gap")
    checks.append("Ключ роли эксперта и промежуточное письмо")
    reply.update(answer=FINAL, final=True)
    approved = client.api("/api/quality", reply, {"X-Expert-Key":key})
    duplicate = client.api("/api/quality", reply, {"X-Expert-Key":key})
    check(approved == duplicate and len(approved["timeline"]) == 3, "Idempotent final approval")
    final = ask(PARAPHRASE, "quality", scope=two["scope"], purpose="rfi")
    check(final["text"] == FINAL and final["quality"]["mail_id"] == approved["answer_mail"], "Approved evidence and attribution")
    checks.append("Финальное разъяснение, повторная выдача и атрибуция")
    check([item["uses_quality"] for item in approved["controls"]] == [True, False], "Stored control pair")
    report["control_pair"] = approved["controls"]
    checks.append("Сохранена и проверена пара контрольных случаев")
    boundary = ask(PARAPHRASE, "confirmed", scope=two["scope"], purpose="nmc")
    check("другой цели" in boundary["text"] and "quality" not in boundary and len(boundary["sources"]) == 2,
          "Change only purpose and fail closed")
    ask("Подходит ли бюджетная оценка для RFI Технической дирекции?", "conditional")
    checks.append("Одна изменённая цель и соседняя дирекция")
    outsider = Client(address)
    check(not outsider.api("/api/cases"), "Session data isolation")
    separate = outsider.api("/api/ask", two)
    check(separate["status"] == "gap", "Other session cannot use test decisions")
    _, raw, _ = Client(mail_web).fetch("/api/v1/messages")
    messages = json.loads(raw)["messages"]
    check(len(messages) == 3, "Exactly three captured SMTP deliveries")
    report["mail"] = {"messages":len(messages), "final_message":approved["answer_mail"]}
    checks.append("Ровно три SMTP-доставки и изоляция тестовых разъяснений")

    incoming = outsider.api("/api/cases", two)
    original_id = incoming["timeline"][0]["mail_id"]
    with urlopen(f"{mail_web}/api/v1/message/{original_id}/raw", timeout=4) as raw_message:
        original = BytesParser(policy=policy.default).parse(raw_message)
    for sender, thread, state in (
        ("unverified@rezon.test", original["Message-ID"], "waiting"),
        ("quality@rezon.test", "<other-case@rezon.test>", "waiting"),
        ("quality@rezon.test", original["Message-ID"], "approved"),
    ):
        msg = EmailMessage()
        msg["From"], msg["To"] = sender, "employee@rezon.test"
        msg["Subject"] = f'Re: [РЕЗОН {incoming["id"]}] Обращение'
        msg["In-Reply-To"] = thread
        msg["X-Rezon-Reply"] = "final"
        msg.set_content(FINAL)
        with smtplib.SMTP("127.0.0.1", smtp_port, timeout=6) as transport:
            transport.send_message(msg)
        received = outsider.api("/api/cases")[0]
        check(received["state"] == state, "Inbound reply must match sender and originating message")
        check(len(received["timeline"]) == (2 if state == "approved" else 1), "Only a valid reply is stored")
    check(outsider.api("/api/cases")[0] == received, "Inbound message is processed once")
    learned = outsider.api("/api/ask", two)
    check(learned["status"] == "quality" and learned["quality"]["mail_id"] == received["answer_mail"],
          "Independent inbound SMTP reply is used as evidence")
    checks.append("Входящее письмо без формы эксперта, автор, связь с обращением и повторный ответ")

    ask("Какую премию я получу за сделку?", "outside")
    checks.append("Вопрос вне корпуса")
    appointment = ask("Кто получает письмо из CRM, чтобы назначить руководителя проекта по информационной безопасности?",
                      "confirmed")
    check(appointment["sources"][0]["id"] == "ib-2.1", "Project appointment source")
    for fact, status, clause in (("прислал подписанное гарантийное письмо", "confirmed", "dbr-8.4"),
                                 ("без гарантийного письма", "confirmed", "dbr-8.5"),
                                 ("не прислал подписанное гарантийное письмо", "confirmed", "dbr-8.5"),
                                 ("прислал не подписанное гарантийное письмо", "clarify", None),
                                 ("упомянул гарантийное письмо", "clarify", None)):
        result = ask(f"ДБРЦТ. Заказчик {fact}. Что требуется для начала работ до заключения договора?", status)
        if clause:
            check(result["sources"][0]["id"] == clause, "Applicable guarantee-letter provision")
        else:
            check(result["missing"] == "letter", "Missing signed-letter condition")
    checks.append("Назначение по CRM и применимость нормы по гарантийному письму")
    if health["model_configured"]:
        result = client.api("/api/ask", {"question":"ИБ, пресейл. Можно передать клиенту официальное коммерческое "
                                                   "предложение без разрешения пресейл-архитектора, "
                                                   "если продаём пакетное предложение?"})
        usage = result.get("usage") or {}
        check(isinstance(usage.get("prompt_tokens"), int) and isinstance(usage.get("completion_tokens"), int),
              f"Actual model usage: {usage}")
        check(result["status"] == "confirmed" and result["sources"][0]["id"] == "ib-sales-2.3",
              "Model selected the applicable presales exception")
        report["model_probe"] = {"status":result["status"], "mode":result.get("mode"), "usage":usage,
                                 "sources":[item["id"] for item in result["sources"]]}
        checks.append("Реальный запрос в модель и измерение токенов")


def save_economy(directory, report, source):
    model = report.get("model_probe")
    if not report["local_model"] or not model:
        return
    try:
        from openpyxl import load_workbook
    except ImportError:
        return
    templates = list(source.glob("ИИкузница*экономики*.xlsx"))
    if len(templates) != 1:
        return
    book = load_workbook(templates[0])
    sheet = book["Расчёт"]
    usage = model["usage"]
    values = ["Выбор цитаты · один измеренный модельный запрос", "Qwen3-4B Q4_K_M",
              1, usage["prompt_tokens"], usage["completion_tokens"], 0, 0, "₽"]
    for col, value in enumerate(values, 1):
        sheet.cell(9, col, value)
    sheet["A17"] = "Локальный CPU. Нулевая цена токенов на своём ПК. Электричество и амортизация требуют замера."
    sheet["A18"] = "В строке один измеренный вызов. На маршрутах с проверенными правилами вызовов модели нет."
    sheet["A19"] = "Карточка весов и лицензия https://huggingface.co/Qwen/Qwen3-4B-GGUF"
    book.save(directory / "economy-draft.xlsx")


def browser_check(address, key, directory, report, record):
    candidates = [
        os.getenv("REZON_BROWSER", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    browser = next((candidate for candidate in candidates if candidate and Path(candidate).is_file()), None)
    if not browser:
        raise RuntimeError("Chromium not found. Set REZON_BROWSER to the executable path.")
    env = os.environ.copy()
    env["REZON_BROWSER_EXPERT"] = key
    env["REZON_RECORD_DEMO"] = "1" if record else "0"
    result = subprocess.run(["node", str(ROOT / "browser-check.mjs"), address, str(directory), browser],
                            env=env, capture_output=True, timeout=85)
    (directory / "browser.log").write_bytes(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
    report["screenshots"] = ["browser-rfi.png", "browser-nmc.png"]
    if record:
        video = directory / "demo-draft.mp4"
        check(video.is_file() and video.stat().st_size > 10000, "Continuous browser recording")
        report["demo_recording"] = video.name
        report["checks"].append("Непрерывный черновик записи браузера")
    report["checks"].append("Chromium: форма, экспертный ответ и смена цели")


def prepare_package(directory, report):
    # Собираем исходники по явному списку. Данные стенда и журналы лежат отдельно.
    files = ("README.md", ".gitignore", "automation.py", "browser-check.mjs",
             "corpus.py", "engine.py", "index.html", "rezon.py")
    archive = directory / "rezon-source.zip"
    with ZipFile(archive, "w", ZIP_DEFLATED) as package:
        for file in files:
            package.write(ROOT / file, file)
    with ZipFile(archive) as package:
        check(tuple(package.namelist()) == files and package.testzip() is None, "Source package inventory")
    report["source_package"] = archive.name


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["verify", "serve"])
    parser.add_argument("--runtime", type=Path, default=RUNTIME)
    parser.add_argument("--corpus", type=Path, default=SOURCES)
    parser.add_argument("--model", action="store_true")
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--record", action="store_true", help="Capture the browser scenario in a single take")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    directory = args.runtime / "checks" / run_id
    directory.mkdir(parents=True)
    report = {"status":"started", "checks":[], "answers":[]}
    print(f"Run {directory}", flush=True)
    try:
        with ExitStack() as resources:
            address, mailbox, key, local_model, smtp_port = start(resources, args, directory)
            report["local_model"] = local_model
            if args.action == "verify":
                verify(address, mailbox, key, report, smtp_port)
                if args.browser or args.record:
                    browser_check(address, key, directory, report, args.record)
                save_economy(directory, report, args.corpus)
                prepare_package(directory, report)
                report["status"] = "passed"
                print(f"PASS {len(report['checks'])} checks", flush=True)
            else:
                (directory / "expert-key.txt").write_text(key, encoding="ascii")
                print(f"Stand: {address}\nMailpit: {mailbox}\nExpert key: {directory / 'expert-key.txt'}", flush=True)
                report["status"] = "started"
                while True:
                    time.sleep(1)
    except KeyboardInterrupt:
        report["status"] = "stopped"
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
