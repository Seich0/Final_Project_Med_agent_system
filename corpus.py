"""Одна редакция SPL = один документ. Раздел, список или таблица образуют фрагмент."""
import io
import re
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import requests
from external_text import after_external_read

ROOT = Path(__file__).resolve().parent
NS = {"s": "urn:hl7-org:v3"}
LABELS = [
    ("Lantus", 36, "d5e07a0c-7e14-4756-9152-9fea485d654a", 998664, True),
    ("Lantus", 35, "d5e07a0c-7e14-4756-9152-9fea485d654a", 898130, False),
    ("Humalog", 87, "c8ecbd7a-0e22-4fc7-a503-faa58c1b6f3f", 977307, True),
]
SEED = {"7", "4", "5.3", "5.5", "16.1", "pen-carton"}
ARCHIVE = "https://dailymed.nlm.nih.gov/dailymed/getArchivalFile.cfm?archive_id="


def words(node):
    return " ".join("".join(node.itertext()).split())


def source(row):
    return {"fragment_id": row["id"], "drug": row["drug"], "version": row["version"],
            "section": row["section"], "source_url": row["source_url"]}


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
    return extract_xml(doc, drug, version, set_id, current, ARCHIVE+str(archive_id))


def label_passages(sections,drug,version,set_id,current,url,external,skip=()):
    """Читаем оглавление самой инструкции. Делим длинные разделы по блокам SPL."""
    prefix = f"dm-{drug}-{set_id}" if external else drug.lower()
    rows = []
    for pos,section in enumerate(sections):
        if section in skip:
            continue
        body = section.find("s:text",NS)
        code = section.find("s:code",NS)
        if body is None or code is None:
            continue
        title = section.find("s:title",NS)
        title = words(title) if title is not None else code.get("displayName","")
        if not title:
            continue
        number = re.match(r"^(\d{1,2}(?:\.\d+)?)\b",title)
        number = number[1] if number else "label"
        blocks = []
        for node in list(body) or [body]:
            if node.tag.endswith("}list"):
                blocks.extend(words(item) for item in node if words(item))
            elif node.tag.endswith("}table"):
                lines = [" | ".join(words(cell) for cell in tr) for tr in node.findall(".//s:tr",NS)]
                blocks.append("\n".join(lines))
            else:
                blocks.append(words(node))
        chunks = []
        for block in filter(None,blocks):
            if chunks and len(chunks[-1])+len(block)<3500:
                chunks[-1]+="\n"+block
            else:
                chunks.append(block)
        for i,text in enumerate(chunks):
            rows.append(dict(id=f"{prefix}-v{version}-section-label-{pos}-{i}", drug=drug,version=version,
                current=current,section=title,number=number,set_id=set_id,source="DailyMed",source_url=url,
                code=code.get("code"),text=text))
    return rows


def read_contraindications(row, body, titles, external):
    """В перечне сохраняем каждый пункт и ссылки из него на другие разделы."""
    first = body.find("s:paragraph", NS)
    intro = first if len(body) and body[0] is first and body.find("s:list",NS) is not None else None
    row["intro"] = words(intro) if intro is not None else ""
    row["items"] = []
    blocks = []
    for block in body:
        if block is intro:
            continue
        if block.tag.endswith("}list"):
            blocks.extend(block.findall("s:item",NS))
        else:
            blocks.append(block)
    for item in blocks:
        if not words(item):
            continue
        refs = []
        for link in item.findall(".//s:linkHtml", NS):
            anchor = link.get("href", "").removeprefix("#")
            if anchor in titles:
                refs.append({"anchor":anchor, "section":titles[anchor]})
        row["items"].append({"text":words(item), "see_also":refs})
    row["text"] = (row["intro"]+"\n"+"\n".join(i["text"] for i in row["items"])).strip()
    if external and not all(block is intro or block.tag.endswith("}list") for block in body):
        # В прозе один абзац может описывать несколько условий. Не считаем его одним противопоказанием.
        row["layout"] = "prose"
        row["items"] = []
        row["text"] = "\n".join(words(block) for block in body if words(block))


