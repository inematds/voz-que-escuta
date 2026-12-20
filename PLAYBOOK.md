# Como construir uma voz que aceita interrupções

Você vai montar uma bancada Linux que corta uma resposta em andamento quando detecta sua fala. Com microfone e motores instalados, o mesmo controle funciona ao vivo.

```text
arecord ou WAV → quadro de 20 ms → energia RMS → três quadros altos
                           ↑                           ↓
             captura continua                 cancelar grupo anterior
                                                       ↓
      pausa de 400 ms ou limite → WAV → Whisper → eco ou Claude
                                                       ↓
          alto-falante ou leitor PCM ← Chatterbox por trecho

Bancada padrão após a pausa → texto fixo → tom sintético → leitor PCM
```

## Antes de começar

Use uma cópia local deste repositório. Comece na raiz. A reprodução offline usa Python 3.11+ com NumPy já instalado. Ambiente testado em 20/12/2026 com Linux aarch64, Python 3.12.3 e NumPy 2.4.3. A bancada sintética consumiu R$ 0 em serviços externos. Energia e equipamento ficam fora da conta.

PCM é o áudio em amostras numéricas. WAV é o arquivo que as contém. RMS é a raiz da média dos quadrados das amostras. Aqui, dividimos o resultado por 32768 para comparar volumes numa escala de zero a um.

## Árvore da reprodução

```text
pasta temporária/
  requirements.txt   dependência do detector
  audio.py           quadros, detector e leitor instrumentado
  processos.py       prazos, encerramento e adaptadores de voz e texto
  voz.py             comandos e controle dos turnos
  test_voz.py        testes isolados e integração com programas substitutos
  entrada.wav        sinal local de teste
  rodada.json        relatório da execução
```

Os passos copiam os arquivos completos. Os trechos indicam onde adaptar o código. Execute os blocos na mesma sessão Bash.

## 1. 🧠 Prepare uma pasta vazia

```bash
origem="$PWD"
destino=$(mktemp -d)
cd "$destino"
cp "$origem/requirements.txt" .
cat requirements.txt
python3 -c "import sys,numpy; assert sys.version_info >= (3,11); print(numpy.__version__)"
```

Confira a única linha de [requirements.txt](requirements.txt), `numpy>=1.24`, e a versão instalada. Nesta máquina apareceu `2.4.3`.

## 2. ⚙️ Construa uma entrada repetível

Copie [audio.py](audio.py). A linha `self.pre = deque(maxlen=13)` guarda dez quadros anteriores e os três que confirmam a interrupção. Esse histórico curto preserva o começo das palavras.

```bash
cp "$origem/audio.py" .
python3 -c "from audio import *; salvar('entrada.wav', ZERO*12 + tom(.32) + ZERO*20); print(len(ZERO))"
```

Confira `640` bytes por quadro. O arquivo contém silêncio, tom e pausa.

## 3. ⚙️ Isole os processos e conecte os turnos

Copie [processos.py](processos.py) e [voz.py](voz.py). Com `start_new_session=True`, cada comando ganha um grupo próprio. A chamada `self.tarefa.cancel()` cancela o turno inteiro, inclusive a síntese dos próximos trechos. O programa envia TERM ao grupo e usa KILL se necessário. A captura continua em paralelo.

```bash
cp "$origem/processos.py" "$origem/voz.py" .
python3 voz.py escolher
python3 voz.py bancada --wav entrada.wav > rodada.json
python3 -c "import json; r=json.load(open('rodada.json')); assert r['corte_ms'] >= r['deteccao_ms'] and r['resposta_ms'] >= r['fechamento_ms']; print(r['acustica'])"
```

Confira quatro caminhos na tabela e `não medida` na última linha. O leitor em outro processo informa quando lê o primeiro bloco. Ele consome o WAV em tempo de áudio sem emitir som.

## 4. 🤖 Confira a implementação com substitutos

Copie [test_voz.py](test_voz.py). O teste `test_live_falso` espera o início da reprodução antes de injetar a fala. O teste `test_contrato_com_scripts_falsos` verifica os arquivos que os scripts locais trocam.

