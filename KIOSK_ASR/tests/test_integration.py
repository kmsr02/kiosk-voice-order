import json
import os
from pathlib import Path
import subprocess
import uuid

import pytest

from kiosk_asr.clerk import ApiError, ServerAPI


@pytest.mark.skipif(not os.getenv("AI_CLERK_DIR"), reason="Set AI_CLERK_DIR to run real local HTTP integration")
def test_real_clerk_text_contract():
    process = subprocess.Popen(["node", str(Path(__file__).with_name("mock_clerk.mjs")), os.environ["AI_CLERK_DIR"]],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        port = json.loads(process.stdout.readline())["port"]
        api = ServerAPI(f"http://127.0.0.1:{port}", "test", "integration-test-token")
        reply = api.call("/v1/sessions", {"requestId": str(uuid.uuid4())})
        path = "/v1/sessions/" + reply["sessionId"]
        body = {"requestId": str(uuid.uuid4()), "questionId": reply["question"]["id"], "text": "포장"}
        with pytest.raises(ApiError, match="playback_required"):
            api.call(path + "/turns", body)
        api.call(path + "/playback", {"questionId": body["questionId"], "status": "played"})
        first = api.call(path + "/turns", body)
        duplicate = api.call(path + "/turns", body)
        assert first["state"]["phase"] == "category"
        assert duplicate["state"]["revision"] == first["state"]["revision"]
        assert first["question"]["id"] == duplicate["question"]["id"]
        api.call(path + "/reset", {})
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)
