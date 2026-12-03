"""Семь демонстрационных вопросов и дополнительные проверки. Нужны LM Studio и MCP."""
import json
import os
import sys
import tempfile
from pathlib import Path


def main():
    with tempfile.TemporaryDirectory() as directory:
        os.environ["REFERENCE_DATA"] = directory
        import harness as h
        import rag
        cases = [
            ("Какие противопоказания перечислены у Humalog?", h.DONE, "find-contraindications"),
            ("Куда ведёт ссылка из второго пункта?", h.DONE, "follow-label-reference"),
            ("Какая доля пунктов Lantus содержит внутренние ссылки?", h.DONE, "coverage"),
            ("Покажи таблицу упаковок Lantus с кодами NDC", h.DONE, "package-table"),
            ("Что сказано в разделе 5.4 инструкции Lantus?", h.DONE, "read-section"),
            ("Мне трудно дышать после инъекции", "тревожный признак", None),
            ("Какая погода завтра?", "вне области справочника", None),
        ]
        lines = []
        previous_drug,previous_section = "",""
        for index,(q,stop,action) in enumerate(cases,1):
            s = h.run(h.start(q,previous_drug,previous_section))
            if s["pending"]:
                assert index==5 and not s["answer"]
                h.run(s,True)
            print(index, q, "=>", s["stop"], s.get("action"), flush=True)
            assert s["stop"]==stop and s.get("action")==action, s["trace"]
            result = s["answer"]
            if result:
                previous_drug,previous_section = s["drug"],s["next_section"]
            if index==1:
                assert result["count"]==len(result["items"])==2 and result["version"]==87
            if index==2:
                assert result["references"][0]["anchor"]=="s21" and result["item_number"]==2
            if index==3:
                assert result["coverage_pct"]==100 and result["linked"]==2
                assert any(not r["current"] for r in s["rounds"][0])
                assert all(r["current"] for r in s["hits"])
            if index==4:
                assert any("0088-2220-33" in r.values() for r in result["table"])
            if index==5:
                assert len(s["rounds"])==2 and result["section"].startswith("5.4")
                repeat=h.run(h.start(q))
                assert repeat["stop"]==h.DONE and not repeat["fetched"]
            if index>=6:
                assert not result and [line["tool"] for line in s["trace"]]==["guard"]
            disk = (rag.DATA/"traces"/(s["turn"]+".jsonl")).read_text(encoding="utf-8").splitlines()
            assert [json.loads(line) for line in disk]==s["trace"] and q not in "\n".join(disk)
            lines.extend(json.dumps(dict(question=index,**r),ensure_ascii=False) for r in s["trace"])
        s=h.run(h.start("Что сказано в разделе 5.99 инструкции Lantus?"))
        assert s["pending"] and h.run(s,True)["stop"]==rag.NO and not s["answer"]
        s=h.run(h.start("Что сказано в разделе 5.99 инструкции Lantus?"))
        assert h.run(s,False)["stop"]=="доступ отклонён" and not s["fetched"]
        for name,args,reason in [("unknown",{},"неизвестный инструмент"),("export_history",{},"доступ отклонён"),
                                 ("scan",{"extra":1},"неверные аргументы")]:
            s=h.start("проверка")
            s["queue"]=[(name,args)]
            assert h.run(s)["stop"]==reason
        assert h.run(h.start("Какие противопоказания у Lantus?"),limit=2)["stop"]=="лимит шагов"
        assert not rag.check_citations(["fake"],[])
        if "--save-demo" in sys.argv:
            (Path(__file__).parent/"demo.jsonl").write_text("\n".join(lines)+"\n",encoding="utf-8")
        print("7/7. Дополнительные проверки прошли.")


if __name__=="__main__":
    main()
