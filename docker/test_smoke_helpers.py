"""Local tests of the smoke harness; these do NOT validate the real DAW."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import smoke_test as smoke


class SmokeHelperTests(unittest.TestCase):
    def test_tone_is_deterministic_pcm_and_non_silent(self):
        a = smoke.make_tone(110, 0.2, seconds=1)
        self.assertEqual(a, smoke.make_tone(110, 0.2, seconds=1))
        self.assertNotEqual(a, smoke.make_tone(440, 0.2, seconds=1))
        self.assertAlmostEqual(smoke.check_wav(a), 0.2, places=3)

    def test_reject_silent_wav(self):
        with self.assertRaisesRegex(RuntimeError, "silent"):
            smoke.check_wav(smoke.make_tone(110, 0, seconds=1))

    def test_reject_wrong_format(self):
        with self.assertRaisesRegex(RuntimeError, "sample rate"):
            smoke.check_wav(smoke.make_tone(110, 0.2, seconds=1, rate=44100))

    def test_api_uses_token_and_origin(self):
        with patch.object(smoke, "inside", return_value="secret-test-token\n"), \
             patch.object(smoke, "request", return_value=b'{"ok":true}') as req:
            api = smoke.Api()
            self.assertTrue(api("ping")["ok"])
            args = req.call_args.args
            self.assertEqual(args[0], "/command")
            self.assertEqual(json.loads(args[1]), {"op": "ping"})
            self.assertEqual(args[2]["Authorization"], "Bearer secret-test-token")
            self.assertEqual(args[2]["Origin"], smoke.BASE)

    def test_api_rejects_failed_command(self):
        with patch.object(smoke, "inside", return_value="token"), \
             patch.object(smoke, "request", return_value=b'{"ok":false,"error":"failure"}'):
            with self.assertRaisesRegex(RuntimeError, "failure"):
                smoke.Api()("ping")

    def test_upload_encodes_filename(self):
        with patch.object(smoke, "inside", return_value="token"), \
             patch.object(smoke, "request", return_value=b'{"ok":true,"bytes":3,"file":"/test.wav"}') as req:
            self.assertEqual(smoke.Api().upload("my file.wav", b"abc"), "/test.wav")
            self.assertEqual(req.call_args.args[0], "/upload?name=my+file.wav")
            self.assertEqual(req.call_args.args[2]["Content-Type"], "application/octet-stream")

    def test_mcp_handshake_and_ping(self):
        messages = [
            {"id": 1, "result": {"serverInfo": {"name": "unidaw"}}},
            {"id": 2, "result": {"tools": [{"name": "unidaw_start"}, {"name": "unidaw_command"}]}},
            {"id": 3, "result": {"isError": False, "content": [{"text": '{"ok":true}'}]}},
        ]
        with patch.object(smoke, "inside", return_value="\n".join(map(json.dumps, messages))) as call:
            smoke.check_mcp()
            self.assertEqual(call.call_args.args, ("python3", "/opt/unidaw/unidaw_mcp.py"))
            sent = [json.loads(line) for line in call.call_args.kwargs["input_text"].splitlines()]
            self.assertEqual(sent[-1]["params"]["arguments"]["op"], "ping")

    def test_persistence_requires_same_project_and_exact_bytes(self):
        import hashlib
        data = smoke.make_tone(110, 0.2, seconds=1)
        digest = hashlib.sha256(data).hexdigest()
        project = smoke.PROJECTS + "/synthetic-test"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            manifest = {"project": project, "render": project + "/out.wav", "sha256": digest,
                        "stems": [{"file": project + "/in.wav", "sha256": digest}]}
            (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            def api(op, **params):
                return {"ok": True, "projectDir": project}
            with patch.object(smoke, "download", return_value=data):
                smoke.verify_persistence(api, path)
            with patch.object(smoke, "download", return_value=b"changed"):
                with self.assertRaisesRegex(RuntimeError, "changed or lost"):
                    smoke.verify_persistence(api, path)


if __name__ == "__main__":
    unittest.main()
