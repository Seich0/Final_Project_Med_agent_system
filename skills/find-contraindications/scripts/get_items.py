"""Читаем пункты из найденного фрагмента в порядке оригинала."""
import re


def run(fragment):
    if fragment.get("otc_warning"):
        # Модель видит все предупреждения. Для ответа допускаем целые блоки с прямыми запретами.
        text = fragment["text"]
        quotes = [block for block in text.split("\n\n") if fragment["section"] == "Do not use"
                  or re.search(r"\b(?:do not|should not|must not|not to) (?:use|take)|\bcontraindicated\b", block, re.I)]
        if not quotes:
            return {"status":"not_found"}
        return {"status":"ok", "text":text, "otc_warning":True, "quotes":quotes}
    if fragment.get("layout") == "prose":
        return {"status": "ok", "text": fragment["text"]}
    items = [item["text"] for item in fragment["items"]]
    return {"status": "ok", "intro": fragment["intro"], "items": items, "count": len(items),
            "spl_code": fragment["code"]}
