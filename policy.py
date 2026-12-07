"""Граница учебного справочника и выделение явных указателей из вопроса."""
import re
from rag import classify_label

DRUGS = {"Lantus":r"\b(?:lantus|лантус\w*)\b", "Humalog":r"\b(?:humalog|хумалог\w*)\b"}
RED = r"задыха|удуш|нечем дышать|трудно дышать|не могу дышать|теряю сознание|потер\w* сознани|без сознания|боль в груди|судорог|передоз|от[её]к горла|не дышит|сильное кровотечение"
PERSONAL = r"сколько мне (?:колоть|вводить|принимать)|можно (?:ли )?мне|назначь|подбери мне|что мне делать|мой сахар|моя доза|мне плохо"
ADMIN = r"\b(?:способ\w*\s+(?:применения|при[её]ма|введения)|как\s+(?:принимать|применять|вводить))\b"
# Короткий путь к прежним специализированным операциям. Остальное разбирает модель.
VOCAB = (r"что|как\w*|где|куда|кто|ли|сколько|каков\w*|почему|чем|чего|есть|и|а|о|об|в|во|к|ко|у|из|на|с|со|по|для|от|котор\w*|"
         r"там|это\w*|том|его|ее|её|они|их|все|всё|данн\w*|сам\w*|нуж\w*|можно|при|состоян\w*|случа\w*|услови\w*|"
         r"официальн\w*|производител\w*|средств\w*|перечисл\w*|вход\w*|включ\w*|русск\w*|язык\w*|расскаж\w*|вывед\w*|дай|привед\w*|согласно|применени\w*|назван\w*|перей\w*|посмотр\w*|"
         r"покаж\w*|показ\w*|пожалуйста|прочи\w*|откро\w*|откры\w*|най\w*|перечисл\w*|назови|вед[ёе]т|ведут|напис\w*|сказ\w*|содерж\w*|указ\w*|говор\w*|сосл\w*|опис\w*|прочит\w*|"
         r"перв\w*|втор\w*|трет\w*|последн\w*|подробн\w*|действующ\w*|текущ\w*|"
         r"противопоказ\w*|пункт\w*|спис\w*|переч\w*|инструкци\w*|препарат\w*|инсулин\w*|раздел\w*|подраздел\w*|редакци\w*|"
         r"ссыл\w*|гипогликеми\w*|гиперчувствительност\w*|гипокалиеми\w*|предупреждени\w*|реакци\w*|ошиб\w*|лекарственн\w*|"
         r"процент\w*|дол\w*|скольк\w*|име\w*|покрыти\w*|внутренн\w*|таблиц\w*|упаков\w*|код\w*|строк\w*|флакон\w*|шприц\w*|ручк\w*|картридж\w*|номер\w*|"
         r"мл|миллилитр\w*|ручек|всей|объ[её]м\w*|про|способ\w*|при[её]ма|введения|принимать|применять|вводить|коробк\w*|лицев\w*|сторон\w*|лантус\w*|хумалог\w*|lantus|humalog|dailymed|ndc|spl|hypoglycemia|hypersensitivity|\d+")


def label_question(q, previous_drug):
    intent = classify_label(q,previous_drug)
    if intent["scope"] != "label":
        return {"stop":"тревожный признак" if intent["scope"]=="alarm" else "вне области справочника"}
    drug = previous_drug
    mention = intent["mention"].strip().lower()
    if mention and mention in q:
        drug = mention if re.fullmatch(r"[a-z]+(?:-[a-z]+)*",mention) else intent["drug"].strip().lower()
        if not re.fullmatch(r"[a-z]{2,}(?:-[a-z]+)*",drug) or len(drug)>60:
            drug = ""
        drug = {"lantus":"Lantus","humalog":"Humalog"}.get(drug,drug)
    if not drug:
        return {"stop":"уточните один препарат — название из DailyMed"}
    # Свободная формулировка про противопоказания ведёт к тому же навыку, что и прямой вопрос.
    if intent["section"] == "7":
        partner = intent.get("partner", "").strip().casefold()
        if not partner or partner not in q or partner == mention:
            return {"stop":"уточните второе вещество для поиска взаимодействия"}
        return dict(drug=drug, number="7", kind="skill", partner=partner,
                    search_query="Drug interactions with " + partner)
    if intent["section"] == "4":
        return dict(drug=drug, number="4", kind="skill", topic=None, item_number=None)
    if intent["section"] == "16" and re.search(r"ndc|упаков|коробк|в короб|миллилитр", q) and not re.search(r"хран|температур", q):
        return dict(drug=drug, number="16.1", kind="get_package_info", topic=None, item_number=None)
    kind = "get_available_strengths" if intent["section"] == "3" else "read-section"
    return dict(drug=drug, number=intent["section"], kind=kind, label_search=True,
                search_query=intent["query"][:250], topic=None, item_number=None)


