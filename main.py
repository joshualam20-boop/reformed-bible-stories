"""Make one vertical Short from a topic and upload it to YouTube."""
import json, os, re, subprocess, sys, time
import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

env = os.environ
VOICE = env.get("VOICE") or "en-US-AndrewNeural"
MODEL = env.get("GEMINI_MODEL") or "gemini-flash-latest"
PRIVACY = env.get("PRIVACY") or "private"


def next_topic():
    """topics.txt lines: topic | your own angle or insight"""
    with open("topics.txt", encoding="utf-8") as f:
        topics = [line.strip() for line in f if line.strip()]
    i = int(env.get("GITHUB_RUN_NUMBER", "1")) - 1
    if i >= len(topics):
        sys.exit("Out of topics. Add more lines to topics.txt.")
    return topics[i]


def write_script(topic):
    prompt = (
        f"Write a 350-390 word narration (about two and a half minutes) for a YouTube Short about: {topic}\n"
        "Build it around the creator's angle. Open with a strong hook. "
        "Use short, plain, warm spoken sentences. Do not invent facts or quotes. "
        "Stay faithful to the Three Forms of Unity, centred on Christ. "
        "Return JSON with keys: script, title (under 90 characters), "
        "description, scenes (a list of exactly 20 stock-video search terms "
        "of 1-3 words, in the order of the narration, each showing a concrete "
        "thing or place mentioned at that moment, e.g. sheep, stormy sea, "
        "olive tree; no faces, no depictions of God or Jesus)."
    )
    for attempt in range(1, 4):
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
                headers={"x-goog-api-key": env["GEMINI_API_KEY"]},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                },
                timeout=300,
            )
            if r.status_code not in (429, 500, 503, 504):
                break
            problem = r.text
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            problem = str(e)
        print(f"Gemini attempt {attempt} failed: {problem}")
        if attempt == 3:
            sys.exit("Gemini did not answer after 3 tries. Try again later.")
        time.sleep(60)
    if not r.ok:
        print(r.text)
    r.raise_for_status()
    return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])


def search(query):
    r = requests.get(
        "https://pixabay.com/api/videos/",
        params={"key": env["PIXABAY_API_KEY"], "q": query[:100],
                "safesearch": "true", "per_page": 30},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["hits"]


def get_footage(scenes):
    """One different clip per scene, in script order."""
    used, clips = set(), []
    for query in scenes[:30]:
        hit = None
        for term in (query, query.split()[-1], "landscape"):
            hit = next((h for h in search(term) if h["id"] not in used), None)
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


def seconds(stamp):
    h, m, sec = stamp.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(sec)


def stamp(t):
    ms = round(t * 1000)
    return (f"{ms // 3600000:02}:{ms // 60000 % 60:02}:"
            f"{ms // 1000 % 60:02},{ms % 1000:03}")


def shorten_captions(path, size=4):
    """Split long captions into a few words at a time."""
    with open(path, encoding="utf-8") as f:
        blocks = re.split(r"\n\s*\n", f.read().strip())
    out = []
    for block in blocks:
        lines = block.splitlines()
        start, end = [seconds(x.strip()) for x in lines[1].split("-->")]
        words = " ".join(lines[2:]).split()
        per_word = (end - start) / len(words)
        for i in range(0, len(words), size):
            chunk = words[i:i + size]
            t0 = start + i * per_word
            t1 = t0 + len(chunk) * per_word
            out.append(f"{len(out) + 1}\n{stamp(t0)} --> {stamp(t1)}\n{' '.join(chunk)}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))


def render(script, clips):
    with open("script.txt", "w", encoding="utf-8") as f:
        f.write(script)
    subprocess.run(
        ["edge-tts", "--voice", VOICE, "--rate=-5%", "--file", "script.txt",
         "--write-media", "voice.mp3", "--write-subtitles", "subs.srt"],
        check=True,
    )
    shorten_captions("subs.srt")
    length = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", "voice.mp3"]))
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
    captions = ("subtitles=subs.srt:force_style='Fontsize=15,Bold=1,Outline=2,"
                "Alignment=2,MarginV=70'")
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
    for _ in range(3):
        meta = write_script(topic)
        if len(meta["script"].split()) >= 330:
            break
        print("Script too short, asking again.")
    else:
        sys.exit("Script stayed too short. Run again.")
    clips = get_footage(meta["scenes"])
    render(meta["script"], clips)
    upload(meta)
