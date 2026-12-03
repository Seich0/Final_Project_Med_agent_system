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
                assert {t.name for t in catalog.tools} == {"get_contraindications", "resolve_label_reference"}
                assert all(t.input_schema["additionalProperties"] is False for t in catalog.tools)
                print("tools/list:", ", ".join(t.name for t in catalog.tools))

                for drug, version, anchor in [("humalog", 87, "s21"), ("lantus", 36, "S5.5")]:
                    fragment = {"fragment_id": f"{drug}-v{version}-contraindications"}
                    listed = (await client.call_tool("get_contraindications", fragment)).structured_content
                    linked = (await client.call_tool("resolve_label_reference",
                              {**fragment, "item_number": 2})).structured_content
                    assert listed["count"] == len(listed["items"]) == 2
                    assert linked["item"] == listed["items"][1]
                    assert linked["references"] == [{"anchor": anchor, "section": "5.5 Hypersensitivity Reactions"}]
                    assert linked["fragment_id"] == listed["fragment_id"] == fragment["fragment_id"]
                    print(f"{drug} v{version}: {listed['count']} пункта, ссылка из второго — {anchor}")

                for id_ in ["lantus-v35-contraindications", "missing"]:
                    for tool in catalog.tools:
                        args = {"fragment_id": id_}
                        if tool.name == "resolve_label_reference":
                            args["item_number"] = 1
                        reply = await client.call_tool(tool.name, args)
                        assert reply.structured_content["status"] == "not_found"
                for invalid in [{"item_number": 0}, {"item_number": 2, "extra": True}]:
                    reply = await client.call_tool("resolve_label_reference", {**fragment, **invalid})
                    assert reply.is_error
                missing = await client.call_tool("resolve_label_reference", {**fragment, "item_number": 3})
                assert missing.structured_content["status"] == "not_found"
                unknown = await client.call_tool("unknown_tool", {})
                assert unknown.is_error
                print("Проверки архивной версии, неизвестных ID, пунктов, инструментов и неверных аргументов прошли.")


if __name__ == "__main__":
    asyncio.run(check())