def warning_text(section):
    """Сохраняем порядок XML, отделяя заголовки от предыдущего списка."""
    def render(node):
        tag = node.tag.split("}")[-1]
        chunks = [node.text or ""]
        for child in node:
            chunks.extend((render(child), child.tail or ""))
        text = "".join(chunks)
        if tag == "paragraph":
            heading = len(node) and "bold" in node[0].get("styleCode", "").lower() and not (node.text or "").strip()
            return ("\x1e" if heading else "\n") + text + "\n"
        return "\n"+text+"\n" if tag in ("item", "br", "tr") else text

    parts = []
    for sub in section.iter(f"{{{NS['s']}}}section"):
        title, body = sub.find("s:title", NS), sub.find("s:text", NS)
        if sub is not section:
            code = sub.find("s:code", NS)
            heading = words(title) if title is not None else (code.get("displayName","") if code is not None else "")
            parts.append("\x1e"+heading+"\n")
        if body is not None:
            # Отступы самого XML не задают границы абзацев.
            for node in body.iter():
                if node.text and not node.text.strip():
                    node.text = " "
                if node.tail and not node.tail.strip():
                    node.tail = " "
            parts.append(render(body))
    blocks = []
    for block in "".join(parts).split("\x1e"):
        lines = [" ".join(line.split()) for line in block.splitlines() if line.strip()]
        if lines:
            blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def interaction_passage(sections):
    """Сохраняем подразделы и контекст таблиц даже у родителя без собственного текста."""
    blocks = []
    for part in sections:
        if part.find("s:code[@code='34073-7']", NS) is None:
            continue
        for sec in part.iter(f"{{{NS['s']}}}section"):
            title = sec.find("s:title", NS)
            heading = words(title) if title is not None else "Drug interactions"
            body = sec.find("s:text", NS)
            if body is None:
                continue
            for node in body:
                if node.tag.endswith("}table"):
                    context = heading
                    for tr in node.findall(".//s:tr", NS):
                        cells = [words(c) for c in tr if words(c)]
                        if len(cells) == 1:
                            context = cells[0]
                        elif cells:
                            blocks.append(context + "\n" + " | ".join(cells))
                else:
                    value = words(node)
                    if value:
                        blocks.append(heading + "\n" + value)
    return list(dict.fromkeys(blocks))


