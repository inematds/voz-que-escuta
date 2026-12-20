"""PCM mono de 16 bits. Cada quadro corresponde a 20 ms."""
import sys
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np

RATE = 16000
MS = 20
N = RATE * MS // 1000
ZERO = bytes(2 * N)


def salvar(path, pcm):
    with wave.open(str(path), 'wb') as w:
        w.setparams((1, 2, RATE, 0, 'NONE', ''))
        w.writeframes(pcm)


def tom(segundos):
    t = np.arange(int(RATE * segundos)) / RATE
    return (8000 * np.sin(2 * np.pi * 440 * t)).astype('<i2').tobytes()


def rms(frame):
    x = np.frombuffer(frame, dtype='<i2').astype(float)
    return np.sqrt(np.mean(x * x)) / 32768


class Detector:
    def __init__(self, limiar=.025, limite=15):
        if not 0 < limiar <= 1 or not 1 <= limite <= 60:
            raise ValueError("Use limiar em (0, 1] e limite de 1 a 60 segundos")
        self.limiar = limiar
        self.maximo = limite * 1000 // MS
        self.pre = deque(maxlen=13)  # 200 ms anteriores + 3 quadros de ataque
        self.fala = []
        self.altos = self.baixos = 0
        self.bloqueado = False

    def passo(self, frame, agora):
        if len(frame) != len(ZERO):
            raise ValueError("Quadro incompleto")
        alto = rms(frame) >= self.limiar
        self.baixos = 0 if alto else self.baixos + 1
        if self.bloqueado:
            if self.baixos >= 20:
                self.bloqueado = False
            return
        if not self.fala:
            self.pre.append(frame)
            if alto and not self.altos:
                self.inicio = agora
            self.altos = self.altos + 1 if alto else 0
            if self.altos == 3:
                self.fala = list(self.pre)
                self.pre.clear()
                self.ultimo = agora
                self.contagem = self.altos
                self.altos = 0
                return 'inicio'
            return
        self.fala.append(frame)
        self.contagem += 1
        if alto:
            self.ultimo = agora
        if self.baixos >= 20 or self.contagem >= self.maximo:
            self.bloqueado = self.baixos < 20
            self.pcm = b''.join(self.fala)
            self.fala.clear()
            return 'limite' if self.bloqueado else 'fim'


def player(path, repetir):
    """Consome PCM em tempo de áudio, sem abrir dispositivo."""
    with wave.open(str(path)) as w:
        passo = max(1, w.getframerate() // 50)
        alvo = time.monotonic()
        primeiro = True
        while True:
            dados = w.readframes(passo)
            if not dados:
                if primeiro:
                    raise ValueError("WAV vazio")
                if not repetir:
                    return
                w.rewind()
                continue
            if primeiro:
                print(time.monotonic_ns(), flush=True)
                primeiro = False
            alvo += passo / w.getframerate()
            time.sleep(max(0, alvo - time.monotonic()))


if __name__ == '__main__':
    player(Path(sys.argv[1]), sys.argv[2] == 'loop')
