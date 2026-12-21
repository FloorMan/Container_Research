import json, re, pathlib
here = pathlib.Path(__file__).parent
steps, chapter = [], None
for line in (here / "tutorial.md").read_text(encoding="utf-8").splitlines():
    m = re.match(r"## (Chapter \d+: .*|Strategy tip popups)", line)
    if m:
        chapter = m.group(1).strip(); continue
    if not line.startswith("|") or chapter is None: continue
    c = [x.strip() for x in line.strip().strip("|").split("|")]
    if not re.match(r"^(\d+\.\d+|T\.\d+)$", c[0]): continue
    if len(c) == 5: sid, trig, hl, text, does = c
    else: sid, trig, text = c; hl = None; does = "Continue"
    tip = sid.startswith("T.") or trig.startswith("Tip")
    trig = re.sub(r"^Tip, ", "", trig)
    steps.append({"id": sid, "chapter": chapter, "trigger": trig, "highlight": hl, "text": text,
                  "requires": None if does == "Continue" else does, "tip": tip})
out = {"version": 1, "rules": "10th Anniversary, Off-Shore Bank on", "players": 3, "you": "blue", "bots": ["red", "yellow"],
       "note": "Triggers are plain-language for now; convert each to an engine event + condition (see tutorial.md, 'Building it into the simulator').",
       "steps": steps}
(here / "tutorial_steps.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
print(len(steps), "steps")
