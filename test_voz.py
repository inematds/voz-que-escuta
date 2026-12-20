import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audio import Detector, ZERO, rms, salvar, tom
from processos import agente, executar, processo
from voz import partes

ALTO = tom(.02)
CLI = [sys.executable, str(Path(__file__).with_name('voz.py'))]


class Energia(unittest.TestCase):
    def test_rms_sem_overflow(self):
        self.assertEqual(rms(ZERO), 0)
        self.assertEqual(rms(b'\x00\x80' * 320), 1)

    def test_ruido_intermitente(self):
        d = Detector()
        for f in [ALTO, ALTO, ZERO] * 10:
            self.assertIsNone(d.passo(f, 1))

    def test_pre_e_fim(self):
        d = Detector()
        eventos = [d.passo(f, i) for i, f in enumerate(
            [ZERO] * 15 + [ALTO] * 4 + [ZERO] * 19 + [ALTO] + [ZERO] * 20)]
        self.assertEqual(list(filter(None, eventos)), ['inicio', 'fim'])
        self.assertEqual((d.inicio, d.ultimo), (15, 38))
        self.assertTrue(d.pcm.startswith(ZERO * 10 + ALTO))
        self.assertEqual(len(d.pcm), len(ZERO) * 54)

    def test_limite_exige_pausa_para_rearmar(self):
        d = Detector(limite=1)
        eventos = [d.passo(f, i) for i, f in enumerate(
            [ALTO] * 110 + [ZERO] * 20 + [ALTO] * 3)]
        self.assertEqual(list(filter(None, eventos)), ['inicio', 'limite', 'inicio'])
        self.assertEqual(len(d.pcm), 50 * len(ZERO))

    def test_chunks(self):
        texto = 'fala ' * 35 + 'x' * 140
        blocos = partes(texto)
        self.assertTrue(all(0 < len(b) <= 100 for b in blocos))
        self.assertEqual(''.join(blocos).replace(' ', ''), texto.replace(' ', ''))

    def test_config(self):
        for n in (0, -1, 2, float('nan')):
            with self.assertRaises(ValueError):
                Detector(n)


class Processos(unittest.IsolatedAsyncioTestCase):
    async def test_timeout(self):
        with self.assertRaises(TimeoutError):
            async with processo([sys.executable, '-c', 'import time;time.sleep(5)'], .08) as p:
                await p.wait()
        self.assertIsNotNone(p.returncode)

    async def test_erro(self):
        with self.assertRaises(RuntimeError):
            await executar(['false'], 1)

    async def test_assinatura_falsa(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd = Path(tmp) / 'claude'
            cmd.write_text('#!/bin/sh\ntest "$1" = -p || exit 1\n/bin/cat\n')
            cmd.chmod(0o700)
            with patch.dict(os.environ, PATH=tmp):
                self.assertEqual(await agente('olá', tmp), 'olá')


class Bancada(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        self.wav = self.p / 'voz.wav'
        salvar(self.wav, ALTO * 6)

    def chamar(self, *args):
        return subprocess.run([*CLI, *args], timeout=12, capture_output=True,
                              text=True, cwd=self.p)

    def test_sem_fala(self):
        salvar(self.wav, ZERO * 2)
        r = self.chamar('bancada', '--wav', self.wav)
        self.assertEqual(r.returncode, 1)
        self.assertIn('Sem fala', r.stderr)

    def test_exige_wav(self):
        self.assertEqual(self.chamar('bancada', '--real').returncode, 2)

    def motores(self):
        (self.p / 'whisper_gpu_worker.py').write_text("""
import os, sys, json, wave
assert os.environ['HF_HUB_OFFLINE'] == '1'
def arg(k): return sys.argv[sys.argv.index(k)+1]
with wave.open(arg('--audio')) as w:
    assert w.getframerate() == 16000
with open(arg('--output-json'), 'w') as f:
    json.dump({'segments':[{'text':'teste ' * 25}]}, f)
""")
        (self.p / 'tts_direct.py').write_text("""
import sys, shutil, pathlib
assert 'chatterbox' in sys.argv
p = pathlib.Path(sys.argv[sys.argv.index('--outdir')+1])
p.mkdir()
shutil.copy('voz.wav', p/'generated.wav')
with open('log', 'a') as f: print(p, file=f)
""")
        return ['--inemavox', self.p, '--python-vox', sys.executable,
                '--whisper', self.wav]

    def test_contrato_com_scripts_falsos(self):
        r = self.chamar('bancada', '--real', '--wav', self.wav, *self.motores())
        self.assertEqual(r.returncode, 0, r.stderr)
        dados = json.loads(r.stdout)
        self.assertGreater(dados['corte_ms'], dados['deteccao_ms'])
        self.assertGreater(dados['resposta_ms'], dados['fechamento_ms'])
        self.assertEqual(dados['acustica'], 'não medida')
        pastas = (self.p / 'log').read_text().splitlines()
        self.assertEqual(len(pastas), 2)
        self.assertFalse(any(Path(p).exists() for p in pastas))

    def test_live_falso(self):
        for nome, codigo in {
            'arecord': """
import sys,time,wave,pathlib
out=sys.stdout.buffer
out.write(bytes(640)); out.flush()
while not pathlib.Path('tocando').exists(): time.sleep(.01)
with wave.open('voz.wav') as w: out.write(w.readframes(1920))
out.write(bytes(640*20)); out.flush()
time.sleep(10)
""",
            'aplay': """
import pathlib,time
with open('tocando','a') as f: print('play',file=f)
time.sleep(10)
"""
        }.items():
            cmd = self.p / nome
            cmd.write_text('#!' + sys.executable + '\n' + codigo)
            cmd.chmod(0o700)
        with patch.dict(os.environ, PATH=str(self.p)):
            r = self.chamar('live', '--duracao', '2', *self.motores())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Tarefa encerrada', r.stdout)
        self.assertEqual((self.p / 'tocando').read_text().splitlines(), ['play', 'play'])
        self.assertEqual(len((self.p / 'log').read_text().splitlines()), 2)
