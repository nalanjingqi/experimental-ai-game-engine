"""Local workers run under a clean environment. No adapter code enters this process."""
import os
import json
import sys
import time

if os.environ.get("VENUS_CREATION_COMPAT_22")=="1":
    sys.path.insert(0,os.environ["VENUS_ENGINE_HOME"])
from . import api, creation_review23 as review, creation_store23 as store
if os.environ.get("VENUS_CREATION_COMPAT_22")=="1":
    from . import creation_plan23
    api.TOOLS.update(creation_plan23.definitions(api))
from .state import Fault


def main(action,run,variant):
    if action=="run":
        from . import creation23
        path=store.folder(run)
        with store.locked(path):
            row=store.read(path)
            if row["status"]=="running" and not (path/"pause").exists() and not (path/"cancel").exists():
                creation23._procedural(path,row)
        return
    path=store.folder(run)
    row=store.read(path)
    if action=="tool":
        from . import creation23
        task=row["tool_job"]
        try:
            result=creation23._read_tool(path,row,task["name"],task["params"])
            reply=dict(result=result,generated=row["generated"])
        except Fault as err:
            reply=dict(error=err.info)
        store.save_file(creation23._result_path(path,task),reply)
        return
    plan=row["pending"][variant]["plan"]
    started=time.monotonic()
    try:
        with store.isolated(path,row):
            result=review.evaluate(row,plan)
    except Fault as err:
        result={"status":"failed","issues":[err.info]}
    except (TypeError,ValueError,IndexError,KeyError,RecursionError,OverflowError,OSError) as err:
        result={"status":"failed","issues":[{"code":"creation_invalid","message":str(err)[:256]}]}
    result["elapsed_s"]=round(time.monotonic()-started,3)
    store.save_file(path/("result-"+row["pending"][variant]["ticket"]+".json"),result)


if __name__=="__main__":
    main(*sys.argv[1:])
