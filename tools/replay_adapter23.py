"""Developer-only protocol fixture. Replays saved candidate plans, never infers."""
import json
from pathlib import Path
import sys

usage=dict(model="replay/1",input_tokens=0,output_tokens=0,cost_usd=0)


def command(**kw):
    print(json.dumps(dict(kw,usage=usage),ensure_ascii=False),flush=True)
    return json.loads(input())


hello=json.loads(input())
assert hello["protocol"]=="venus.autonomy/1"
# Fixture assets contain only plans to replay. Never supply secret tests here.
plans=json.loads((Path(sys.argv[1])/"plans.json").read_bytes())
fallback="scene.query"
name="world.summary" if any(t["name"]=="world.summary" for t in hello["tools"]) else fallback
command(call=name)
chosen=None
for plan in plans:
    result=command(call="creation.offer",args=dict(request_id="replay."+plan["variant"],plan=plan))
    if result.get("ok"):
        chosen=result["result"].get("recommended")
print(json.dumps(dict(submit=chosen,usage=usage) if chosen else dict(stop=True,usage=usage)),flush=True)
