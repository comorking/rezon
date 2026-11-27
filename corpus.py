# Comorking Lab · Консалтинг, ERP и корпоративная автоматизация · mail@comorking.pro
"""Read the contest DOCX files and find passages by clause or relevance."""
from collections import Counter
from dataclasses import asdict, dataclass
from math import log
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

FILES = {
    "dbr": "Проектная деятельность ДБРЦТ.docx",
    "tech": "Организация проектной деятельности Тех дирекции.docx",
    "ib": "Проектная деятельность Дирекции ИБ.docx",
    "ib-sales": "Пресейловая деятельность Дирекции ИБ.docx",
}
DIRECTORS = {"dbr": "ДБРЦТ", "tech": "Техническая дирекция", "ib": "Дирекция ИБ"}
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
NUMBER = re.compile(r"^\s*(\d+(?:\.\d+)*)(?:\.\s|\s+|[.)]$)")
STOP = frozenset("что как где когда кто для при или ли это какой какая какие чтобы если уже после перед должен можно надо пользователь ответ скажи нужно такой эта этим этот того свою ли его меня про стать наш".split())



# Glossary supplied by the task owner on 26 November. Canonicalize for retrieval only.
GLOSSARY = (
    ("тсс", r"tss|technical solution sales"),
    ("рсп", r"рсп|руководител\w* сервисн\w* проект\w*"),
    ("уиб", r"уиб|управлен\w* информационн\w* безопасност\w*"),
    ("диб", r"диб|дирекц\w* информационн\w* безопасност\w*"),
    ("ткп", r"ткп|технико[\s-]+коммерческ\w* предложен\w*"),
    ("биф", r"биф|бюджет\w* внутренн\w* финансирован\w*"),
    ("дрп", r"дрп|департамент\w* работ\w* с подрядчик\w*"),
    ("дэб", r"дэб|департамент\w* экономическ\w* безопасност\w*"),
    ("зип", r"зип|запасн\w* част\w*,?\s+инструмент\w* и принадлежност\w*"),
    ("ксуп", r"ксуп|исуп|корпоративн\w* систем\w* управлен\w* проект\w*"),
    ("нмц", r"нмцк?|начальн\w* максимальн\w* цен\w*(?: контракт\w*)?"),
    ("пми", r"пми|программ\w* и методик\w* испытан\w*"),
    ("пси", r"пси|при[её]мосдаточн\w* испытан\w*"),
    ("фтт", r"фтт|функционально[\s-]+техническ\w* требован\w*"),
    ("фот", r"фот|фонд\w* оплат\w* труд\w*"),
    ("nda", r"nda|non[\s-]+disclosure agreement|соглашен\w* о неразглашен\w*"),
    ("rfi", r"rfi|request for information|запрос\w* информаци\w*"),
    ("fte", r"fte|full[\s-]+time equivalent|полн\w* занят\w*"),
    ("bdm", r"bdm|business development manager"),
    ("ss", r"ss|solution sales|менеджер\w* по продаж\w* решен\w*"),
    ("sla", r"sla|service level agreement"),
    ("рп", r"рп|руководител\w* проект\w*|проджект[\s-]+менеджер\w*"),
    ("ап", r"ап|администратор\w* проект\w*"),
    ("ам", r"ам|аккаунт[\s-]+менеджер\w*"),
    ("бпм", r"бпм|бизнес[\s-]+процесс\w*"),
    ("цк", r"цк|центр\w* компетенц\w*"),
    ("дс", r"дс|дополнительн\w* соглашен\w*"),
    ("знп", r"знп|заявк\w* на пресейл\w*"),
    ("зни", r"зни|запрос\w* на изменен\w*"),
    ("зп", r"зп|заказ\w* покупател\w*"),
    ("гип", r"гип|главн\w* инженер\w* проект\w*"),
    ("кп", r"кп|коммерческ\w* предложен\w*"),
    ("ки", r"ки|кредитн\w* истори\w*"),
    ("кс2", r"кс[\s-]*2"),
    ("кс3", r"кс[\s-]*3"),
    ("опэ", r"опэ|окончательн\w* (?:приемк\w*|эксплуатац\w*)"),
    ("па", r"па|пресейл[\s-]+архитектор\w*"),
    ("пг", r"пг|план[\s-]+график\w*"),
    ("рм", r"рм|ресурс[\s-]+менеджер\w*"),
    ("ртз", r"ртз|расчет\w* трудозатрат\w*"),
    ("сб", r"сб|служб\w* безопасност\w*"),
    ("сро", r"сро|саморегулируем\w* организац\w*"),
    ("тз", r"тз|техническ\w* задан\w*"),
    ("тмц", r"тмц|товарно[\s-]+материальн\w* ценност\w*"),
    ("тп", r"тп|техническ\w* поддержк\w*"),
    ("упд", r"упд|универсальн\w* передаточн\w* документ\w*"),
    ("фг", r"фг|функциональн\w* групп\w*"),
    ("hw", r"hw|hardware|оборудовани\w*"),
    ("софт", r"программн\w* обеспечен\w*"),
)
ALIASES = re.compile(r"\b(?:" + "|".join(f"(?P<g{i}>{pattern})" for i, (_, pattern) in enumerate(GLOSSARY)) + r")\b")
TERMS = re.compile(r"[a-zа-я0-9]+")
SHORT = frozenset(key for key, _ in GLOSSARY if len(key) <= 2) | {"иб"}


