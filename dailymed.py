"""Поиск SPL по названию и общий для приложения и MCP кэш выбранных редакций."""
import json
import re
import sqlite3
from contextlib import closing
from uuid import UUID
from xml.etree import ElementTree as ET

import requests

from corpus import ROOT, extract_xml
from external_text import after_external_read

API = "https://dailymed.nlm.nih.gov/dailymed/services/v2/spls"
UUID_RE = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
NAME_RE = r"[a-z]{2,}(?:-[a-z]+)*"
DB = ROOT/"data"/"dailymed.sqlite"


def lookup(drug):
    if not re.fullmatch(NAME_RE, drug) or len(drug)>60:
        raise ValueError("Недопустимое название.")
    response = requests.get(API+".json",params={"drug_name":drug,"pagesize":20},timeout=(4,10))
    if response.status_code==404:
        return []
    response.raise_for_status()
    options = []
    for item in after_external_read(response.json()["data"]):
        title = item["title"]
        if re.search(r"(?<![\w-])"+re.escape(drug)+r"(?![\w-])",title,re.I):
            options.append(dict(set_id=str(UUID(item["setid"])),version=int(item["spl_version"]),
                                title=title,date=item["published_date"]))
    return options


def download(drug,number,record):
    set_id = str(UUID(record["set_id"]))
    response = requests.get(f"{API}/{set_id}.xml",timeout=(4,10))
    response.raise_for_status()
    if len(response.content)>8_000_000:
        raise ValueError("Слишком большой XML.")
    url = "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid="+set_id
    rows = extract_xml(ET.fromstring(response.content),drug,record["version"],set_id,True,url,number)
    if number!="label" and len(rows)>1 and not (
        all(row.get("otc_warning") for row in rows) and len({row["id"] for row in rows})==len(rows)
    ):
        raise ValueError("В выбранной инструкции неоднозначный раздел.")
    for row in rows:
        row["label_title"] = record["title"]
    # Даже для полного оглавления проверка должна пройти до выбора заголовка моделью.
    return after_external_read(rows)


def remember(row):
    # MCP — отдельный процесс. Оба процесса читают один подтверждённый снимок.
    DB.parent.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS imported
            (id TEXT PRIMARY KEY,drug TEXT,set_id TEXT,version INTEGER,content TEXT)""")
        db.execute("BEGIN IMMEDIATE")
        newest = db.execute("SELECT MAX(version) FROM imported WHERE set_id=?", (row["set_id"],)).fetchone()[0]
        if newest is not None and newest>row["version"]:
            raise ValueError("Уже загружена более новая редакция.")
        db.execute("DELETE FROM imported WHERE set_id=? AND version<?",(row["set_id"],row["version"]))
        db.execute("INSERT OR REPLACE INTO imported VALUES(?,?,?,?,?)",
                   (row["id"],row["drug"],row["set_id"],row["version"],json.dumps(row,ensure_ascii=False)))


def imported(fragment_id):
    if not DB.exists() or not fragment_id.startswith("dm-"):
        return None
    with closing(sqlite3.connect(DB)) as db:
        found = db.execute("SELECT content FROM imported WHERE id=?", (fragment_id,)).fetchone()
    # На диске могут оставаться записи, сохранённые старой версией приложения.
    return after_external_read(json.loads(found[0])) if found else None


def imported_for(drug):
    if not DB.exists():
        return []
    with closing(sqlite3.connect(DB)) as db:
        rows = db.execute("SELECT content FROM imported WHERE drug=?",(drug.strip().lower(),))
        return after_external_read([json.loads(row[0]) for row in rows])
