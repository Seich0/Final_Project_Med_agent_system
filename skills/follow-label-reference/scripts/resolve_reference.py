"""Русские названия тем сопоставляем с формулировками из английского корпуса."""
TERMS = {
    "гипогликемия": "hypoglyc", "гипогликемии": "hypoglyc",
    "гиперчувствительность": "hypersensitiv", "гиперчувствительности": "hypersensitiv",
    "hypersensitivity": "hypersensitiv",
}


def run(fragment, topic=None, item_number=None):
    if item_number is None:
        query = (topic or "").strip().casefold()
        term = TERMS.get(query, query)
        matches = [(n, item["text"]) for n, item in enumerate(fragment["items"], start=1)
                   if term in item["text"].casefold()]
        if not matches:
            return {"status": "not_found", "message": "Пункт не найден."}
        if len(matches) > 1:
            return {"status": "clarify", "choices": [text for _, text in matches]}
        item_number = matches[0][0]
    return {"tool": "resolve_label_reference",
            "arguments": {"fragment_id": fragment["id"], "item_number": item_number}}