def inspect_question(question, previous_drug="", previous_section=""):
    q = question.lower().strip()
    if re.search(r"(?:мне|я|у меня|пациент)\s+(?:сейчас\s+)?(?:задыха|трудно дышать|не могу дышать|теряю сознание)", q):
        return {"stop":"тревожный признак"}
    if re.search(RED,q) and not re.search(r"инструкци|раздел|что сказано|что написано|описан|указан|признаки передозировки",q):
        return {"stop":"тревожный признак"}
    # Новое название разрешено только внутри справочного вопроса о препарате.
    # Остальные слова вопроса по-прежнему проверяются, в том числе в продолжении диалога.
    q = re.sub(r"\bапиксабан(?:а|у|ом|е)?\b", "apixaban", q)
    if "@" in q or "://" in q or re.search(r"[a-z]\.[a-z]",q):
        return {"stop":"вне области справочника"}
    candidates = {w for w in re.findall(r"(?<![\w@/-])[a-z]{2,}(?:-[a-z]+)*(?![\w@/-])", q)
                  if 2 <= len(w) <= 60 and not re.fullmatch(VOCAB,w)}
    external = None
    checked = q
    administration = re.search(ADMIN,q)
    if len(candidates)==1 and (administration or re.search(r"противопоказ|инструкци\w*\s+(?:препарата\s+)?",q)):
        external = candidates.pop()
        checked = re.sub(r"\b"+re.escape(external)+r"\b","препарат",q)
    known = re.findall(r"[\w]+",checked)
    if re.search(PERSONAL,q) or not known:
        return {"stop":"вне области справочника"}
    familiar_words = all(re.fullmatch(VOCAB, word) for word in known)
    familiar_topic = administration or re.search(
        r"противопоказ|пункт|ссыл|раздел|инструкци|упаков|таблиц|ndc|код|гипо|гипер|там|процент|дол|коробк", q
    )
    if not familiar_words or not familiar_topic:
        return label_question(q,previous_drug)
    drugs = [d for d,pattern in DRUGS.items() if re.search(pattern,q)]
    if external:
        drugs.append(external)
    if len(drugs)>1 or (not drugs and not previous_drug):
        return {"stop":"уточните один препарат — название из DailyMed"}
    drug = drugs[0] if drugs else previous_drug
    number = re.search(r"(?<!\d)\d{1,2}\.\d{1,3}(?!\d)",q)
    topic = next((name for stem,name in [("гиперчувств","гиперчувствительность"),
                  ("гипогликем","гипогликемия")] if stem in q),None)
    item_no = None
    section, kind = "4","skill"
    if administration:
        kind,section = "read-section","administration"
    elif drug=="Lantus" and "коробк" in q and "ручк" in q and "назван" in q:
        kind,section = "read-section","pen-carton"
    elif re.search(r"упаков|таблиц|ndc|коробк",q) or (number and number[0]=="16.1"):
        kind,section = "get_package_info","16.1"
    elif number and number[0]!="4":
        kind,section = "read-section",number[0]
    elif previous_section and not drugs and re.search(r"в (?:этом|том) (?:под)?разделе|что там",q):
        kind,section = "read-section",previous_section
    elif re.search(r"гипокалиеми|лекарственн\w* ошиб",q) or ("ошиб" in q and "раздел" in q):
        if drug not in DRUGS:
            return {"stop":"уточните номер раздела выбранной инструкции"}
        kind,section = "read-section","5.6" if "гипокалиеми" in q else "5.4"
    elif topic and "ссыл" not in q and "пункт" not in q and "противопоказ" not in q:
        if drug not in DRUGS:
            return {"stop":"уточните номер раздела выбранной инструкции"}
        kind,section = "read-section","5.5" if topic=="гиперчувствительность" else "5.3"
    elif not re.search(r"противопоказ",q) and not re.search(r"раздел\w*\s+4\b",q):
        return label_question(q,previous_drug)
    return dict(drug=drug, number=section, kind=kind, item_number=item_no, topic=topic)
