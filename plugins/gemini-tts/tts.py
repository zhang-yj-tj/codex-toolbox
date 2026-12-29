"""Gemini Interactions API. Commit each operation before its one possible POST."""
import base64
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import wave
from urllib.parse import urlencode
from contextlib import closing

from credentials import credential, home, onboarding

MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
LIMIT = 64 * 1024 * 1024
BILLING = {
    "billing": "potentially_billable", "credit_applicability": "unknown", "quota_remaining": "unknown",
    "pricing": "https://ai.google.dev/gemini-api/docs/pricing",
    "usage": "https://aistudio.google.com/usage",
    "notice": "合成会向 Google 发送台词和风格，可能产生费用。赠金是否抵扣、可用额度和实际账单请在项目中核对。",
}


def status():
    _, source = credential()
    return {**BILLING, "key_source": source, "online_verification": "unchecked",
            "models": MODELS, "gallery": str(Path(__file__).with_name("voices.html")),
            "api_keys": "https://aistudio.google.com/apikey"}


def body_for(text, voice, model, style):
    if model not in MODELS or not isinstance(voice, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", voice):
        raise ValueError()
    if not isinstance(text, str) or not text.strip() or len(text) > 8000:
        raise ValueError()
    if not isinstance(style, str) or len(style) > 500:
        raise ValueError()
    item = {"type": "text", "text": text}
    if style.strip():
        item["annotations"] = [{"type": "speech_metadata", "style": style}]
    payload = {"model": model, "store": False, "input": [{"type": "user_input", "content": [item]}],
               "response_format": {"type": "audio", "mime_type": "audio/wav"},
               "generation_config": {"speech_config": [{"voice": voice}]}}
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def request(key, route, body=None):
    # Fixed origin, system certificate verification, no redirects or automatic retries.
    conn = http.client.HTTPSConnection("generativelanguage.googleapis.com", timeout=120)
    try:
        conn.request("POST" if body else "GET", "/v1beta/" + route, body=body,
                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        with conn.getresponse() as response:
            raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise ValueError()
            if response.status != 200:
                return response.status, {}
            return 200, json.loads(raw)
    finally:
        conn.close()


def parse_audio(data):
    if data.get("status") != "completed":
        raise ValueError()
    parts = [part for step in data["steps"] if step["type"] == "model_output"
             for part in step["content"] if part["type"] == "audio"]
    if len(parts) != 1 or parts[0].get("mime_type", "audio/wav").split(";")[0].lower() != "audio/wav":
        raise ValueError()
    return base64.b64decode(parts[0]["data"], validate=True)


def verify(audio):
    if audio[:4] != b"RIFF" or int.from_bytes(audio[4:8], "little") + 8 != len(audio):
        raise ValueError()
    with wave.open(io.BytesIO(audio), "rb") as wav:
        frames = wav.getnframes()
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, 24000, "NONE"):
            raise ValueError()
        if not frames or frames > len(audio) // 2 or len(wav.readframes(frames + 1)) != frames * 2:
            raise ValueError()
        return {"seconds": round(frames / 24000, 4), "sha256": hashlib.sha256(audio).hexdigest()}


def existing(path, result):
    try:
        if path.is_symlink() or path.stat().st_size > LIMIT:
            raise ValueError()
        meta = verify(path.read_bytes())
        if "sha256" in result and result["sha256"] != meta["sha256"]:
            raise ValueError()
        return {**result, **meta, "state": "completed", "wav": str(path)}
    except (OSError, ValueError, wave.Error, EOFError):
        return {**result, "state": "artifact_missing_or_invalid", "automatic_retry": False}


def receipt(request_id, *, job=None, authorized=False):
    if not isinstance(request_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{7,79}", request_id):
        raise ValueError()
    root = home() / "outputs"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / ("tts-" + request_id + ".wav")
    with closing(sqlite3.connect(root / "receipts.sqlite3", timeout=8)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, digest TEXT, result TEXT)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT digest,result FROM runs WHERE id=?", (request_id,)).fetchone()
        info = {"request_id": request_id, "automatic_retry": False}
        if row:
            if job and job[0] != row[0]:
                return {**info, "state": "request_id_conflict"}
            saved = json.loads(row[1])
            if saved["state"] == "completed":
                return existing(path, saved)
            if saved["state"] == "pending_or_unknown" and path.exists():
                recovered = existing(path, saved)
                if recovered["state"] == "completed":
                    db.execute("UPDATE runs SET result=? WHERE id=?", (json.dumps(recovered), request_id))
                    db.commit()
                    return recovered
            return saved
        if not job:
            return {**info, "state": "not_found"}
        digest, body, model, voice = job
        info.update(model=model, voice=voice)
        if not authorized:
            return {**info, **BILLING, "state": "authorization_required"}
        key, source = credential()
        if not key:
            db.rollback()
            return {**info, "state": "authentication_required", "interaction": onboarding()}
        if path.exists() or path.is_symlink():
            return {**info, "state": "output_conflict"}
        match = db.execute("SELECT id FROM runs WHERE digest=? AND json_extract(result,'$.state') = 'pending_or_unknown' LIMIT 1", (digest,)).fetchone()
        if match:
            return {**info, "state": "duplicate_request", "original_request_id": match[0]}
        info["state"] = "pending_or_unknown"
        db.execute("INSERT INTO runs VALUES (?,?,?)", (request_id, digest, json.dumps(info)))
        db.commit()

        try:
            code, data = request(key, "interactions", body)
            if code != 200:
                info["http_status"] = code
                if 400 <= code < 500:
                    info["state"] = {401: "authentication_rejected", 403: "access_denied",
                                     429: "quota_or_rate_limit"}.get(code, "request_rejected")
            else:
                audio = parse_audio(data)
                meta = verify(audio)
                with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
                    tmp.write(audio)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                try:
                    os.link(tmp.name, path)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
                info = existing(path, {**info, **meta})
                usage = data.get("usage") or {}
                info["usage"] = {k: v for k, v in usage.items()
                                 if k in {"total_input_tokens", "total_output_tokens", "total_tokens"}
                                 and type(v) is int and v >= 0}
        except Exception:
            # Interrupted POST or malformed output can still incur charges.
            info["state"] = "pending_or_unknown"
        db.execute("UPDATE runs SET result=? WHERE id=?", (json.dumps(info), request_id))
        db.commit()
        if info["state"] == "authentication_rejected" and source == "dpapi":
            return {**info, "interaction": onboarding(replace=True)}
        return info


def synthesize(request_id, text, voice="Kore", model=MODELS[0], style="", billable_authorized=False):
    body = body_for(text, voice, model, style)
    job = (hashlib.sha256(body).hexdigest(), body, model, voice)
    return receipt(request_id, job=job, authorized=billable_authorized is True)


FILTERS = ("search", "language_code", "region_code", "accent", "gender", "pitch", "persona", "context", "type", "page_token")


def library(page_size=15, **filters):
    if type(page_size) is not int or not 1 <= page_size <= 30:
        raise ValueError()
    for k, value in filters.items():
        values = value if isinstance(value, list) else [value]
        if k not in FILTERS or not 1 <= len(values) <= 6 or (k in {"search", "page_token"} and isinstance(value, list)):
            raise ValueError()
        if any(not isinstance(v, str) or not v.strip() or len(v) > (2048 if k == "page_token" else 128) for v in values):
            raise ValueError()
    key, source = credential()
    if not key:
        return {"state": "authentication_required", "key_source": source}
    try:
        code, data = request(key, "voices?" + urlencode({"page_size": page_size, **filters}, doseq=True))
        if code != 200:
            return {"state": "library_unavailable", "http_status": code}
        result = []
        for item in data["voices"][:page_size]:
            row = {name: item[name][:256] for name in ("id", "display_name", "language_code", "region_code",
                   "accent", "gender", "pitch", "description", "type") if isinstance(item.get(name), str)}
            row["preview"] = "get_voice_sample" if "prompted" in item else "studio_or_synthesis"
            result.append(row)
        token = data.get("next_page_token", "")
        return {"state": "listed", "api_cost": "unknown", "voices": result, "next_page_token": token if isinstance(token, str) and len(token) <= 2048 else "",
                "studio": "https://aistudio.google.com/generate-speech"}
    except Exception:
        return {"state": "library_unavailable"}

def get_voice_sample(voice_id):
    if not re.fullmatch(r"voice_[A-Za-z0-9_-]{1,120}", voice_id):
        raise ValueError()
    key, source = credential()
    if not key:
        return {"state": "authentication_required", "key_source": source}
    try:
        code, data = request(key, "voices/" + voice_id)
        if code != 200:
            return {"state": "sample_unavailable", "http_status": code}
        sample = data.get("sample_audio") or {}
        if data.get("id") != voice_id or sample.get("mime_type") != "audio/wav" or not sample.get("data"):
            return {"state": "sample_unavailable", "studio": "https://aistudio.google.com/generate-speech"}
        raw = base64.b64decode(sample["data"], validate=True)
        meta = verify(raw)
        folder = home() / "samples"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / (meta["sha256"] + ".wav")
        if not path.exists():
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
                tmp.write(raw)
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                pass
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        return existing(path, {**meta, "api_cost": "unknown"})
    except Exception:
        return {"state": "sample_unavailable"}
