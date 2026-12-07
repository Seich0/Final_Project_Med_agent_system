"""Проверка работающего сервера через MCP, включая отказ для архивного фрагмента."""
import asyncio

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mcp_client import URL


async def check():
    async with asyncio.timeout(15):
        async with streamable_http_client(URL) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                catalog = await client.list_tools()
                assert {t.name for t in catalog.tools} == {"get_available_strengths","get_package_info"}
                assert all(t.input_schema["additionalProperties"] is False for t in catalog.tools)
                print("tools/list:", ", ".join(t.name for t in catalog.tools))
                from corpus import documents
                fragment = next(r for r in documents() if r["drug"]=="Humalog" and r["number"]=="3" and r["current"])
                strengths = (await client.call_tool("get_available_strengths", {"fragment_id":fragment["id"]})).structured_content
                assert [(r["value"],r["unit"]) for r in strengths["strengths"]] == [("100","units/mL"),("200","units/mL")]
                package = (await client.call_tool("get_package_info", {"fragment_id":"lantus-v36-section-16.1","package":"pen"})).structured_content
                assert package["packages"] == [{"ndc":"0088-2219-05","count":5,"unit_ml":3,"total_ml":15}]
                print("Humalog: две концентрации. Lantus: 5 × 3 мл = 15 мл.")
                for tool in catalog.tools:
                    for fid in ("missing","lantus-v35-section-16.1","humalog-v87-contraindications"):
                        reply = await client.call_tool(tool.name, {"fragment_id":fid})
                        assert reply.structured_content["status"]=="not_found"
                    reply = await client.call_tool(tool.name, {"fragment_id":fragment["id"],"extra":True})
                    assert reply.is_error
                reply = await client.call_tool("get_package_info", {"fragment_id":"lantus-v36-section-16.1","package":"cartridge"})
                assert reply.structured_content["status"]=="not_found"
                unknown = await client.call_tool("unknown_tool", {})
                assert unknown.is_error
                print("Проверки архивной версии, неизвестных ID, пунктов, инструментов и неверных аргументов прошли.")


if __name__ == "__main__":
    asyncio.run(check())