```bash
cp "$origem/test_voz.py" .
python3 -m unittest -v
python3 voz.py bancada
python3 voz.py live --help
python3 voz.py bancada --help
```

Confira 13 testes, `OK`, um relatório com `"motores": "simulados"` e as opções dos dois comandos.

Prompt para reconstruir a integração com Codex ou Claude Code em uma cópia de trabalho.

> Leia audio.py, processos.py e test_voz.py. Implemente voz.py em Python 3.11 com asyncio. Compartilhe o detector e o cancelamento entre live e bancada. Capture enquanto reproduz. Ao confirmar fala, interrompa todo o grupo anterior e descarte trechos pendentes. Meça a saída do processo e a primeira leitura PCM com relógio monotônico. Use apenas os substitutos dos testes. Rode python3 -m unittest -v sem rede, modelos ou GPU.

## Voz real opcional

A bancada do passo 1 foi executada em 20/12/2026 com os motores locais. Veja [o relatório](medicao-real.json). O modo ao vivo do passo 2 requer microfone e ficou sem medição acústica. Use apenas instalações já preparadas. O programa aponta para `~/projetos/inemavox`, `~/miniconda3/envs/chatterbox/bin/python3` e `~/.cache/whisper/large-v3.pt`. Ajuste com `--inemavox`, `--python-vox` e `--whisper`. O modo offline do Hugging Face fica ativo. Use a fila da máquina compartilhada em cada etapa pesada. O script `fila-vaga` pertence ao projeto wifi. Em máquina própria sem essa fila, omita `--fila-gpu` e o caminho seguinte.

1. 🧠 Substitua o tom por uma gravação de fala autorizada chamada `fala.wav`. Com a GPU autorizada, rode `python3 voz.py bancada --real --wav fala.wav --fila-gpu ~/projetos/wifi/scripts/fila-vaga`. Confira `"motores": "inemavox"`. O som de fundo continua simulado.
2. 🧠 Rode `arecord -l`. Com uma entrada disponível e fones, execute `python3 voz.py live --fila-gpu ~/projetos/wifi/scripts/fila-vaga`. Interrompa a saudação e confira se o eco repete a correção. Use `--dispositivo plughw:1,0` apenas se corresponder à sua placa. Para trocar a saída, use `--player ffplay`.
3. 🤖 Para responder ao texto, acrescente `--agente claude` ao comando anterior. Exige Claude Code autenticado pela assinatura. A transcrição sai da máquina. O comando recebe texto pela entrada padrão, com ferramentas desativadas. Confira a resposta no terminal.

## Agendamento e monitoramento

Execute sob demanda em primeiro plano. Nenhum timer ou cron abre o microfone. A bancada escreve JSON na saída padrão e erros na saída de diagnóstico. O live imprime respostas e cortes. Proteja esses registros. Os WAVs de trabalho ficam em pastas temporárias. O arquivo de entrada e o relatório redirecionado continuam com você.

Ctrl+C interrompe a sessão. O live dura até 600 segundos por padrão. Ajuste com `--duracao`. Cada reprodução tem teto de 120 segundos, o agente de 90 e o motor de 180. Com fila, o processo externo admite até 1110 segundos incluindo espera.

## Quando der errado

- Nesta máquina, `arecord -l` retornou `no soundcards found...`. Use a bancada ou uma máquina com entrada ALSA, o sistema de áudio do Linux.
- Se aparecer `Sem fala detectada`, confira a gravação. Reduza `--limiar` aos poucos para voz baixa. O padrão é 0,025.
- Para cortes causados pela própria resposta, use fones e aumente o limiar. O detector não identifica locutores.
- Ao chegar a `--limite` (15 segundos por padrão), o detector espera silêncio para rearmar. O histórico anterior pode acrescentar 200 ms ao arquivo.
- Se faltar um modelo, confira os caminhos da instalação existente. O kit não instala modelos.

## Próximos passos

Repita a bancada com a mesma frase em diferentes volumes. Compare os relatórios antes de alterar o limiar. Para reduzir o tempo de síntese por trecho, experimente uma largura menor em `partes` de [voz.py](voz.py). O teto atual é de 100 caracteres por trecho e 1200 por resposta. Cada trecho inicia outro processo.
