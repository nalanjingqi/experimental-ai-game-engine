"""Aggregate build results without fabricating a zero where an earlier suite was absent."""
from pathlib import Path
import os, json, hashlib, argparse, html
from urllib.parse import quote

def records(root,out):
    def read(name):
        f=root/"reports"/name
        if not f.is_file():return None,None
        b=f.read_bytes()
        return json.loads(b),dict(file=os.path.relpath(f,out),sha256=hashlib.sha256(b).hexdigest())
    rows=[]
    def add(label,value,unit,ref,which):
        if value is not None:
            rows.append(dict(build=root.name,metric=label,value=value,unit=unit,source=ref,pointer=which))
    suite,ref=read("release/report.json")
    if suite:
        add("Regression time",suite.get("seconds"),"s",ref,"/seconds")
        add("Tasks passed",sum(1 for v in suite["tests"].values() if v["ok"]),"tasks",ref,"/tests")
        add("Tasks failed",sum(1 for v in suite["tests"].values() if not v["ok"]),"tasks",ref,"/tests")
        for k,v in suite["tests"].items():
            add("Test time · "+k,v.get("seconds"),"s",ref,"/tests/"+k+"/seconds")
    trace,ref=read("partitions/T04-T11.json")
    if trace:
        add("Interrupt recovery",trace["recovery"]["interruptions"],"runs",ref,"/recovery/interruptions")
        add("Full prior state restored",sum(i["old"] for v in trace["recovery"].values() if isinstance(v,list) for i in v if isinstance(i,dict) and "old" in i),"runs",ref,"/recovery")
    rec,ref=read("autonomy/valley/accept.json")
    if rec:add("Revision after rollback",rec["revert"],"rev",ref,"/revert")
    for label,path in [("Large edit","partitions/T04-scale.json"),("Load test","render/resident-high/summary.json"),("Valley test","render/T06/valley/summary.json")]:
        data,ref=read(path)
        if data:
            for j,r in enumerate(data["runs"]):
                n=" · "+str(j+1)
                for metric,key,val,unit in [("P95","p95_ms",r.get("p95_ms"),"ms"),("Present P95","presented_interval_ms/p95",r.get("presented_interval_ms",{}).get("p95"),"ms"),("GPU errors","gpu_errors",r.get("gpu_errors"),"runs")]:
                    add(label+" "+metric+n,val,unit,ref,"/runs/"+str(j)+"/"+key)
    return rows
def build(out,roots):
    out.mkdir(exist_ok=True,parents=True)
    data=[row for root in roots for row in records(root,out)]
    (out/"trends.json").write_text(json.dumps(data,ensure_ascii=False,indent=2))
    esc=html.escape
    def cell(row):
        if not row:return "<td>—</td>"
        return '<td><a title="'+esc(row["pointer"])+'" href="'+quote(row["source"]["file"])+'">'+str(round(row["value"],3))+" "+esc(row["unit"])+"</a></td>"
    m={};names=[root.name for root in roots]
    for row in data:m.setdefault(row["metric"],{})[row["build"]]=row
    body="".join("<tr><th>"+esc(metric)+"</th>"+"".join(cell(r.get(k)) for k in names)+"</tr>" for metric,r in m.items())
    title="".join("<th>"+esc(k)+"</th>" for k in names)
    (out/"trends.html").write_text("<!doctype html><html lang=\"en\"><meta charset=utf-8><meta name=viewport content=\"width=device-width,initial-scale=1\"><title>Venus · Build Trends</title> <style>body{font:16px/1.6 system-ui;background:#f4f6ef;color:#153839;max-width:980px;margin:auto;padding:4vw}a{color:#006858}table{width:100%;border-collapse:collapse}th,td{padding:10px;text-align:left;border-bottom:1px solid #dce6db}thead{position:sticky;top:0;background:#d4e5d9}tbody tr:hover{background:white}</style><a href=\"../report.html\">Back to Report</a><h1>Build Trends</h1><p>Select a value for a report. Dashes indicate missing data. Timing varies with system load. <a href=\"trends.json\">Data and sources</a></p><table><thead><tr><th>Metric</th>"+title+"</tr></thead><tbody>"+body+"</tbody></table></html>")
    print(len(data),"measurements")
if __name__=="__main__":
    a=argparse.ArgumentParser()
    a.add_argument("output",type=Path);a.add_argument("builds",type=Path,nargs="+")
    p=a.parse_args();build(p.output.resolve(),[r.resolve() for r in p.builds])
