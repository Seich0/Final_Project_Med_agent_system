"""Один оборот цикла — один вызов. До исполнения проверяем схему и права."""
import asyncio
import json
import re
import runpy
from uuid import uuid4

import jsonschema

import rag
from corpus import ROOT, fetch_section
from mcp_client import call_tool
from policy import DRUGS, inspect_question
from run_skill import SCRIPTS

LIMIT = 20
DONE = "ответ подтверждён"
SKILL = {"enum": list(SCRIPTS)}
ID = {"type":"string","pattern":"^(lantus|humalog)-v[0-9]+-(contraindications|section-[0-9.]+)$"}


def schema(**fields):
    return {"type":"object","properties":fields,"required":list(fields),"additionalProperties":False}


REGISTRY = {
    "guard":schema(), "search":schema(), "scan":schema(), "catalog":schema(), "choose":schema(),
    "fetch_dailymed":schema(drug={"enum":["Humalog","Lantus"]},section={"type":"string","pattern":r"^(4|16\.1|[0-9]{1,2}\.[0-9]{1,3})$"}),
    "read_skill":schema(skill=SKILL), "run_script":schema(skill=SKILL),
    "get_contraindications":schema(fragment_id=ID),
    "resolve_label_reference":schema(fragment_id=ID,item_number={"type":"integer","minimum":1}),
    "compose":schema(), "check_citations":schema(), "export_history":schema()
}
REGISTRY["resolve_label_reference"]["required"] = ["fragment_id"]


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
        for label, pattern in DRUGS.items():
            if re.fullmatch(pattern,question.strip(),re.I):
                drug, effective = label, last["q"]
                for other, alias in DRUGS.items():
                    if other != label:
                        effective = re.sub(alias, "", effective, flags=re.I)
                break
    if last.get("stop")=="уточните номер или тему пункта":
        if re.fullmatch(r"\d{1,2}",question.strip()):
            effective = "Куда ведёт ссылка из пункта "+question.strip()+"?"
        elif re.fullmatch(r"гипогликемия|гиперчувствительность",question.strip(),re.I):
            effective = "Куда ведёт ссылка из пункта "+question.strip()+"?"
    state = start(effective,drug,section,threshold,k)
    state["display_question"] = question
    return state


def enqueue(s,name,**args):
    s["queue"].append((name,args))


def miss(s):
    if s["fetched"]:
        s["stop"] = rag.NO
    else:
        enqueue(s,"fetch_dailymed",drug=s["drug"],section=s["number"])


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


