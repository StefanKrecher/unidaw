#!/usr/bin/env python3
"""Exercise the actual release via the published port and MCP stdio.

Uses only deterministic, synthetic audio. No external model or LLM calls.
Run from the repository root with a running Compose service. --verify checks
that the exact rendered WAV and project survive container replacement.
"""
import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave

BASE = "http://127.0.0.1:7400"
HOME = "/home/unidaw"
PROJECTS = HOME + "/projects"
TOKEN_FILE = HOME + "/.config/unidaw/api-token-7400"
COMPOSE = ["docker", "compose", "exec", "-T", "unidaw"]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def say(message):
    print("PASS: " + message, flush=True)


def request(path, data=None, headers=None, expected=200, timeout=120):
    req = urllib.request.Request(BASE + path, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status, body = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, body = error.code, error.read()
    require(status == expected, f"{path.split('?')[0]}: HTTP {status}, expected {expected}")
    return body


def ready():
    for _ in range(90):
        try:
            if json.loads(request("/health", timeout=2)).get("ok") is True:
                return
        except (OSError, RuntimeError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError("UniDAW /health did not become ready")


def inside(*args, input_text=None, timeout=120):
    return subprocess.run(COMPOSE + list(args), input=input_text, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, check=True).stdout


class Api:
    def __init__(self):
        self.token = inside("cat", TOKEN_FILE).strip()
        require(bool(self.token), "empty API token")
        # Never print the token or raw HTML containing it.
        self.headers = {"Authorization": "Bearer " + self.token,
                        "Origin": BASE, "Content-Type": "application/json"}

    def __call__(self, op, **params):
        result = json.loads(request("/command", json.dumps({"op": op, **params}).encode(), self.headers))
        require(result.get("ok") is True, f"{op} failed: {result.get('error', 'unknown error')}")
        return result

    def upload(self, name, content):
        headers = dict(self.headers, **{"Content-Type": "application/octet-stream"})
        result = json.loads(request("/upload?" + urllib.parse.urlencode({"name": name}), content, headers))
        require(result.get("ok") is True and result.get("bytes") == len(content), "upload failed")
        return result["file"]


def check_web(api):
    require(inside("id", "-u").strip() == os.environ.get("UNIDAW_EXPECTED_UID", "10001"), "unexpected runtime UID")
    for path in ("/", "/ui"):
        html = request(path, timeout=10)
        require(b"seedPanel" in html and b"dawd-token" in html, "original web UI not served")
    require(len(request("/vendor/webawesome/dist/webawesome.loader.js")) > 0, "missing vendor resource")
    say("non-root process, original HTML and vendor JavaScript reachable through host port")
    payload = b'{"op":"ping"}'
    request("/command", payload, expected=401)
    request("/command", payload, {"Authorization": "Bearer incorrect"}, expected=401)
    request("/health", headers={"Host": "example.invalid:7400"}, expected=403)
    request("/command", payload, dict(api.headers, Origin="https://example.invalid"), expected=403)
    api("ping")
    say("upstream authentication, Host and Origin checks preserved")


def make_tone(frequency, amplitude, seconds=3, rate=48000):
    # Stereo PCM16 with a short fade at each end, to avoid artificial clicks.
    buffer = io.BytesIO()
    frames = bytearray()
    n = seconds * rate
    for i in range(n):
        fade = min(1.0, i / (rate * 0.02), (n - 1 - i) / (rate * 0.02))
        sample = round(32767 * amplitude * fade * math.sin(2 * math.pi * frequency * i / rate))
        frames.extend(struct.pack("<hh", sample, sample))
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(frames)
    return buffer.getvalue()


def check_wav(data):
    with wave.open(io.BytesIO(data), "rb") as reader:
        require(reader.getnchannels() == 2, "expected stereo WAV")
        require(reader.getsampwidth() == 2, "expected 16-bit PCM WAV")
        require(reader.getframerate() == 48000, "unexpected sample rate")
        require(reader.getnframes() >= 48000, "render is too short")
        frames = reader.readframes(reader.getnframes())
    peak = max(abs(s[0]) for s in struct.iter_unpack("<h", frames)) / 32768
    require(0.001 < peak < 0.9999, f"silent or full-scale render (peak {peak})")
    return peak


def download(path):
    return request("/audio?" + urllib.parse.urlencode({"path": path}))


def check_mcp():
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "docker-smoke", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "unidaw_command", "arguments": {"op": "ping"}}},
    ]
    out = inside("python3", "/opt/unidaw/unidaw_mcp.py", input_text="".join(json.dumps(m) + "\n" for m in messages))
    responses = {r["id"]: r for r in map(json.loads, out.splitlines())}
    require(responses[1]["result"]["serverInfo"]["name"] == "unidaw", "MCP initialize failed")
    names = {t["name"] for t in responses[2]["result"]["tools"]}
    require({"unidaw_start", "unidaw_command"} <= names, "MCP tools missing")
    r = responses[3]["result"]
    require(not r.get("isError") and json.loads(r["content"][0]["text"]).get("ok") is True, "MCP ping failed")
    say("MCP initialize, tools/list and authenticated tools/call via Docker exec")


