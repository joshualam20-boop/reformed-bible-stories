"""Make one vertical Short from a topic and upload it to YouTube."""
import json, os, re, subprocess, sys, time
import edge_tts
import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

env = os.environ
VOICE = env.get("VOICE") or "en-US-AndrewNeural"
MODEL = env.get("GEMINI_MODEL") or "gemini-flash-latest"
PRIVACY = env.get("PRIVACY") or "private"


def next_topic():
    """First line in topics.txt that is not yet listed in done.txt."""
    done = set()
    if os.path.exists("done.txt"):
        with open("done.txt", encoding="utf-8") as f:
            done = {line.strip() for line in f}
    with open("topics.txt", encoding="utf-8-sig") as f:
        for line in f:
            if line.strip() and line.strip() not in done:
                return line.strip()
    sys.exit("Out of topics. Add more lines to topics.txt.")


def mark_done(topic):
    with open("done.txt", "a", encoding="utf-8") as f:
        f.write(topic + "\n")


def ask_gemini(prompt):
    """Try the main model, then the lighter backup, waiting between rounds."""
    for attempt, wait in enumerate((0, 60, 180), 1):
        time.sleep(wait)
        for model in (MODEL, "gemini-flash-lite-latest"):
            try:
                r = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model}:generateContent",
                    headers={"x-goog-api-key": env["GEMINI_API_KEY"]},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
                    timeout=180,
                )
                if r.ok:
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    meta = json.loads(text)
                    if all(k in meta for k in ("script", "title", "description", "scenes")):
                        print(f"Script written by {model}")
                        return meta
                print(f"Round {attempt}, {model}: {r.status_code} {r.text[:300]}")
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError,
                    KeyError, IndexError, TypeError, ValueError) as e:
                print(f"Round {attempt}, {model}: {e}")
    sys.exit("Both Gemini models are unavailable. Run again later.")


def write_script(topic):
    prompt = (
        f"Write a 390-410 word narration (just under three minutes) for a YouTube Short about: {topic}\n"
        "Build it around the creator's angle. Open with a gripping hook. Write as a viral storyteller: where the passage calls for it, build tension and drama, but never add events or words to Scripture. Do not ask viewers to like or subscribe. "
        "In the last third, speak directly to the viewer as 'you': ask searching "
        "questions and apply it, grounding what you should do in what God has "
        "done in Christ, as thankfulness and not to earn salvation. "
        "Use short, plain, warm spoken sentences. Do not invent facts or quotes. "
        "Stay faithful to the Three Forms of Unity, centred on Christ. "
        "Return JSON with keys: script, title (under 90 characters), "
        "description, scenes (a list of exactly 24 stock-video search terms "
        "of 1-3 words, in the order of the narration, matching each moment. "
        "Mostly show people, e.g. shepherd walking, crying woman, crowd desert, "
        "praying hands, man in storm. Never search for God, Jesus, angels, "
        "crosses, statues or religious paintings)."
    )
    return ask_gemini(prompt)


