"""Один оборот цикла — один вызов. До исполнения проверяем схему и права."""
import asyncio
import json
import re
import runpy
from uuid import uuid4

import jsonschema

import rag
import dailymed
from corpus import LABELS, ROOT, fetch_section, source
from external_text import after_external_read, ExternalTextError
from mcp_client import call_tool, read_interactions
from policy import DRUGS, inspect_question
from run_skill import SCRIPTS

LIMIT = 20
DONE = "ответ подтверждён"
SKILL = {"enum": list(SCRIPTS)}
ID = {"type":"string","pattern":rf"^(lantus|humalog|dm-{dailymed.NAME_RE}-{dailymed.UUID_RE})-v[0-9]+-(contraindications|section-(?:[0-9.]+|pen-carton|administration|label-[0-9]+-[0-9]+))$"}
DRUG = {"type":"string","maxLength":60,"pattern":"^"+dailymed.NAME_RE+"$"}
SECTION = {"type":"string","pattern":r"^(4|7|label|administration|pen-carton|[0-9]{1,2}\.[0-9]{1,3})$"}


def schema(**fields):
    return {"type":"object","properties":fields,"required":list(fields),"additionalProperties":False}


REGISTRY = {
    "guard":schema(), "search":schema(), "scan":schema(), "catalog":schema(), "choose":schema(),
    "fetch_dailymed":schema(drug={"enum":["Humalog","Lantus"]},section=SECTION),
    "lookup_dailymed":schema(drug=DRUG),
    "read_dailymed":schema(drug=DRUG,section=SECTION,set_id={"type":"string","pattern":"^"+dailymed.UUID_RE+"$"}),
    "read_skill":schema(skill=SKILL), "run_script":schema(skill=SKILL),
    "read_interactions":schema(fragment_id=ID),
    "get_available_strengths":schema(fragment_id=ID, form={"enum":["all","tablet","suspension","injection"]}),
    "get_package_info":schema(fragment_id=ID, package={"enum":["all","pen","vial","cartridge"]}),
    "compose":schema(), "check_citations":schema(), "export_history":schema()
}
for tool_name in ("get_available_strengths", "get_package_info"):
    REGISTRY[tool_name]["required"] = ["fragment_id"]


def start(question, drug="", section="", threshold=0.36, k=6):
    return dict(turn=uuid4().hex,q=question,prior_drug=drug,prior_section=section,
                threshold=threshold,k=k,queue=[("guard",{})],step=0,stop="",pending=None,
                rounds=[],hits=[],fetched=False,trace=[],answer=None,next_section="",loaded=None)


def continue_dialogue(question, history, selected, threshold, k):
    last = history[-1] if history else {}
    prior = next((s for s in reversed(history) if s.get("drug")), {})
    drug = selected or prior.get("drug","")
    section = prior.get("next_section","") if prior.get("drug")==drug else ""
    effective = question
    if last.get("stop","").startswith("уточните один препарат"):
        single = question.strip().lower()
        if re.fullmatch(dailymed.NAME_RE,single) and len(single)<=60:
            effective = last["q"]+" "+single
        for label, pattern in DRUGS.items():
            if re.fullmatch(pattern,question.strip(),re.I):
                drug, effective = label, last["q"]
                for other, alias in DRUGS.items():
                    if other != label:
                        effective = re.sub(alias, "", effective, flags=re.I)
                break
    if last.get("stop")=="уточните второе вещество для поиска взаимодействия":
        effective = last["q"] + " Второе вещество: " + question.strip()
    if last.get("stop")=="уточните международное название второго вещества латиницей" and last.get("drug"):
        if re.fullmatch(r"[a-z]+(?:[ -][a-z]+)*", question.strip(), re.I):
            effective = f"Что в инструкции {last['drug']} сказано о взаимодействии с {question.strip()}?"
    state = start(effective,drug,section,threshold,k)
    if prior.get("answer") and prior.get("drug")==drug:
        cited = next((r for r in prior["hits"] if r["id"]==prior["citation"]),None)
        if cited and cited["id"].startswith("dm-"):
            state["prior_set_id"] = cited["set_id"]
    state["prior_package"] = prior.get("package")
    state["display_question"] = question
    return state


def enqueue(s,name,**args):
    s["queue"].append((name,args))


def miss(s):
    if s["fetched"]:
        s["stop"] = rag.NO
    elif s["drug"] in DRUGS:
        enqueue(s,"fetch_dailymed",drug=s["drug"],section="label" if s.get("label_search") else s["number"])
    else:
        enqueue(s,"lookup_dailymed",drug=s["drug"])


