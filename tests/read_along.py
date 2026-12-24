"""Pace an existing speech fixture through the mic channel. No capture or delivery."""

import secrets
import struct
import time

from bank_speech import ROOT, Client, question, transcribe, waveform

from scripts.questions import BANK


def main():
    client = Client()
    assert not client.request("health")["busy"]
    client.start("reading-" + secrets.token_hex(8))
    try:
        until = time.monotonic() + 20
        while not any(row["text"].startswith("Listening") for row in client.audio(b"")):
            assert time.monotonic() < until, "No recognizer"
            time.sleep(0.1)
        prompt = BANK[0]
        rows = transcribe(client, prompt)
        q = str(question(rows, prompt)["at"])
        # A second existing prompt is test input only. Its audio is played as
        # source 1 here, outside all guided, recorded and uploadable sessions.
        phrase = BANK[14]
        assert (ROOT / "mock/audio/short/015.mp3").exists()
        client.answer(q, phrase["question"], "ready")
        client.request(
            "presence",
            {"role": "codex", "client": secrets.token_hex(8), "online": True},
        )
        pcm = bytes(19200) + waveform(phrase) + bytes(96000)
        start = time.monotonic()
        interim = final = 0
        for i in range(0, len(pcm), 3200):
            chunk = pcm[i : i + 3200]
            rows.extend(client.audio(struct.pack("<BI", 1, len(chunk)) + chunk))
            ctx = client.request("context")
            assert "partial" not in ctx
            view = ctx.get("display", {})
            if view.get("question") == q:
                if view["partial_words"] and not any(
                    row["role"] == "YOU" for row in rows
                ):
                    interim = max(interim, view["partial_words"])
                final = max(final, view["spoken_words"])
            if final >= 5:
                # The display can commit the caption after the last audio reply
                # and before this context read. Consume that same event from the
                # current cursor before checking for exactly one final caption.
                rows.extend(client.audio(b""))
                break
            time.sleep(max(0, start + (i + len(chunk)) / 32000 - time.monotonic()))
        assert interim >= 1 and final >= 5, (interim, final)
        assert len([e for e in rows if e["role"] == "YOU"]) == 1
        history = client.request("problem")
        assert len(history["turns"]) == 3
        response = client.request("reset", {"number": 1})
        assert response["problem"]["number"] == 2
        assert not client.request("problem")["turns"]
        print(
            f"Live mic channel · {interim} interim and {final} confirmed words · one final caption · reset passed"
        )
    finally:
        assert client.stop()["exit"] == 0


if __name__ == "__main__":
    main()
