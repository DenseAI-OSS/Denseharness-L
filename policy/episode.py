"""Single-session JSON lines bridge for the trusted episode runner."""
import asyncio
import json
import sys

from platforms.plus.entry import run_episode, wall_clock


def emit(packet):
    line = json.dumps(packet, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(line.encode()) >= 16_000_000:
        line = json.dumps({"content":[{"type":"text","text":"Result too large. Check live status before continuing. Reduce output size."}]})
    print(line, flush=True)


async def serve(mcp, ended, prompt):
    tools = [t.model_dump(include={"name","description","inputSchema"},by_alias=True)
             for t in await mcp.list_tools()]
    emit(dict(prompt=prompt, tools=tools))
    while not ended():
        line = sys.stdin.readline()
        if not line:
            return
        try:
            request = json.loads(line)
            reply = await mcp.call_tool(request["name"], request["arguments"])
            blocks = reply[0] if isinstance(reply,tuple) else reply
            emit({"content":[part.model_dump(by_alias=True,exclude_none=True,mode="json")
                             for part in blocks]})
        except Exception as exc:
            emit({"content":[{"type":"text","text":f"{type(exc).__name__}: {str(exc)[:1500]}. Check live state. Never replay an uncertain action."}]})


def drive(*, mcp, ended, prompt, model, model_reasoning_effort):
    asyncio.run(serve(mcp, ended, prompt))


if __name__ == "__main__":
    import trainlab
    try:
        with wall_clock() as arm:
            arm(600)
            initial = trainlab.reset(sys.argv[1],0)
        run_episode(initial,trainlab.step,drive)
    finally:
        with wall_clock() as arm:
            arm(180)
            trainlab.close()