def execute(s,name,args):
    if name == "guard":
        plan = inspect_question(s["q"],s["prior_drug"],s["prior_section"])
        s.update(plan)
        if not s["stop"]:
            enqueue(s,"search")
        return {"область":s.get("kind"),"препарат":s.get("drug")}
    if name == "search":
        rag.build_index()
        rows = rag.search(s["q"],s["drug"],s["threshold"],s["k"],s["number"])
        s["rounds"].append(rows)
        s["hits"] = [r for r in rows if r["close"] and r["current"] and r["number"]==s["number"]]
        if s["hits"]:
            enqueue(s,"scan")
        else:
            miss(s)
        return {"найдены":[r["id"] for r in rows],"допущены":[r["id"] for r in s["hits"]]}
    if name == "fetch_dailymed":
        s["fetched"] = True
        rows = fetch_section(args["drug"],args["section"])
        if rows:
            rag.store(rows)
            enqueue(s,"search")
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
        chosen = rag.choose(s["q"],s["hits"],s["catalog"],s["kind"])
        action, cid = chosen["action"], chosen["id"]
        if cid is None:
            miss(s)
            return {"есть основание":False}
        if not rag.check_citations([cid],s["hits"]):
            s["stop"] = "ссылка модели не прошла проверку"
            return {"проверена":False}
        allowed = list(s["catalog"]) if s["kind"]=="skill" else [s["kind"]]
        if action not in allowed:
            s["stop"] = "действие модели не соответствует вопросу"
            return {"проверена":False}
        s.update(action=action,citation=cid)
        if action in SCRIPTS:
            enqueue(s,"read_skill",skill=action)
        elif action in ("coverage","spl-code"):
            enqueue(s,"get_contraindications",fragment_id=cid)
        else:
            enqueue(s,"resolve_label_reference",fragment_id=cid)
        return {"выбран":action,"id":cid}
    if name == "read_skill":
        n = args["skill"]
        s["instructions"] = skill_file(n,"SKILL.md").read_text(encoding="utf-8").split("---",2)[2].strip()
        s["loaded"] = n
        enqueue(s,"run_script",skill=n)
        return {"открыт":n,"уровень":2}
    if name == "run_script":
        n = args["skill"]
        if n != s["loaded"]:
            raise ValueError("Навык ещё не открыт.")
        row = next(r for r in s["hits"] if r["id"]==s["citation"])
        options = {"topic":s["topic"],"item_number":s["item_number"]} if n=="follow-label-reference" else {}
        prepared = runpy.run_path(str(skill_file(n,"scripts/"+SCRIPTS[n])))["run"](row,**options)
        if "tool" in prepared:
            enqueue(s,prepared["tool"],**prepared["arguments"])
        elif prepared["status"]=="clarify":
            s["stop"] = "уточните номер или тему пункта"
        else:
            s["stop"] = rag.NO
        return {"скрипт":SCRIPTS[n],"статус":prepared.get("status","готово")}
    if name in ("get_contraindications","resolve_label_reference"):
        result = asyncio.run(call_tool(name,args))
        status = result["status"]
        if status=="ok" and "table" in result:
            for stem, english in [("флакон","vial"),("ручк","pen"),("картридж","cartridge")]:
                if stem in s["q"].lower():
                    result["table"] = [row for row in result["table"]
                                       if english in next(iter(row.values())).lower()]
                    break
            if not result["table"]:
                status = "not_found"
        if status=="ok":
            s["result"] = result
            enqueue(s,"compose" if s["action"]=="read-section" else "check_citations")
        else:
            s["stop"] = {"not_found":rag.NO,"no_reference":"в пункте нет ссылки"}.get(status,"ошибка MCP")
        # Достаточно публичных идентификаторов и результата расчёта для воспроизведения.
        summary = {key:result[key] for key in ("fragment_id","count","linked","coverage_pct","references","item_number","spl_code") if key in result}
        if "table" in result:
            summary["NDC"] = [v for row in result["table"] for k,v in row.items() if k.lower().startswith("ndc")]
        return dict(summary,status=status)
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
    if "text" in result:
        return all(p in row["text"] for p in result["text"].split("\n\n"))
    if "table" in result:
        return all(entry in row.get("table",[]) for entry in result["table"])
    if "references" in result:
        return any(i["text"]==result["item"] and i["see_also"]==result["references"] for i in row["items"])
    return result.get("items")==[i["text"] for i in row.get("items",[])] and result.get("spl_code")==row["code"]


def run(s, decision=None, on_search=None, limit=LIMIT):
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
        except Exception as exc:
            s["stop"] = f"ошибка на шаге {name} ({type(exc).__name__})"
        if name in ("guard","search","choose","compose"):
            safe_args["question"] = "[скрыто]"
        if name=="search":
            safe_args.update(threshold=s["threshold"],k=s["k"],drug=s.get("drug"))
        log = dict(step=s["step"],tool=name if name in REGISTRY else "unknown",args=safe_args,
                   result=result,stop=s["stop"])
        s["trace"].append(log)
        directory = rag.DATA/"traces"
        directory.mkdir(parents=True,exist_ok=True)
        with (directory/(s["turn"]+".jsonl")).open("a",encoding="utf-8") as file:
            file.write(json.dumps(log,ensure_ascii=False)+"\n")
    return s
