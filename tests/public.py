"""Portable checkout, localization, sample assets and protocol parity checks."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import animation, creation_plan23, i18n, routes24, workspace


class PublicCheckout(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.folder = Path(area.name)
        self.env = {k:v for k,v in os.environ.items() if not k.startswith("VENUS_")}
        self.env.update(VENUS_SETTINGS_DIR=str(self.folder), PYTHONDONTWRITEBYTECODE="1")

    def cli(self, *args, stdin="", status=0):
        p = subprocess.run([sys.executable, "-B", ROOT/"venus", *args], cwd=self.folder,
                           env=self.env, input=stdin, capture_output=True, text=True, timeout=45)
        self.assertEqual(p.returncode,status,p.stderr or p.stdout[:500])
        return p.stdout

    def test_catalog(self):
        translations=i18n.catalog()
        self.assertTrue(translations)
        for source, target in translations.items():
            self.assertTrue(target.strip(), source)
            for pattern in (r"\{\d+\}",r"%\.\d+f|%d"):
                self.assertCountEqual(re.findall(pattern,source),re.findall(pattern,target),source)
        for path in [ROOT/"venus", *(ROOT/"engine").glob("*.py")]:
            for call in ast.walk(ast.parse(path.read_text())):
                if isinstance(call, ast.Call) and isinstance(call.func,ast.Name) and call.func.id=="tr":
                    self.assertIn(call.args[0].value,translations)
        for path in (ROOT/"native/Sources").glob("*.swift"):
            for key in re.findall(r'(?<!\w)V\("([^"]*)"',path.read_text()):
                self.assertIn(key.replace("\\n","\n"),translations)

    def test_defaults_and_persistence(self):
        default=self.cli("--help")
        self.assertTrue(default.startswith("Usage"))
        (self.folder/"Language.txt").write_text("zh-Hans")
        localized=self.cli("--help")
        self.assertNotEqual(localized,default)
        self.assertEqual(self.cli("--lang","zh-CN","--help"),localized)
        self.assertEqual(self.cli("--lang","en","--help"),default)
        self.assertEqual(json.loads(self.cli("--lang","xx","--help",status=1))["error"]["code"],"invalid_language")
        self.assertEqual((self.folder/"Language.txt").read_text(),"zh-Hans")

    def test_cli_project_identity(self):
        project=self.folder/"Game Workspace"
        self.cli("--lang","zh-Hans","project.create",json.dumps(dict(directory=str(project),name="Demo",template="sandbox")))
        before = (project/"Scenes/main.json").read_bytes()
        self.assertNotRegex(before.decode(),r"[\u3400-\u9fff]")
        en=json.loads(self.cli("--project",project,"--lang","en","project.describe"))["result"]
        zh=json.loads(self.cli("--lang","zh-Hans","--project",project,"project.describe"))["result"]
        self.assertEqual(en["content_sha256"],zh["content_sha256"])
        self.assertEqual(en["source"],zh["source"])
        self.assertEqual(before,(project/"Scenes/main.json").read_bytes())
        self.assertNotIn(str(ROOT),en["source"])
        a,b=[json.loads(self.cli("--lang",lang,"invalid.tool",status=1))["error"] for lang in ["en","zh"]]
        self.assertEqual(a["code"],b["code"])
        self.assertNotEqual(a["message"],b["message"])

    def test_bilingual_mcp(self):
        messages = [
            dict(id=1,method="initialize",params=dict(protocolVersion="2025-11-25")),
            dict(id=2,method="tools/list",params={}),
        ]
        payload="".join(json.dumps(dict(item,jsonrpc="2.0"))+"\n" for item in messages)
        def definitions(lang):
            lines=self.cli("--lang",lang,"mcp",stdin=payload).splitlines()
            return {x["name"]:x for x in json.loads(lines[-1])["result"]["tools"]}
        en,zh=definitions("en"),definitions("zh-Hans")
        self.assertEqual(set(en),set(zh))
        for reference, tools in (("docs/tools.md", en), ("locales/tools.zh-Hans.md", zh)):
            lines = (ROOT/reference).read_text(encoding="utf-8").splitlines()
            entries = [line.split(chr(96))[1] for line in lines if line.startswith("| " + chr(96))]
            self.assertCountEqual(entries, list(tools))
        self.assertGreaterEqual(len(en),82)
        for name in en:
            self.assertNotEqual(en[name]["description"],zh[name]["description"],name)
            def structural(value):
                if isinstance(value,dict):
                    return {k:structural(v) for k,v in value.items() if k!="description"}
                if isinstance(value,list):
                    return list(map(structural,value))
                return value
            self.assertEqual(structural(en[name]),structural(zh[name]),name)

    def test_mcp_config(self):
        folder = self.folder / 'Valley "North"'
        self.cli("project.create", json.dumps(dict(directory=str(folder), name="Valley", template="sandbox")))
        manifest = folder / "Venus.venus"
        def config(*args, status=0):
            p = subprocess.run([sys.executable, "-B", ROOT/"tools/mcp_config.py", *args],
                               env=self.env, cwd=self.folder, capture_output=True, text=True, timeout=55)
            self.assertEqual(p.returncode, status, p.stderr)
            return p.stdout
        opt = ["--project", str(folder), "--lang", "zh-Hans"]
        entry = json.loads(config(*opt))["mcpServers"]["venus"]
        self.assertTrue(Path(entry["command"]).is_absolute())
        self.assertEqual(entry["args"], ["-B", str(ROOT/"venus"), "--lang", "zh-Hans",
                                        "--project", str(manifest.resolve()), "mcp"])
        codex = config(*opt, "--format", "codex")
        if sys.version_info >= (3, 11):
            import tomllib
            self.assertEqual(tomllib.loads(codex)["mcp_servers"]["venus"], entry)
        else:
            lines = codex.splitlines()
            self.assertEqual(lines[0], "[mcp_servers.venus]")
            self.assertEqual({k: json.loads(v) for k,v in (line.split(" = ", 1) for line in lines[1:])}, entry)
        before = (folder/"Scenes/main.json").read_bytes()
        report = json.loads(config("--project", str(manifest), "--lang", "zh-Hans", "--check"))
        self.assertTrue(report["ok"])
        self.assertGreaterEqual(report["tools"], 82)
        self.assertEqual(report["revision"], 0)
        self.assertEqual(before, (folder/"Scenes/main.json").read_bytes())
        self.assertEqual(config("--project", str(self.folder/"absent"), status=2), "")

    def test_bilingual_briefs(self):
        z=i18n.catalog()
        for brief in ["Keep trees, BLUE Lighthouse", z["keep"]+z["forest"]+", "+z["blue"]+z["lighthouse"]]:
            result=creation_plan23.interpret(brief)
            self.assertTrue(result["constraints"])
            self.assertEqual(result["palette"],"blue")
            self.assertEqual(result["theme"],"lighthouse")
        for brief in ["Short autumn tutorial",z["short"]+z["autumn"]]:
            plan=routes24.plan(dict(brief=brief,seed=40))
            self.assertEqual(plan["style"],"autumn")
            self.assertEqual(plan["radius_m"],42)

    def test_starter_media(self):
        with workspace.use_project(ROOT):
            self.assertEqual(animation.rigs(dict(name="trailbot"))["total"],7)
            for clip in animation.query({})["items"]:
                animation.query(dict(name=clip["source_name"]))
                sample=animation.sample(dict(name=clip["source_name"],frame=7.5))
                self.assertTrue(all(b["bound"] for b in sample["bones"]))
            self.assertEqual(animation.query(dict(scope="project"))["total"],12)
        output=self.folder/"tile.png"
        self.cli("asset.export_texture",json.dumps(dict(id="tex.slate",output=str(output))))
        self.assertEqual(output.read_bytes(), (ROOT/"ArtLibrary/Starter/slate.png").read_bytes())

    def test_model_sources(self):
        kit=ROOT/"engine/kit24"
        count=0
        for prop in json.loads((kit/"Kit.json").read_bytes()).values():
            for level in ("lod0","lod1"):
                if level not in prop:
                    continue
                record=prop[level]
                asset=record["asset"].split(".")[1]
                model=kit/"Models"/(asset+".glb")
                self.assertEqual(hashlib.sha256(model.read_bytes()).hexdigest(),asset)
                self.assertEqual((kit/record["glb"]).read_bytes(),model.read_bytes())
                self.assertEqual(hashlib.sha256((kit/record["blend"]).read_bytes()).hexdigest(),record["source_sha256"])
                self.assertTrue((kit/record["recipe"]).is_file())
                source=json.loads((kit/"Models/Sources"/(record["source_id"]+".json")).read_bytes())
                self.assertEqual(source["versions"][0]["source_sha256"],record["source_sha256"])
                count+=1
        self.assertEqual(count,11)


if __name__=="__main__":
    unittest.main(verbosity=2)
