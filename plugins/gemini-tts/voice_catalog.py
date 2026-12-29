"""Google's documented Gemini TTS studio voices, independent of billing and login.

This is a local fallback catalog. The full, account-specific AI Studio library
can contain additional voices and must be read from Google at runtime.
"""

SOURCE = "https://ai.google.dev/gemini-api/docs/speech-generation#prebuilt-voices"
SAMPLES = "https://docs.cloud.google.com/text-to-speech/docs/gemini-tts"
AUDIO = "https://docs.cloud.google.com/static/text-to-speech/docs/audio/"
DEMOS = {
    "Callirrhoe": ["gemini-3p1-flash-callirrhoe.wav", "gemini-tts-pro-callirhoe-amused.wav"],
    "Kore": ["gemini-tts-flash-kore-fast.wav"],
    "Aoede": ["gemini-tts-flash-lite-aoede-elated.wav"],
}
ZH = {
    "Bright": "明亮", "Upbeat": "轻快", "Informative": "解说", "Firm": "坚定",
    "Excitable": "热情", "Youthful": "年轻", "Breezy": "轻松", "Easy-going": "随和",
    "Breathy": "气声", "Clear": "清晰", "Smooth": "流畅", "Gravelly": "沙哑",
    "Soft": "柔和", "Even": "平稳", "Mature": "成熟", "Forward": "直接",
    "Friendly": "亲切", "Casual": "随意", "Gentle": "温柔", "Lively": "活泼",
    "Knowledgeable": "博学", "Warm": "温暖",
}

VOICES = (
    ("Zephyr", "Bright"), ("Puck", "Upbeat"), ("Charon", "Informative"),
    ("Kore", "Firm"), ("Fenrir", "Excitable"), ("Leda", "Youthful"),
    ("Orus", "Firm"), ("Aoede", "Breezy"), ("Callirrhoe", "Easy-going"),
    ("Autonoe", "Bright"), ("Enceladus", "Breathy"), ("Iapetus", "Clear"),
    ("Umbriel", "Easy-going"), ("Algieba", "Smooth"), ("Despina", "Smooth"),
    ("Erinome", "Clear"), ("Algenib", "Gravelly"), ("Rasalgethi", "Informative"),
    ("Laomedeia", "Upbeat"), ("Achernar", "Soft"), ("Alnilam", "Firm"),
    ("Schedar", "Even"), ("Gacrux", "Mature"), ("Pulcherrima", "Forward"),
    ("Achird", "Friendly"), ("Zubenelgenubi", "Casual"), ("Vindemiatrix", "Gentle"),
    ("Sadachbia", "Lively"), ("Sadaltager", "Knowledgeable"), ("Sulafat", "Warm"),
)


def find_voices(query: str = "") -> list[dict]:
    """Search public metadata locally. Keep each reference model explicit."""
    query = query.strip().casefold()
    matches = []
    for name, style in VOICES:
        if query not in f"{name} {style} {ZH[style]}".casefold():
            continue
        # Google's public table spells the Aoede reference filename "aoeda".
        slug = "aoeda" if name == "Aoede" else name.lower()
        matches.append({"name": name, "style": style, "style_zh": ZH[style],
                        "gemini_demos": [AUDIO + f for f in DEMOS.get(name, ())],
                        "chirp3_hd_reference": AUDIO + "chirp3-hd-" + slug + ".wav"})
    return matches


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps({"source": SOURCE, "voices": find_voices(" ".join(sys.argv[1:]))},
                     ensure_ascii=False, indent=2))
