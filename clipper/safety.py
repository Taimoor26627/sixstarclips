"""Guideline check before anything is uploaded.

Based on YouTube's Community Guidelines and age-restriction rules:
- Nudity & sexual content: no sexual focus, suggestive themes, or suggestive titles.
- Violent & graphic content: game violence is allowed, but mass violence against civilians,
  torture or gore as the focus gets age-restricted (since Nov 17 2025).
- Hate & harassment: no slurs, no mocking real people.
- Age restriction: clips focused on swearing get restricted, so heavy swearing is skipped and
  the rest is muted in the audio.
- Real-world content (IRL stream moments, drugs, alcohol, dangerous acts) is skipped: we only post
  GTA 6 gameplay.

A clip must pass the keyword check AND (when Claude is set up) Claude's look at the frames,
the transcript and the title.
"""
import json
import os
import re
import shutil
import subprocess

from . import render

BLOCK = {
    "sexual": r"\b(gyatt?|thicc?|booty|boobs?|tits?|titties|naked|nude|nudity|strip\w*|"
              r"pole ?danc\w*|twerk\w*|sex\w*|horny|thirst\w*|onlyfans|hooker|prostitut\w*|lap ?dance|"
              r"shower|bikini|kiss\w*|rizz|sneaky pic|seduc\w*|hot girl|baddie|freaky|nsfw|18\+)\b",
    "slurs": r"\b(nigg\w*|fag\w*|retard\w*|tranny|chink|spic)\b",
    "mass violence": r"\b(massacre|rampage|killing spree|kill (everyone|everybody|them all)|mass shoot\w*|"
                     r"shoot(ing)? (up|everyone|civilians)|torture\w*|behead\w*|gore)\b",
    "real world": r"\b(irl|real life|weed|cocaine|drunk|vape|blunt|420|gun range|fight(ing)? (a )?fan|"
                  r"swat(ted)?|police (came|at my)|cops (came|at my))\b",
}
SWEAR = re.compile(r"\b(fuck\w*|shit\w*|bitch\w*|dick\w*|pussy|cunt|motherfuck\w*|damn|hell|ass|bastard)\b", re.I)


def keyword_check(title, transcript):
    text = f"{title} {transcript}".lower()
    for cat, rx in BLOCK.items():
        m = re.search(rx, text, re.I)
        if m:
            return False, f"{cat} ('{m.group(0)}')"
    words = max(1, len(transcript.split()))
    swears = len(SWEAR.findall(transcript))
    if swears >= 8 or (words >= 20 and swears / words > 0.15):   # the rest gets muted
        return False, f"too much swearing ({swears} in {words} words)"
    return True, ""


def frames(video, workdir, count=5):
    _, _, dur, _ = render.probe(video)
    out = []
    for i in range(count):
        t = dur * (i + 0.5) / count
        p = os.path.join(workdir, f"check_{i}.jpg")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1",
                        "-vf", "scale=360:-2", p], check=False, timeout=60)
        if os.path.exists(p):
            out.append(os.path.basename(p))
    return out


def claude_check(video, title, transcript, workdir):
    """Claude looks at frames + transcript + title. Returns (ok, reason) or None if unavailable."""
    if not shutil.which("claude") or not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return None
    pics = frames(video, workdir)
    prompt = (
        "You check YouTube Shorts for a GTA 6 streamer-clips channel BEFORE upload, against YouTube's "
        "Community Guidelines and age-restriction rules. Use the Read tool to look at these frames from "
        f"the Short: {', '.join(pics)}.\n"
        f"Title: {title}\nWhat is said (auto transcript): {transcript[:1500]}\n\n"
        "Reject (safe=false) if ANY of these apply:\n"
        "- sexual or suggestive focus: nudity, underwear/bikini focus, strip club, sexual jokes or innuendo, "
        "focus on breasts/buttocks, sexual dancing\n"
        "- realistic gore, torture, or mass violence against civilians as the focus\n"
        "- slurs, hateful or harassing language, or mocking a real person's body/identity\n"
        "- the clip is mostly the streamer's real life (IRL), not GTA 6 gameplay; drugs, alcohol, "
        "dangerous real-world acts\n"
        "- heavy swearing that is the main point of the clip\n"
        "- spoilers of the GTA 6 story ending\n"
        "Normal GTA gameplay (driving, police chases, crashes, funny NPCs, reactions) is fine.\n"
        'Return ONLY JSON: {"safe": true or false, "reason": "short reason"}'
    )
    try:
        r = subprocess.run(["claude", "-p", prompt, "--allowedTools", "Read", "--output-format", "text"],
                           capture_output=True, text=True, timeout=240, cwd=workdir)
        m = re.search(r"\{.*\}", r.stdout, re.S)
        if not m:
            print(f"  safety: Claude gave no answer ({r.stderr[:200]})")
            return None
        data = json.loads(m.group(0))
        return bool(data.get("safe")), str(data.get("reason", ""))[:160]
    except Exception as e:  # noqa: BLE001
        print(f"  safety: Claude check failed: {e}")
        return None


def check(video, title, transcript, workdir, strict_without_claude=True):
    ok, why = keyword_check(title, transcript)
    if not ok:
        return False, why
    got = claude_check(video, title, transcript, workdir)
    if got is None:
        # No visual check possible: only allow clips with clean, readable speech.
        if strict_without_claude and len(transcript.split()) < 3:
            return False, "no Claude check and no speech to check"
        return True, "keyword check only"
    return got
