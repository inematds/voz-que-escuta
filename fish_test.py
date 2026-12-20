"""Ensaios curtos com voz de biblioteca. Sem retries ou clonagem."""
import argparse
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import wave

VOICE = "1c8ce946e6c847e6a3b32a88cce2a1e4"
HOST = "https://api.fish.audio"
RATE = 24000
SAMPLE = "Você pode me interromper no meio da resposta. Troque o horário para terça-feira às três da tarde."


def wav_file(path, audio):
    with wave.open(str(path), "wb") as handle:
        handle.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        handle.writeframes(audio)


def tts(key, output):
    body = dict(text=SAMPLE, reference_id=VOICE, format="pcm", sample_rate=RATE)
    req = Request(HOST + "/v1/tts", json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {key}", "model": "s3-pro-free",
        "Content-Type": "application/json",
    })
    start = time.monotonic()
    with urlopen(req, timeout=25) as res:
        first = res.read(2)
        latency = round(1000 * (time.monotonic() - start), 1)
        audio = first + res.read(30 * RATE * 2)
    if not first or len(audio) % 2 or len(audio) > 30 * RATE * 2:
        raise ValueError("Resposta PCM inválida ou maior que 30 s")
    wav_file(output, audio)
    return {"primeiro_pcm_ms": latency, "audio_s": len(audio) / (RATE * 2)}


def saldo(key):
    req = Request(HOST + "/wallet/self/api-credit?check_free_credit=false",
                  headers={"Authorization": f"Bearer {key}"})
    with urlopen(req, timeout=15) as res:
        balance = json.load(res)
    return {key: value for key, value in balance.items()
            if key in {"credit", "available_credit", "package_credit"} and isinstance(value, (int, float, str))}


def duplex(key, source, output):
    from threading import Event, Thread
    import msgpack
    from websockets.sync.client import connect

    with wave.open(str(source), "rb") as handle:
        if (handle.getframerate(), handle.getnchannels(), handle.getsampwidth()) != (RATE, 1, 2):
            raise ValueError("Use WAV PCM 24 kHz, mono, 16 bits")
        if handle.getnframes() > RATE * 20:
            raise ValueError("Use uma amostra curta, de até 20 segundos")
        caller = handle.readframes(handle.getnframes())

    endpoint = "wss://api.fish.audio/v1/duplex/converse?model=live-3"
    started = time.monotonic()
    with connect(endpoint, additional_headers={"Authorization": f"Bearer {key}"},
                 open_timeout=10, close_timeout=2) as ws:
        def send(event):
            ws.send(msgpack.packb(event, use_bin_type=True))

        def receive(timeout):
            event = msgpack.unpackb(ws.recv(timeout=timeout), raw=False)
            if event["type"] == "error":
                raise ValueError(f"Fish Duplex: {event.get('code', 'erro de protocolo')}")
            return event

        send({"type": "session.start", "voice": {"reference_id": VOICE},
              "audio": {"encoding": "pcm_s16le", "sample_rate": RATE},
              "turns": {"eager": True, "backchannel": False, "interim": True}})
        ready = receive(8)
        if ready["type"] != "session.started" or ready.get("audio", {}).get("output_sample_rate") != RATE:
            raise ValueError("Fish não confirmou sessão PCM 24 kHz")

        speaking = Event()
        stopping = Event()
        second_start = None

        def feed():
            nonlocal second_start
            try:
                clock = time.monotonic()
                for i in range(325):
                    if stopping.is_set():
                        return
                    offset = i * 1920
                    if speaking.is_set() and second_start is None:
                        second_start = i + 12
                    if second_start is not None and i >= second_start:
                        offset = (i - second_start) * 1920
                    frame = caller[offset:offset + 1920].ljust(1920, b"\0")
                    send({"type": "audio", "data": frame})
                    time.sleep(max(0, clock + (i + 1) * 0.04 - time.monotonic()))
            except OSError:
                return
            except Exception as exc:
                from websockets.exceptions import ConnectionClosed
                if not isinstance(exc, ConnectionClosed):
                    raise

        thread = Thread(target=feed, daemon=True)
        thread.start()
        events = set()
        response_id = None
        response_start = None
        first = None
        audio = bytearray()
        deadline = time.monotonic() + 13
        try:
            while time.monotonic() < deadline:
                event = receive(max(0.05, deadline - time.monotonic()))
                name = event["type"]
                events.add(name)
                if name == "turn.committed" and response_id is None:
                    response_id = event["turn_id"]
                    response_start = time.monotonic()
                    send({"type": "reply.text", "reply_id": "ensaio-pt", "for": response_id,
                          "text": SAMPLE, "flush": True, "last": True})
                elif name == "audio" and response_start and any(event["data"]):
                    if first is None:
                        first = time.monotonic()
                        speaking.set()
                    audio.extend(event["data"])
                elif name in {"reply.done", "reply.interrupted"}:
                    break
        except TimeoutError:
            pass
        finally:
            stopping.set()
            ws.close()
            thread.join(timeout=1)

        if audio:
            wav_file(output, audio)
        return {"eventos": sorted(events), "sessao_s": round(time.monotonic() - started, 2),
                "primeiro_pcm_ms": round(1000 * (first - response_start), 1) if first else None,
                "audio_s": len(audio) / (2 * RATE)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modo", choices=("tts", "duplex", "saldo"))
    parser.add_argument("--entrada", type=Path)
    parser.add_argument("--saida", type=Path)
    args = parser.parse_args()
    if args.modo == "duplex" and not args.entrada:
        parser.error("duplex exige --entrada")
    if args.modo != "saldo" and not args.saida:
        parser.error("informe --saida")
    if args.saida and args.saida.exists():
        parser.error("a saída já existe")
    key = os.environ.get("FISH_AUDIO_API_KEY")
    if not key:
        parser.error("defina FISH_AUDIO_API_KEY no ambiente")
    try:
        if args.modo == "saldo":
            result = saldo(key)
        elif args.modo == "tts":
            result = tts(key, args.saida)
        else:
            result = duplex(key, args.entrada, args.saida)
    except HTTPError as exc:
        parser.exit(1, f"Fish HTTP {exc.code}\n")
    except (ImportError, ValueError, OSError) as exc:
        parser.exit(1, f"Fish: {exc}\n")
    print(json.dumps(result, ensure_ascii=False))
    return 1 if args.modo == "duplex" and not result["audio_s"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