def select_label(s,set_id):
    if s["stop"] != "выберите инструкцию DailyMed":
        raise ValueError("Выбор инструкции не ожидается.")
    if set_id is None:
        s["stop"] = ""
        enqueue(s,"select_label",set_id="")
    elif set_id in {r["set_id"] for r in s["options"]}:
        s["stop"] = ""
        enqueue(s,"select_label",set_id=set_id)
    else:
        raise ValueError("Инструкция отсутствует в выдаче.")


REGISTRY["select_label"] = schema(set_id={"type":"string","pattern":"^(|"+dailymed.UUID_RE+")$"})


def skill_file(name, filename):
    # Имя скрипта приходит из локального реестра, а не из ответа модели.
    base = (ROOT/"skills"/name).resolve()
    if name not in SCRIPTS or base.name != name or base.parent != (ROOT/"skills").resolve():
        raise ValueError("Недопустимый навык.")
    path = (base/filename).resolve()
    expected = base if filename == "SKILL.md" else base/"scripts"
    if path.parent != expected:
        raise ValueError("Файл вне каталога навыка.")
    return path


def matches_section(s,row):
    number = s["number"]
    if number == "7" and s["kind"] == "skill":
        return bool(row.get("blocks")) and row["number"] == "7"
    if number == "4" and row.get("for_contraindications"):
        return True
    if s.get("label_search"):
        return number=="label" or row["number"]==number or row["number"].startswith(number+".")
    return row["number"]==number


def select_passages(s,rows):
    if not s.get("label_search") or not rows:
        return rows
    pool = [r for r in rows if matches_section(s,r)] or rows
    titles = sorted({r["section"] for r in pool})
    if len(titles)>1:
        schema = {"type":"object","properties":{"title":{"enum":[None,*titles]}},"required":["title"],"additionalProperties":False}
        selected = rag.structured("select_section",schema,
            "Выбери фактический заголовок инструкции, наиболее подходящий вопросу. Если подходящего нет, верни null.",
            {"question":s["q"],"query":s["search_query"],"titles":titles})["title"]
        pool = [r for r in pool if r["section"]==selected]
    if pool:
        s["number"] = pool[0]["number"]
    return pool


def search_local(state):
    """Сохраняем полную выдачу для экрана и отбираем фрагменты для ответа."""
    rag.build_index()
    question = state.get("search_query") or state["q"]
    rows = rag.search(question, state["drug"], state["threshold"], state["k"], state["number"],
                      set_id=state.get("set_id"), generic=state.get("label_search", False))
    for r in rows:
        if r["id"].startswith("dm-") and not dailymed.imported(r["id"]):
            r["current"] = False
    # На экране видна вся выдача. В ответ допускаются только актуальные фрагменты выше порога.
    state["rounds"].append(rows)
    state["hits"] = [r for r in rows if r["close"] and r["current"] and matches_section(state,r)
                 and (not state.get("set_id") or r["set_id"]==state["set_id"])]
    # Явный номер редакции ограничивает ответ. В панели по-прежнему видна вся выдача.
    version = state.get("requested_version")
    if version is not None:
        state["hits"] = [r for r in state["hits"] if r["version"] == version]
        editions = {v: current for drug,v,_,_,current in LABELS if drug == state["drug"]}
        if editions.get(version) is False:
            current = next(v for v, active in editions.items() if active)
            state["stop"] = (f"Редакция {version} архивная. Ответы по {state['drug']} в этом корпусе "
                             f"доступны по действующей редакции {current}.")
        elif not state["hits"] and ((editions and version not in editions) or state["fetched"]):
            state["stop"] = f"Нет в базе подходящего фрагмента редакции {version}."
        if state["stop"]:
            state["hits"] = []
            return {"найдены":[r["id"] for r in rows], "запрошена редакция":version, "допущены":[]}
    options = {r["set_id"]:{"set_id":r["set_id"], "version":r["version"],"title":r.get("label_title",r["drug"])}
               for r in state["hits"]}
    if len(options)>1:
        state.update(options=list(options.values()),cached_options=True,stop="выберите инструкцию DailyMed")
        return {"найдены":[r["id"] for r in rows],"инструкций":len(options)}
    if state["hits"]:
        enqueue(state,"scan")
    else:
        miss(state)
    return {"найдены":[r["id"] for r in rows],"допущены":[r["id"] for r in state["hits"]]}


