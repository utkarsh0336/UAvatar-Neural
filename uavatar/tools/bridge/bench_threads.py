"""In the RUNNING app (game + bridge): compare CPU thread splits between the AI (Ollama) and the voice (Kokoro) by the
speech stalls they cause on long answers. For each split: write the config, restart the bridge, one warm-up
question, then two long questions; read the bridge log's 'speech: N chunks, stalls K (total S s)' lines.
Usage: python bench_threads.py "ollama:kokoro" ...   e.g. 0:10 8:6 8:8   (0 = Ollama default)"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "bridge_log.txt")
CFG = os.path.join(HERE, "bridge_config.json")
QS = ["Can you explain how vaccines train the immune system?",
      "What are the main benefits of regular walking for older adults?"]


def restart_bridge():
    subprocess.run(["powershell", "-c", "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Where-Object "
                    "{ $_.CommandLine -match 'nancy_bridge' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"])
    time.sleep(1)
    subprocess.Popen(["pythonw", os.path.join(HERE, "nancy_bridge.py"), "--log", LOG])
    for _ in range(60):
        time.sleep(1)
        try:
            urllib.request.urlopen("http://127.0.0.1:8765/health", timeout=2)
            break
        except Exception:
            pass
    time.sleep(15)


def send(q):
    code = f"import unreal\nunreal.NancyBridgeLibrary.nancy_send({q!r})"
    subprocess.run([sys.executable, os.path.join(HERE, "..", "ue_exec.py"), "-c", code], capture_output=True)


for split in sys.argv[1:]:
    o, k = (int(v) for v in split.split(":"))
    c = json.load(open(CFG, encoding="utf-8"))
    if o:
        c["providers"]["local"]["num_thread"] = o
    else:
        c["providers"]["local"].pop("num_thread", None)
    c["tts"]["providers"]["kokoro"]["threads"] = k
    json.dump(c, open(CFG, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    restart_bridge()
    send("Hi Nancy, how are you?")                         # warm-up (Ollama reloads with new thread settings)
    time.sleep(25)
    mark = os.path.getsize(LOG)
    for q in QS:
        send(q)
        time.sleep(48)
    txt = open(LOG, encoding="utf-8", errors="ignore").read()[mark:]
    stalls = re.findall(r"stalls (\d+) \(total ([\d.]+) s\)", txt)
    firsts = re.findall(r"first speech [\d.]+ s ready in (\d+) ms", txt)
    totals = re.findall(r"done via \w+: first (\d+) ms, total (\d+) ms, (\d+) chars", txt)
    print(f"ollama {o or 'default'} / kokoro {k}: stalls {stalls}  first-speech synth ms {firsts}  "
          f"AI (first ms, total ms, chars) {totals}", flush=True)