def search(query):
    r = requests.get(
        "https://pixabay.com/api/videos/",
        params={"key": env["PIXABAY_API_KEY"], "q": query[:100],
                "safesearch": "true", "per_page": 30},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["hits"]


BLOCKED = ("jesus", "christ", "god", "crucifix", "nativity", "statue", "painting", "angel")


def allowed(hit):
    words = re.findall(r"[a-z]+", hit.get("tags", "").lower())
    return not any(w in BLOCKED for w in words)


def get_footage(scenes):
    """One different clip per scene, in script order."""
    used, clips = set(), []
    for query in scenes[:30]:
        hit = None
        for term in (query, query.split()[-1], "landscape"):
            hit = next((h for h in search(term) if h["id"] not in used and allowed(h)), None)
            if hit:
                break
        if not hit:
            continue
        used.add(hit["id"])
        videos = hit["videos"]
        link = videos["medium"].get("url") or videos["small"]["url"]
        clip = requests.get(link, timeout=300)
        clip.raise_for_status()
        clips.append(f"clip{len(clips)}.mp4")
        with open(clips[-1], "wb") as out:
            out.write(clip.content)
        print(f"Clip {len(clips)}: {query}")
    if len(clips) < 15:
        sys.exit(f"Only {len(clips)} clips found. Run again.")
    return clips


CTA = " If this helped you, please like and subscribe."


def ass_time(t):
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def speak(text, rate):
    """Save the narration and return (start, end, word) for every word."""
    words = []
    talk = edge_tts.Communicate(text, VOICE, rate=rate, boundary="WordBoundary")
    with open("voice.mp3", "wb") as audio:
        for chunk in talk.stream_sync():
            if chunk["type"] == "audio":
                audio.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append((start, start + chunk["duration"] / 1e7, chunk["text"]))
    return words


# Optional opening text, e.g. "A story by <your pen name>". Empty = none.
CREDIT = ""


def make_captions(words, size=3):
    """Large captions; the word being spoken turns yellow."""
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: Default,DejaVu Sans,86,&H00FFFFFF,&H00000000,&H80000000,-1,1,7,3,2,60,60,520

Style: Credit,DejaVu Sans,44,&H00FFFFFF,&H00000000,&H80000000,0,1,3,1,8,60,60,260

[Events]
Format: Layer, Start, End, Style, Text
"""
    lines = []
    if CREDIT:
        lines.append(f"Dialogue: 0,{ass_time(0)},{ass_time(4)},Credit,{CREDIT}\n")
    for i in range(0, len(words), size):
        group = words[i:i + size]
        for n, (start, end, _) in enumerate(group):
            if n + 1 < len(group):
                end = group[n + 1][0]
            text = " ".join(
                ("{\\c&H00FFFF&}" + w + "{\\c&HFFFFFF&}") if k == n else w
                for k, (_, _, w) in enumerate(group))
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,{text}\n")
    with open("subs.ass", "w", encoding="utf-8") as f:
        f.write(head + "".join(lines))


def duration(path):
    return float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path]))


def render(script, clips):
    text = script.strip() + CTA
    words = speak(text, "-5%")
    length = duration("voice.mp3")
    if length > 178:  # Shorts must be 3 minutes or less
        words = speak(text, f"+{int((length * 0.95 / 176 - 1) * 100) + 1}%")
        length = duration("voice.mp3")
    make_captions(words)
    print(f"Video length: {length:.0f} seconds")
    part = length / len(clips) + 0.1
    crop = ("scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,fps=30")
    with open("list.txt", "w") as listing:
        for n, clip in enumerate(clips):
            subprocess.run(
                ["ffmpeg", "-y", "-stream_loop", "-1", "-i", clip,
                 "-t", str(part), "-an", "-vf", crop, "-c:v", "libx264",
                 "-preset", "veryfast", "-pix_fmt", "yuv420p", f"part{n}.mp4"],
                check=True,
            )
            listing.write(f"file 'part{n}.mp4'\n")
    captions = "subtitles=subs.ass"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt",
         "-i", "voice.mp3", "-map", "0:v", "-map", "1:a", "-vf", captions,
         "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-t", str(length), "short.mp4"],
        check=True,
    )


def upload(meta):
    creds = Credentials(
        None,
        refresh_token=env["YT_REFRESH_TOKEN"],
        client_id=env["YT_CLIENT_ID"],
        client_secret=env["YT_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
    )
    youtube = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": meta["title"][:100],
            "description": meta["description"] + "\n\nFootage: Pixabay\n#Shorts",
            "categoryId": "27",
        },
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False},
    }
    result = youtube.videos().insert(
        part="snippet,status", body=body,
        media_body=MediaFileUpload("short.mp4", resumable=True),
    ).execute()
    print("Uploaded: https://youtu.be/" + result["id"])


if __name__ == "__main__":
    topic = next_topic()
    for attempt in range(1, 4):
        meta = write_script(topic)
        count = len(meta["script"].split())
        if 370 <= count <= 430 or (attempt == 3 and count >= 300):
            break
        print(f"Script had {count} words, asking again.")
    else:
        sys.exit("Script stayed too short. Run again.")
    clips = get_footage(meta["scenes"])
    render(meta["script"], clips)
    upload(meta)
    mark_done(topic)