def extract_xml(doc, drug, version, set_id, current, url, requested=None):
    if (doc.find("s:setId", NS).get("root") != set_id or
            int(doc.find("s:versionNumber", NS).get("value")) != version):
        raise ValueError("Редакция или Set ID не совпадает с паспортом документа.")
    sections = doc.findall(".//s:section", NS)
    label_type = doc.find("s:code", NS)
    warnings = []
    if requested in ("4", "label") and label_type is not None and label_type.get("code") == "34390-5":
        sections_in_warnings = set()
        has_formal = any(s.find("s:code[@code='34070-3']", NS) is not None for s in sections)
        for section in sections:
            code = section.find("s:code", NS)
            if code is None or section in sections_in_warnings:
                continue
            standalone = code.get("displayName", "").upper() == "OTC - DO NOT USE SECTION"
            if code.get("code") != "34071-1" and not standalone:
                continue
            text = warning_text(section)
            if text:
                key = "do-not-use-section" if standalone else "warnings"
                warnings.append(dict(id=f"dm-{drug}-{set_id}-v{version}-otc-{key}", drug=drug,
                    version=version, current=current, set_id=set_id, source="DailyMed", source_url=url,
                    section="Do not use" if standalone else "Warnings", code=code.get("code"),
                    number="5", otc_warning=True, for_contraindications=not has_formal, text=text))
                sections_in_warnings.update(section.iter(f"{{{NS['s']}}}section"))
        if requested == "label":
            # Сохраняем позиции прочих разделов в их прежних идентификаторах.
            return warnings + label_passages(sections,drug,version,set_id,current,url,True,sections_in_warnings)
    if requested == "label":
        return label_passages(sections,drug,version,set_id,current,url,True)
    titles = {s.get("ID"): words(s.find("s:title", NS)) for s in sections if s.find("s:title", NS) is not None}
    output = []
    if requested in (None, "7"):
        blocks = interaction_passage(sections)
        if blocks:
            prefix = drug.lower() if requested is None else f"dm-{drug}-{set_id}"
            output.append(dict(id=f"{prefix}-v{version}-section-7", drug=drug, version=version,
                               current=current, section="Drug interactions", number="7", set_id=set_id,
                               source="DailyMed", source_url=url, code="34073-7",
                               blocks=blocks, text="\n\n".join(blocks)))
        if requested == "7":
            return output
    for section in sections:
        title_node, body = section.find("s:title", NS), section.find("s:text", NS)
        if body is None:
            continue
        code = section.find("s:code", NS)
        if code is None:
            continue
        title = words(title_node) if title_node is not None else code.get("displayName", "")
        number = title.split()[0].rstrip(".") if title else ""
        if code.get("code") == "34070-3":
            number = "4"  # Код SPL обозначает противопоказания даже в заголовке без номера.
        elif drug == "Lantus" and title == "PRINCIPAL DISPLAY PANEL - 3 mL Pen Carton":
            number = "pen-carton"
        elif requested == "16.1" and "how supplied" in title.lower() and packaging(section)[0]:
            # У части инструкций заголовок таблицы упаковок идёт без номера.
            number = "16.1"
        if number == "7":  # Уже прочитан целиком вместе с подразделами.
            continue
        if requested is not None and number != requested:
            continue
        if requested is None and number not in SEED and not re.fullmatch(r"5\.\d+", number):
            continue
        key = "contraindications" if number == "4" else "section-" + number
        row = dict(id=f"{drug.lower()}-v{version}-{key}", drug=drug, version=version,
                   current=current, section=title, number=number, set_id=set_id, source="DailyMed",
                   source_url=url, code=code.get("code"))
        if requested is not None:
            row["id"] = f"dm-{drug}-{set_id}-v{version}-{key}"
        if number == "4":
            read_contraindications(row, body, titles, external=requested is not None)
        elif number == "16.1":
            row["table"], row["notes"] = packaging(section)
            row["text"] = "\n".join(" · ".join(f"{k}: {v}" for k,v in r.items()) for r in row["table"])
            row["text"] += "\n"+"\n".join(row["notes"])
        else:
            row["text"] = "\n".join(words(p) for p in body if words(p))
        if row["text"].strip():
            output.append(row)
    if requested == "4" and not output:
        return warnings
    if requested in (None, "administration"):
        # Номер подраздела различается у разных препаратов и редакций.
        for parent in sections:
            code = parent.find("s:code", NS)
            if code is None or code.get("code") != "34068-7":
                continue
            blocks, headings = [], []
            routes = {r.get("displayName") for r in doc.findall(".//s:routeCode", NS) if r.get("displayName")}
            if len(routes) == 1:
                blocks.append("Route of administration: " + next(iter(routes)))
            for sub in parent.findall(".//s:section", NS):
                title, body = sub.find("s:title", NS), sub.find("s:text", NS)
                if title is None or body is None or not words(body):
                    continue
                heading = words(title)
                if re.search(r"\badministration\b", heading, re.I):
                    headings.append(heading)
                    blocks.append(heading + "\n" + "\n".join(words(p) for p in body if words(p)))
            if blocks:
                prefix = drug.lower() if requested is None else f"dm-{drug}-{set_id}"
                output.append(dict(id=f"{prefix}-v{version}-section-administration", drug=drug,
                    version=version, current=current, section=" / ".join(headings) or "Route of administration",
                    number="administration", set_id=set_id, source="DailyMed", source_url=url,
                    code=code.get("code"), text="\n\n".join(blocks)))
            break
    if requested is None:
        output.extend(label_passages(sections,drug,version,set_id,current,url,False))
    return output


@lru_cache(maxsize=1)
def documents():
    rows = []
    for label in LABELS:
        path = ROOT/"sources"/f"{label[0].lower()}-v{label[1]}.zip"
        rows.extend(extract(label, path))
    return after_external_read(rows)


def fetch_section(drug, number):
    label = next(entry for entry in LABELS if entry[0] == drug and entry[-1])
    response = requests.get(ARCHIVE+str(label[3]), timeout=(4, 10))
    response.raise_for_status()
    rows = extract(label, io.BytesIO(response.content))
    if number=="label":
        selected = [r for r in rows if "-section-label-" in r["id"]]
    else:
        selected = [r for r in rows if r["number"] == number and "-section-label-" not in r["id"]]
    return after_external_read(selected)
