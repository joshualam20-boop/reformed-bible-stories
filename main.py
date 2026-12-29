"""Make one vertical Short from a topic and upload it to YouTube."""
import json, os, subprocess, sys, time
import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

env = os.environ
VOICE = env.get("VOICE") or "en-US-GuyNeural"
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
        f"Write a 40-55 second YouTube Short about: {topic}\n"
        "Build it around the creator's angle. Open with a strong hook. "
        "Use plain spoken words. Do not invent facts or quotes. "
        "Stay faithful to the Three Forms of Unity, centred on Christ. "
        "Return JSON with keys: script, title (under 90 characters), "
        "description, search (2 words for nature or landscape footage, "
        "no people, no religious images)."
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


def get_footage(query):
    r = requests.get(
        "https://pixabay.com/api/videos/",
        params={"key": env["PIXABAY_API_KEY"], "q": query[:100],
                "safesearch": "true", "per_page": 5},
        timeout=60,
    )
    r.raise_for_status()
    hits = r.json()["hits"]
    if not hits:
        sys.exit(f"No footage found for: {query}")
    videos = hits[0]["videos"]
    link = (videos["large"].get("url") or videos["medium"]["url"])
    clip = requests.get(link, timeout=300)
    clip.raise_for_status()
    with open("bg.mp4", "wb") as out:
        out.write(clip.content)


def render(script):
    with open("script.txt", "w", encoding="utf-8") as f:
        f.write(script)
    subprocess.run(
        ["edge-tts", "--voice", VOICE, "--file", "script.txt",
         "--write-media", "voice.mp3", "--write-subtitles", "subs.srt"],
        check=True,
    )
    vf = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
          "subtitles=subs.srt:force_style='Fontsize=14,Bold=1,Outline=2,"
          "Alignment=2,MarginV=70'")
    subprocess.run(
        ["ffmpeg", "-y", "-stream_loop", "-1", "-i", "bg.mp4", "-i", "voice.mp3",
         "-map", "0:v", "-map", "1:a", "-vf", vf, "-r", "30",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-shortest", "short.mp4"],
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
    meta = write_script(next_topic())
    get_footage(meta["search"])
    render(meta["script"])
    upload(meta)
