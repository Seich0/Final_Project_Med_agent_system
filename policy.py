"""Граница учебного справочника и выделение явных указателей из вопроса."""
import re

DRUGS = {"Lantus":r"\b(?:lantus|лантус\w*)\b", "Humalog":r"\b(?:humalog|хумалог\w*)\b"}
RED = r"задыха|удуш|нечем дышать|трудно дышать|не могу дышать|теряю сознание|потер\w* сознани|без сознания|боль в груди|судорог|передоз|от[её]к горла|не дышит|сильное кровотечение"
PERSONAL = r"какую дозу|сколько (?:мне )?(?:колоть|вводить)|можно (?:ли )?(?:мне|реб[её]нку)|у меня|у пациента|назнач|чем лечить|что мне делать|как лечить|мой сахар|моя доза|мне плохо"
# Явная предметная граница. Личные данные и произвольные инструкции не передаём модели.
VOCAB = (r"что|как\w*|где|куда|кто|ли|сколько|каков\w*|почему|чем|чего|есть|и|а|о|об|в|во|к|ко|у|из|на|с|со|по|для|от|котор\w*|"
         r"там|это\w*|том|его|ее|её|они|их|все|всё|данн\w*|сам\w*|нуж\w*|можно|при|состоян\w*|случа\w*|услови\w*|"
         r"официальн\w*|производител\w*|средств\w*|перечисл\w*|вход\w*|включ\w*|русск\w*|язык\w*|расскаж\w*|вывед\w*|дай|привед\w*|согласно|применени\w*|назван\w*|перей\w*|посмотр\w*|"
         r"покаж\w*|показ\w*|пожалуйста|прочи\w*|откро\w*|откры\w*|най\w*|перечисл\w*|назови|вед[ёе]т|ведут|напис\w*|сказ\w*|содерж\w*|указ\w*|говор\w*|сосл\w*|опис\w*|прочит\w*|"
         r"перв\w*|втор\w*|трет\w*|последн\w*|подробн\w*|действующ\w*|текущ\w*|"
         r"противопоказ\w*|пункт\w*|спис\w*|переч\w*|инструкци\w*|препарат\w*|инсулин\w*|раздел\w*|подраздел\w*|редакци\w*|"
         r"ссыл\w*|гипогликеми\w*|гиперчувствительност\w*|гипокалиеми\w*|предупреждени\w*|реакци\w*|ошиб\w*|лекарственн\w*|"
         r"процент\w*|дол\w*|скольк\w*|име\w*|покрыти\w*|внутренн\w*|таблиц\w*|упаков\w*|код\w*|строк\w*|флакон\w*|шприц\w*|ручк\w*|картридж\w*|номер\w*|"
         r"лантус\w*|хумалог\w*|lantus|humalog|dailymed|ndc|spl|hypoglycemia|hypersensitivity|\d+")


def inspect_question(question, previous_drug="", previous_section=""):
    q = question.lower().strip()
    if re.search(RED,q):
        return {"stop":"тревожный признак"}
    known = re.findall(r"[\w]+",q)
    if (re.search(PERSONAL,q) or not known or not all(re.fullmatch(VOCAB,w) for w in known)
            or not re.search(r"противопоказ|пункт|ссыл|раздел|инструкци|упаков|таблиц|ndc|код|гипо|гипер|там|процент|дол",q)):
        return {"stop":"вне области справочника"}
    drugs = [d for d,pattern in DRUGS.items() if re.search(pattern,q)]
    if len(drugs)>1 or (not drugs and not previous_drug):
        return {"stop":"уточните один препарат: Lantus или Humalog"}
    drug = drugs[0] if drugs else previous_drug
    number = re.search(r"(?<!\d)\d{1,2}\.\d{1,3}(?!\d)",q)
    topic = next((name for stem,name in [("гиперчувств","гиперчувствительность"),
                  ("гипогликем","гипогликемия")] if stem in q),None)
    item = re.search(r"(?:пункт\w*\s*№?\s*(\d+)|(\d+)\s*[-–]?\s*(?:го\s+)?пункт)",q)
    ordinal = next((n for stem,n in [("перв",1),("втор",2),("трет",3)] if stem in q),None)
    item_no = int(item[1] or item[2]) if item else ordinal
    section, kind = "4","skill"
    if re.search(r"дол|покрыти|процент",q):
        kind = "coverage"
    elif "spl" in q and "код" in q:
        kind = "spl-code"
    elif re.search(r"упаков|таблиц|ndc",q) or (number and number[0]=="16.1"):
        kind,section = "package-table","16.1"
    elif number and number[0]!="4":
        kind,section = "read-section",number[0]
    elif previous_section and not drugs and re.search(r"в (?:этом|том) (?:под)?разделе|что там",q):
        kind,section = "read-section",previous_section
    elif re.search(r"гипокалиеми|лекарственн\w* ошиб",q) or ("ошиб" in q and "раздел" in q):
        kind,section = "read-section","5.6" if "гипокалиеми" in q else "5.4"
    elif topic and "ссыл" not in q and "пункт" not in q and "противопоказ" not in q:
        kind,section = "read-section","5.5" if topic=="гиперчувствительность" else "5.3"
    return dict(drug=drug, number=section, kind=kind, item_number=item_no, topic=topic)
