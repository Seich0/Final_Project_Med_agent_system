"""Ищем целое название в разделе взаимодействий. Цитируем вместе с контекстом."""
import re

# Это варианты написания международных названий, а не база взаимодействий.
ALIASES = {
    "fluoxetine": r"флуоксетин(?:а|ом|у|е)?",
    "ibuprofen": r"ибупрофен(?:а|ом|у|е)?",
    "clonidine": r"клонидин(?:а|ом|у|е)?",
    "aspirin": r"аспирин(?:а|ом|у|е)?",
    "apixaban": r"апиксабан(?:а|ом|у|е)?",
}
# Для группового вывода обязательно отдельное основание. Справочник можно дополнять.
CLASSES = {
    "ibuprofen": ("NSAID", r"\b(?:NSAIDs?|non[ -]?steroidal anti[ -]?inflammatory (?:drugs?|agents?))\b",
                  "https://www.nhs.uk/medicines/ibuprofen-for-adults/"),
}


def run(fragment, partner):
    name = partner.strip().casefold()
    name = next((en for en, ru in ALIASES.items() if re.fullmatch(ru, name)), name)
    if not re.fullmatch(r"[a-z]+(?:[ -][a-z]+)*", name):
        return {"status": "unknown_name"}
    blocks = fragment.get("blocks", [])
    direct = [block for block in blocks if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", block, re.I)]
    if direct:
        return {"status": "ok", "match": "direct", "substance": name, "interaction_quotes": direct}
    if name in CLASSES:
        group, pattern, url = CLASSES[name]
        grouped = [block for block in blocks if re.search(pattern, block, re.I)]
        if grouped:
            return {"status": "ok", "match": "class", "substance": name, "class_name": group,
                    "class_source": url, "interaction_quotes": grouped}
    return {"status": "not_found"}