def create_mix(api, artifacts):
    project = PROJECTS + "/docker-smoke-" + uuid.uuid4().hex[:12]
    inside("mkdir", "-p", project)
    api("treeSeed", dir=project, label="Docker smoke")
    api("treeSettings", autoBranch=False)
    api("addSection", name="Smoke", length=4)
    tracks = []
    for name, freq, amp in [("Bass", 110, 0.20), ("Lead", 440, 0.10)]:
        content = make_tone(freq, amp)
        file = api.upload(name + ".wav", content)
        require(download(file) == content, "uploaded original changed")
        track = api("createTrack", name=name, type="audio")["index"]
        api("addClip", track=track, file=file, section="Smoke", start=0)
        result = api("analyze", file=file)
        require(result.get("silent") is False and isinstance(result.get("lufs"), (int, float)), "stem analysis failed")
        tracks.append((track, file, hashlib.sha256(content).hexdigest()))
    # Names are resolved by the same upstream op dispatcher used by MCP.
    say("two synthetic WAV stems uploaded unchanged, imported and analyzed")
    for track_name, gain, pan in [("Bass", -6, -0.2), ("Lead", -3, 0.2)]:
        result = api("trackMix", track=track_name, volumeDb=gain, pan=pan)
        require(abs(result["volumeDb"] - gain) < 0.1 and abs(result["pan"] - pan) < 0.01, "mixer setting mismatch")
    eq = api("addPlugin", name="Equaliser", track="Bass", at="end")["id"]
    api("listParameters", plugin=eq)
    api("addPlugin", name="Compressor", at="master")
    limiter = api("addPlugin", name="Limiter", at="master")["id"]
    api("setParameter", plugin=limiter, reals={"Gain": 2, "Ceiling": -1})
    mix = api("analyze", section="Smoke")
    require(mix.get("silent") is False and isinstance(mix.get("truePeakDb"), (int, float)), "mix analysis failed")
    say("track mixer, EQ, compressor, limiter and mix analysis")
    out = project + "/docker-smoke.wav"
    api("render", file=out, format="wav", sampleRate=48000, bitDepth=16,
        section="Smoke", normalize="lufs", level=-18)
    data = download(out)
    peak = check_wav(data)
    master = api("analyze", file=out)
    require(master.get("silent") is False and isinstance(master.get("lufs"), (int, float)), "master analysis failed")
    require(master["truePeakDb"] <= -0.8, "master exceeded true-peak tolerance")
    for _, file, digest in tracks:
        require(hashlib.sha256(download(file)).hexdigest() == digest, "original stem modified by mixing")
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "docker-smoke.wav").write_bytes(data)
    manifest = {"project": project, "render": out, "sha256": hashlib.sha256(data).hexdigest(),
                "stems": [{"file": f, "sha256": h} for _, f, h in tracks],
                "lufs": master["lufs"], "truePeakDb": master["truePeakDb"], "samplePeak": peak}
    (artifacts / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    say("master rendered, downloaded and verified; original stems unchanged")


def verify_persistence(api, artifacts):
    manifest = json.loads((artifacts / "manifest.json").read_text(encoding="utf-8"))
    tree = api("treeState")
    require(tree.get("projectDir") == manifest["project"], "last project not restored automatically")
    data = download(manifest["render"])
    require(hashlib.sha256(data).hexdigest() == manifest["sha256"], "render changed or lost")
    check_wav(data)
    for stem in manifest["stems"]:
        require(hashlib.sha256(download(stem["file"])).hexdigest() == stem["sha256"], "stem changed or lost")
    api("analyze", file=manifest["render"])
    say("project, original stems and exact WAV survived container recreation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="verify persistence after recreation")
    parser.add_argument("--artifacts", type=Path, default=Path("docker-test-results"))
    args = parser.parse_args()
    ready()
    api = Api()
    check_web(api)
    check_mcp()
    if args.verify:
        verify_persistence(api, args.artifacts)
    else:
        create_mix(api, args.artifacts)


if __name__ == "__main__":
    main()