def read_from_mcp(state, name, args):
    """Запрашиваем точные значения у сервера и готовим короткую запись для трассы."""
    result = asyncio.run(call_tool(name,args))
    status = result["status"]
    if status != "ok":
        state["stop"] = rag.NO
        return {"status": status}
    state["result"] = result
    enqueue(state,"check_citations")
    summary = {"fragment_id":result["fragment_id"], "status":status}
    if "packages" in result:
        summary["packages"] = result["packages"]
    if "strengths" in result:
        summary["strengths"] = [{k: entry[k] for k in ("form","value","unit")} for entry in result["strengths"]]
    return summary


def execute(s,name,args):
    """Выполняем один шаг. Следующий инструмент добавляется в очередь через enqueue."""
    if name == "guard":
        revision = r"(?i)(?:\b(?:редакци|верси)(?:я|и|ю|ей)\s*№?\s*|\bv\s*)(\d+)\b(?!\.\d)"
        versions = set(re.findall(revision,s["q"]))
        question = re.sub(revision,"редакции",s["q"])
        plan = inspect_question(question,s["prior_drug"],s["prior_section"])
        s.update(plan)
        if not s["stop"] and versions:
            if len(versions) == 1:
                s["requested_version"] = int(versions.pop())
            else:
                s["stop"] = "Уточните одну редакцию инструкции."
        if not s["stop"]:
            if s.get("prior_set_id") and s["drug"]==s["prior_drug"]:
                s["set_id"] = s["prior_set_id"]
            enqueue(s,"search")
        return {"область":s.get("kind"),"препарат":s.get("drug")}
    if name == "search":
        return search_local(s)
    if name == "fetch_dailymed":
        s["fetched"] = True
        rows = select_passages(s,fetch_section(args["drug"],args["section"]))
        if rows:
            rag.store(rows)
            enqueue(s,"search")
        else:
            s["stop"] = rag.NO
        return {"индексированы":[r["id"] for r in rows]}
    if name=="lookup_dailymed":
        s["options"] = dailymed.lookup(args["drug"])
        if s.get("requested_version") is not None:
            s["options"] = [r for r in s["options"] if r["version"] == s["requested_version"]]
        if s.get("set_id"):
            s["options"] = [r for r in s["options"] if r["set_id"]==s["set_id"]]
        s["cached_options"] = False
        s["stop"] = "выберите инструкцию DailyMed" if s["options"] else rag.NO
        return {"инструкций":len(s["options"])}
    if name=="select_label":
        if not args["set_id"]:
            s["stop"] = "доступ отклонён"
        else:
            s["set_id"] = args["set_id"]
            if s["cached_options"]:
                enqueue(s,"search")
            else:
                enqueue(s,"read_dailymed",drug=s["drug"],section="label" if s.get("label_search") else s["number"],set_id=s["set_id"])
        return args
    if name=="read_dailymed":
        record = next(r for r in s["options"] if r["set_id"]==args["set_id"])
        rows = select_passages(s,dailymed.download(args["drug"],args["section"],record))
        s["fetched"] = True
        if rows:
            for row in rows:
                dailymed.remember(row)
            rag.store(rows)
            enqueue(s,"search")
        elif args["section"] == "4":
            s["stop"] = "нет в базе: в выбранной инструкции не найден раздел противопоказаний или предупреждений."
        else:
            s["stop"] = rag.NO
        return {"индексированы":[r["id"] for r in rows]}
    if name == "scan":
        manifests = (ROOT/"skills").glob("*/SKILL.md")
        s["available"] = sorted(p.parent.name for p in manifests if p.parent.name in SCRIPTS
                                and skill_file(p.parent.name,"SKILL.md").is_file())
        enqueue(s,"catalog")
        return {"навыки":s["available"]}
    if name == "catalog":
        catalog = {}
        for n in s["available"]:
            head = skill_file(n,"SKILL.md").read_text(encoding="utf-8").split("---",2)[1]
            meta = dict(line.split(": ",1) for line in head.strip().splitlines())
            if meta["name"] != n:
                raise ValueError("Имя навыка не совпадает с каталогом.")
            catalog[n] = meta["description"]
        s["catalog"] = catalog
        enqueue(s,"choose")
        return catalog
    if name == "choose":
        if s["kind"] in ("get_available_strengths", "get_package_info"):
            # RAG уже проверил препарат, актуальность и раздел. Точные значения теперь читает MCP.
            action, cid = s["kind"], s["hits"][0]["id"]
        elif s.get("label_search"):
            action, cid = "read-section", rag.find_evidence(s["q"],s["search_query"],s["hits"])
        else:
            chosen = rag.choose(s["q"],s["hits"],s["catalog"],s["kind"])
            action, cid = chosen["action"], chosen["id"]
        if cid is None:
            miss(s)
            return {"есть основание":False}
        if not rag.check_citations([cid],s["hits"]):
            s["stop"] = "ссылка модели не прошла проверку"
            return {"проверена":False}
        expected = "find-drug-interactions" if s["number"] == "7" else "find-contraindications"
        allowed = [expected] if s["kind"]=="skill" else [s["kind"]]
        if action not in allowed:
            s["stop"] = "действие модели не соответствует вопросу"
            return {"проверена":False}
        s.update(action=action,citation=cid)
        if action in SCRIPTS:
            enqueue(s,"read_skill",skill=action)
        elif action == "get_available_strengths":
            form = "all"
            if re.search(r"обычн\w* таблет|таблет\w* в оболочке", s["q"], re.I):
                form = "tablet"
            elif "суспензи" in s["q"].lower():
                form = "suspension"
            elif "инъекц" in s["q"].lower():
                form = "injection"
            enqueue(s,action,fragment_id=cid,form=form)
        elif action == "get_package_info":
            package = next((value for word,value in [("руч","pen"),("флакон","vial"),("картридж","cartridge")]
                            if word in s["q"].lower()), "all")
            if package=="all" and s.get("prior_package") and s["drug"]==s["prior_drug"] and "коробк" in s["q"].lower():
                package=s["prior_package"]
            s["package"]=package
            enqueue(s,action,fragment_id=cid,package=package)
        else:
            row = next(r for r in s["hits"] if r["id"]==cid)
            s["result"] = {**source(row), "text":row["text"], "status":"ok"}
            if row.get("otc_warning"):
                s["result"]["otc_warning"] = True
            enqueue(s,"check_citations" if s["number"]=="administration" else "compose")
        return {"выбран":action,"id":cid}
    if name == "read_skill":
        n = args["skill"]
        s["instructions"] = skill_file(n,"SKILL.md").read_text(encoding="utf-8").split("---",2)[2].strip()
        # Уровень 2: модель получает правила именно открытого навыка.
        # Имя исполняемого файла при любом ответе остаётся под контролем хоста.
        decision = rag.structured("apply_skill", schema(apply={"type":"boolean"}),
            "Прочитай правила навыка. Можно ли применить его скрипт к этому справочному запросу? "
            "Наличие вещества или конкретного ответа проверит скрипт. Не отвечай на медицинский вопрос.",
            {"question":s["q"],"skill":n,"instructions":s["instructions"],"section":s["number"]})
        if not decision["apply"]:
            s["stop"] = "запрос вне правил выбранного навыка"
            return {"открыт":n,"уровень":2,"применён":False}
        s["loaded"] = n
        if n == "find-drug-interactions":
            enqueue(s,"read_interactions",fragment_id=s["citation"])
        else:
            enqueue(s,"run_script",skill=n)
        return {"открыт":n,"уровень":2}
    if name == "read_interactions":
        # MCP читает оригинальные абзацы и строки таблицы по выбранному ID.
        resource = asyncio.run(read_interactions(args["fragment_id"]))
        if resource.get("fragment_id") != s["citation"] or not resource.get("blocks"):
            s["stop"] = "раздел взаимодействий не подтверждён сервером MCP"
            return {"прочитан":False}
        s["interaction_source"] = resource
        enqueue(s,"run_script",skill="find-drug-interactions")
        return {"прочитан":True,"fragment_id":resource["fragment_id"]}
    if name == "run_script":
        n = args["skill"]
        if n != s["loaded"]:
            raise ValueError("Навык ещё не открыт.")
        row = next(r for r in s["hits"] if r["id"]==s["citation"])
        options = {"partner":s["partner"]} if n=="find-drug-interactions" else {}
        material = s["interaction_source"] if n=="find-drug-interactions" else row
        prepared = runpy.run_path(str(skill_file(n,"scripts/"+SCRIPTS[n])))["run"](material,**options)
        if prepared["status"]=="ok":
            s["result"] = {**source(row), **prepared}
            enqueue(s,"compose" if "quotes" in prepared else "check_citations")
        elif prepared["status"]=="unknown_name":
            s["stop"] = "уточните международное название второго вещества латиницей"
        elif n=="find-drug-interactions":
            s["stop"] = "нет в базе: в разделе взаимодействий выбранной редакции подтверждение не найдено"
        else:
            s["stop"] = rag.NO
        return {"скрипт":SCRIPTS[n],"статус":prepared.get("status","готово")}
    if name in ("get_available_strengths","get_package_info"):
        return read_from_mcp(s, name, args)
    if name == "compose":
        cid, text = rag.compose(s["q"],s["result"])
        if cid is None:
            miss(s)
        else:
            s["composed_id"] = cid
            s["result"]["text"] = text
            enqueue(s,"check_citations")
        return {"есть цитата":cid is not None}
    if name == "check_citations":
        result = s["result"]
        ids = [s["citation"],result["fragment_id"],s.get("composed_id",s["citation"])]
        if len(set(ids))!=1 or not rag.check_citations(ids,s["hits"]):
            s["stop"] = "ссылка результата не прошла проверку"
        else:
            row = next(r for r in s["hits"] if r["id"]==s["citation"])
            if not grounded(result,row):
                s["stop"] = "данные MCP расходятся с найденным фрагментом"
                return {"принято":False}
            s["answer"] = result
            s["stop"] = DONE
            refs = result.get("references",[])
            if len(refs)==1:
                s["next_section"] = refs[0]["section"].split()[0]
        return {"принято":s["stop"]==DONE,"id":ids[0]}
    raise ValueError("Нет обработчика.")