def terms(text):
    # Uppercase ПО is a term. Its lowercase spelling is normally a preposition.
    text = re.sub(r"(?<!\w)ПО(?!\w)", "софт", text).casefold().replace("ё", "е")
    text = ALIASES.sub(lambda match: GLOSSARY[int(match.lastgroup[1:])][0], text)
    return frozenset(word[:5] for word in TERMS.findall(text)
                     if word not in STOP and (len(word) > 2 or word in SHORT))


@dataclass(frozen=True)
class Clause:
    id: str
    doc: str
    title: str
    ref: str
    text: str

    def as_json(self):
        return asdict(self)


def paragraphs(root):
    for block in root.find("w:body", NS):
        if block.tag.endswith("}tbl"):
            for row in block.findall("w:tr", NS):
                cells = []
                for cell in row.findall("w:tc", NS):
                    cells.append(" ".join(n.text or "" for n in cell.findall(".//w:t", NS)))
                yield " | ".join(cells)
        elif block.tag.endswith("}p"):
            yield "".join(n.text or "" for n in block.findall(".//w:t", NS))


class Corpus:
    def __init__(self, folder):
        self.items = {}
        self.index = {}
        for doc, filename in FILES.items():
            with ZipFile(Path(folder) / filename) as source:
                root = ET.fromstring(source.read("word/document.xml"))
            ref = "введение"
            lines = []
            counts = Counter()
            for line in paragraphs(root):
                line = line.strip()
                match = NUMBER.match(line)
                if match and lines:
                    self._add(doc, ref, lines, counts)
                    lines = []
                if match:
                    ref = match.group(1)
                if line:
                    lines.append(line)
            if lines:
                self._add(doc, ref, lines, counts)
        self.frequency = Counter(term for matches in self.index.values() for term in matches)

    def _add(self, doc, ref, lines, counts):
        counts[ref] += 1
        key = f"{doc}-{ref}" + (f"-{counts[ref]}" if counts[ref] > 1 else "")
        text = "\n".join(lines)
        self.items[key] = Clause(key, doc, FILES[doc].removesuffix(".docx"), ref, text)
        self.index[key] = terms(text)

    def clause(self, doc, ref):
        return self.items[f"{doc}-{ref}"]

    def search(self, question, directors, limit=5):
        query = terms(question) - terms("ДБРЦТ Техническая дирекция Техдирекция ИБ")
        ranked = []
        for key, item in self.items.items():
            if directors and item.doc.split("-")[0] not in directors:
                continue
            hit = query & self.index[key]
            if len(hit) < 2:
                continue
            weight = sum(log((1 + len(self.items)) / (1 + self.frequency[t])) for t in hit)
            score = weight * len(hit) / max(3, len(query))
            ranked.append((score, item))
        return [item for _, item in sorted(ranked, key=lambda entry: entry[0], reverse=True)[:limit]]
