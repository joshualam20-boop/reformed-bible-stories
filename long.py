"""Weekly 16:9 long video. Reuses the tools in main.py."""
import subprocess, sys
import main


def next_theme():
    with open("themes.txt", encoding="utf-8") as f:
        themes = [line.strip() for line in f if line.strip()]
    i = int(main.env.get("GITHUB_RUN_NUMBER", "1")) - 1
    if i >= len(themes):
        sys.exit("Out of themes. Add more lines to themes.txt.")
    return themes[i]


def write_script(theme):
    prompt = (
        f"Write a 1300-1500 word YouTube narration about: {theme}\n"
        "One connected story and explanation, in short, plain, warm spoken "
        "sentences. Open with a gripping hook. Build drama where the passage "
        "calls for it, but never add events or words to Scripture. Do not "
        "invent facts or quotes. Stay faithful to the Three Forms of Unity, "
        "centred on Christ. In the last third, speak to the viewer as 'you', "
        "grounding obedience in what God has done in Christ, as thankfulness "
        "and not to earn salvation. No headings, no spoken point numbers, and "
        "do not ask viewers to like or subscribe.\n"
        "Return JSON with keys: script, title (under 90 characters), "
        "description, scenes (exactly 30 stock-video search terms of 1-3 "
        "words in story order, mostly people; never God, Jesus, angels, "
        "crosses, statues or religious paintings)."
    )
    for attempt in range(1, 4):
        meta = main.ask_gemini(prompt)
        count = len(meta["script"].split())
        if 1100 <= count <= 1900 or (attempt == 3 and count >= 900):
            return meta
        print(f"Script had {count} words, asking again.")
    sys.exit("Script stayed too short. Run again later.")


def render(script, clips):
    words = main.speak(script.strip() + main.CTA, "-5%")
    length = main.duration("voice.mp3")
    print(f"Video length: {length / 60:.1f} minutes")
    main.make_captions(words, size=6)
    # Turn the vertical caption layout into a widescreen one
    with open("subs.ass", encoding="utf-8") as f:
        subs = f.read()
    subs = (subs.replace("PlayResX: 1080", "PlayResX: 1920")
                .replace("PlayResY: 1920", "PlayResY: 1080")
                .replace("DejaVu Sans,86,", "DejaVu Sans,62,")
                .replace(",60,60,520", ",60,60,70"))
    with open("subs.ass", "w", encoding="utf-8") as f:
        f.write(subs)

    part = length / len(clips) + 0.1
    fit = ("scale=1920:1080:force_original_aspect_ratio=increase,"
           "crop=1920:1080,setsar=1,fps=30")
    with open("list.txt", "w") as listing:
        for n, clip in enumerate(clips):
            subprocess.run(
                ["ffmpeg", "-y", "-stream_loop", "-1", "-i", clip,
                 "-t", str(part), "-an", "-vf", fit, "-c:v", "libx264",
                 "-preset", "veryfast", "-pix_fmt", "yuv420p", f"part{n}.mp4"],
                check=True,
            )
            listing.write(f"file 'part{n}.mp4'\n")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt",
         "-i", "voice.mp3", "-map", "0:v", "-map", "1:a",
         "-vf", "subtitles=subs.ass", "-c:v", "libx264", "-preset", "veryfast",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", str(length), "long.mp4"],
        check=True,
    )


def upload(meta):
    creds = main.Credentials(
        None,
        refresh_token=main.env["YT_REFRESH_TOKEN"],
        client_id=main.env["YT_CLIENT_ID"],
        client_secret=main.env["YT_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
    )
    body = {
        "snippet": {
            "title": meta["title"][:100],
            "description": meta["description"] + "\n\nFootage: Pixabay",
            "categoryId": "27",
        },
        "status": {"privacyStatus": main.PRIVACY, "selfDeclaredMadeForKids": False},
    }
    result = main.build("youtube", "v3", credentials=creds).videos().insert(
        part="snippet,status", body=body,
        media_body=main.MediaFileUpload("long.mp4", resumable=True),
    ).execute()
    print("Uploaded: https://youtu.be/" + result["id"])


if __name__ == "__main__":
    meta = write_script(next_theme())
    render(meta["script"], main.get_footage(meta["scenes"]))
    upload(meta)