def grounded(result,row):
    """Сверяем поля ответа с индексом; формулу и числовой результат предоставляет сервер."""
    if "interaction_quotes" in result:
        return bool(result["interaction_quotes"]) and all(q in row.get("blocks", []) for q in result["interaction_quotes"])
    if "strengths" in result:
        return result["text"]==row["text"] and all(e["source_line"] in row["text"] for e in result["strengths"])
    if "text" in result:
        return all(p in row["text"] for p in result["text"].split("\n\n"))
    if "table" in result:
        return all(entry in row.get("table",[]) for entry in result["table"])
    if "references" in result:
        return any(i["text"]==result["item"] and i["see_also"]==result["references"] for i in row["items"])
    return result.get("items")==[i["text"] for i in row.get("items",[])] and result.get("spl_code")==row["code"]


def record_step(state, name, args, result):
    """Экран и файл JSONL получают одну и ту же запись о завершённом шаге."""
    if name in ("guard", "search", "choose", "compose"):
        args["question"] = "[скрыто]"
    if name == "search":
        args.update(threshold=state["threshold"], k=state["k"], drug=state.get("drug"))
    log = dict(step=state["step"], tool=name if name in REGISTRY else "unknown",
               args=args, result=result, stop=state["stop"])
    try:
        after_external_read(log)
    except ExternalTextError:
        # При отказе сохраняем только место остановки и причину.
        state.update(stop="запись не прошла проверку перед сохранением", answer=None, pending=None)
        log.update(args={}, result={}, stop=state["stop"])
    state["trace"].append(log)
    directory = rag.DATA / "traces"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / (state["turn"] + ".jsonl")).open("a", encoding="utf-8") as file:
        file.write(json.dumps(log, ensure_ascii=False) + "\n")


