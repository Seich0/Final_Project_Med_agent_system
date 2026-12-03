"""Одна редакция SPL = один документ. Раздел, список или таблица образуют фрагмент."""
import io
import re
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import requests

ROOT = Path(__file__).resolve().parent
NS = {"s": "urn:hl7-org:v3"}
LABELS = [
    ("Lantus", 36, "d5e07a0c-7e14-4756-9152-9fea485d654a", 998664, True),
    ("Lantus", 35, "d5e07a0c-7e14-4756-9152-9fea485d654a", 898130, False),
    ("Humalog", 87, "c8ecbd7a-0e22-4fc7-a503-faa58c1b6f3f", 977307, True),
]
SEED = {"4", "5.3", "5.5", "16.1"}
ARCHIVE = "https://dailymed.nlm.nih.gov/dailymed/getArchivalFile.cfm?archive_id="


def words(node):
    return " ".join("".join(node.itertext()).split())


def packaging(section):
    table = section.find("s:text/s:table", NS)
    if table is None:
        return [], []
    headers, rows = [], []
    for tr in table.findall(".//s:tr", NS):
        cells = [words(cell) for cell in tr]
        if any(c.lower().startswith("ndc") for c in cells):
            headers = cells
        elif headers and len(headers) == len(cells):
            rows.append(dict(zip(headers, cells)))
    notes = [words(tr) for tr in table.findall("s:tfoot/s:tr", NS)]
    return rows, notes


def extract(label, archive):
    drug, version, set_id, archive_id, current = label
    with ZipFile(archive) as zip_file:
        member, = [f for f in zip_file.infolist() if f.filename.lower().endswith(".xml")]
        if member.file_size > 8_000_000:
            raise ValueError("Слишком большой XML.")
        doc = ET.fromstring(zip_file.read(member))
    if (doc.find("s:setId", NS).get("root") != set_id or
            int(doc.find("s:versionNumber", NS).get("value")) != version):
        raise ValueError("Редакция или Set ID не совпадает с паспортом документа.")
    sections = doc.findall(".//s:section", NS)
    titles = {s.get("ID"): words(s.find("s:title", NS)) for s in sections if s.find("s:title", NS) is not None}
    output = []
    for section in sections:
        title_node, body = section.find("s:title", NS), section.find("s:text", NS)
        if title_node is None or body is None:
            continue
        title = words(title_node)
        number = title.split()[0] if title else ""
        if number not in SEED and not re.fullmatch(r"5\.\d+", number):
            continue
        key = "contraindications" if number == "4" else "section-" + number
        row = dict(id=f"{drug.lower()}-v{version}-{key}", drug=drug, version=version,
                   current=current, section=title, number=number, set_id=set_id, source="DailyMed",
                   source_url=ARCHIVE+str(archive_id), code=section.find("s:code", NS).get("code"))
        if number == "4":
            row["intro"] = words(body.find("s:paragraph", NS))
            row["items"] = []
            for item in body.findall("s:list/s:item", NS):
                refs = []
                for link in item.findall(".//s:linkHtml", NS):
                    anchor = link.get("href", "").removeprefix("#")
                    if anchor in titles:
                        refs.append({"anchor":anchor, "section":titles[anchor]})
                row["items"].append({"text":words(item), "see_also":refs})
            row["text"] = row["intro"]+"\n"+"\n".join(i["text"] for i in row["items"])
        elif number == "16.1":
            row["table"], row["notes"] = packaging(section)
            row["text"] = "\n".join(" · ".join(f"{k}: {v}" for k,v in r.items()) for r in row["table"])
            row["text"] += "\n"+"\n".join(row["notes"])
        else:
            row["text"] = "\n".join(words(p) for p in body if words(p))
        if row["text"].strip():
            output.append(row)
    return output


@lru_cache(maxsize=1)
def documents():
    rows = []
    for label in LABELS:
        path = ROOT/"sources"/f"{label[0].lower()}-v{label[1]}.zip"
        rows.extend(extract(label, path))
    return rows


def after_external_read(rows):
    # Принимаем только отобранные поля SPL. Свободный текст источника в журнал не передаётся.
    for row in rows:
        if len(row["text"]) > 30000 or re.search(r"[\w.+-]+@[\w.-]+\.\w+", row["text"]):
            raise ValueError("Внешний фрагмент не прошёл проверку.")
    return rows


def fetch_section(drug, number):
    label = next(entry for entry in LABELS if entry[0] == drug and entry[-1])
    response = requests.get(ARCHIVE+str(label[3]), timeout=(4, 10))
    response.raise_for_status()
    rows = extract(label, io.BytesIO(response.content))
    return after_external_read([r for r in rows if r["number"] == number])