def run(s, decision=None, on_search=None, limit=LIMIT, on_step=None):
    permissions = json.loads((ROOT/"permissions.json").read_text(encoding="utf-8"))
    grant = None
    if s["pending"] and isinstance(decision,bool):
        grant = s["pending"]
        s.update(pending=None,stop="")
    elif s["stop"]:
        return s
    while s["queue"] and not s["stop"]:
        name,args = s["queue"][0]
        s["step"] += 1
        if on_step:
            on_step(s["step"],name)
        result, safe_args = {}, {}
        try:
            if name not in REGISTRY:
                s["stop"] = "неизвестный инструмент"
            elif s["step"]>=limit:
                s["stop"] = "лимит шагов"
            else:
                jsonschema.validate(args,REGISTRY[name])
                safe_args = args.copy()
                policy = permissions.get(name,"deny")
                if policy not in ("allow","ask") or (grant==(name,args) and decision is False):
                    s["stop"] = "доступ отклонён"
                elif policy=="ask" and grant!=(name,args):
                    s.update(pending=(name,args.copy()),stop="ожидание разрешения")
                else:
                    s["queue"].pop(0)
                    result = execute(s,name,args)
                    grant = None
                    if name=="search" and on_search:
                        on_search(s)
        except jsonschema.ValidationError:
            s["stop"] = "неверные аргументы"
        except ExternalTextError as exc:
            s["stop"] = str(exc)
        except Exception as exc:
            s["stop"] = f"ошибка на шаге {name} ({type(exc).__name__})"
        record_step(s, name, safe_args, result)
    return s
