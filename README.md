# kscreeber

**ver.2026.11.29.01.00**

## O que é o kscreeber

kscreeber é um aplicativo para Windows de **transcrição de áudio em tempo real
com modelos de inteligência artificial locais**. Você pressiona um **atalho
global** (padrão: `F8`, configurável), fala, solta a tecla e o texto transcrito
aparece em uma das três saídas:

1. **Nota Markdown** — grava um arquivo `.md` em `transcriptions/notes/`;
2. **Copiar texto** — envia o resultado para a área de transferência;
3. **Copiar e colar automático** — copia e cola o texto com `Ctrl+V` na caixa
   de texto que estiver ativa.

O áudio **não é enviado para a internet**: todo o reconhecimento acontece na
sua máquina. A única comunicação com a rede é eventualmente baixar os pesos de
um modelo escolhido, uma vez, quando eles ainda não estão no cache. O app fica
na bandeja do sistema com o logo do projeto e um indicador de estado
(ocioso/gravando/processando).

Dois motores estão disponíveis:

- **Whisper** (`faster-whisper` / `ctranslate2`) — melhor precisão, ideal com
  NVIDIA/CUDA, mas também funciona em CPU;
- **Parakeet** (`transcribe.cpp` + GGUF) — funciona em CPU comum, sem exigir
  CUDA nem instruções SSE4.1, indicado para computadores antigos.

## Primeiro uso — não há instalador

O projeto é **portátil**: não existe instalador, não pede administrador e não
escreve fora da pasta do aplicativo (exceto a opção opcional de iniciar com o
Windows). O primeiro uso deve ser feito pelo arquivo `.bat`:

1. Extraia o pacote limpo em uma pasta qualquer (ex.: `Documentos\kscreeber`).
2. Dê duplo clique em **`Instalar_e_Iniciar.bat`**. Abre-se um terminal, que
   cria o ambiente virtual (`venv/`), instala as dependências e cria os atalhos
   com o ícone do projeto.
3. É necessário ter **Python 3.10, 3.11 ou 3.12 de 64 bits** instalado e
   acesso à internet nessa primeira vez para baixar os pacotes. O script
   nunca usa `py -3` (que poderia escolher uma versão incompatível, como 3.15).
4. Na primeira execução do app, o modelo primário (Parakeet 110M, o mais leve)
   é baixado com uma janela de progresso animada; ao terminar, o botão **OK**
   fica disponível e a janela se fecha sozinha após 2 minutos se você não
   clicar. Nessa primeira vez o botão **Cancelar download** fica desabilitado:
   é obrigatório baixar o modelo básico para usar o aplicativo.
5. Depois disso, no dia a dia, use o atalho **`kscreeber - Iniciar.lnk`** ou
   **`Iniciar_kscreeber.vbs`** (sem console). Se o `venv/` já existir, o `.vbs`
   pode ser usado diretamente, sem passar pelo `.bat`.

O arquivo `config.json` é criado automaticamente na primeira execução com as
suas preferências. Se quiser voltar aos padrões, apague-o e reinicie o app:
ele será recriado sem nenhum modelo marcado como instalado.

## Requisitos

Comuns a todos os modelos:

- **Sistema:** Windows 10 64 bits (build 1809+) ou Windows 11.
- **Processador:** x86-64.
- **Memória:** ver a tabela abaixo; 8 GB ou mais são recomendados.
- **Disco:** o pacote limpo não traz modelos. Reserve espaço para o modelo
  escolhido (ver tabela) mais ~1 GB para o ambiente Python.
- **Microfone:** dispositivo de entrada padrão do Windows, 16 kHz/mono,
  com bom ganho e sem ruído de fundo — isso importa mais que qualquer hardware.
- **Python:** 3.10, 3.11 ou 3.12 (validado em 3.12), necessário apenas para a
  primeira instalação feita pelo `.bat`. 3.13+ não tem wheels compatíveis e
  são recusados pelo script.

### Requisitos por modelo

| Motor / opção | Download aproximado | RAM mínima | CPU / GPU | Quando escolher |
| --- | --- | --- | --- | --- |
| Whisper **Rápido** (`small`, greedy) | ~464 MB | 4 GB | Exige SSE4.1; CPU ou CUDA | PC modesto, resposta mais rápida |
| Whisper **Balanceado** (`large-v3-turbo`) | ~1,6 GB | 8 GB | SSE4.1; CUDA com 6 GB de VRAM recomendado | Bom equilíbrio entre precisão e velocidade |
| Whisper **Máxima precisão** (`large-v3`) | ~3,1 GB | 8–12 GB | SSE4.1; CUDA com 8 GB de VRAM recomendado | Melhor transcrição, máquina mais potente |
| Parakeet **Ultra Q8** (português, 25 idiomas) | ~740 MB | 4–6 GB | CPU comum (sem SSE4.1), Vulkan opcional | Melhor precisão do Parakeet |
| Parakeet **Ultra Q4 leve** | ~486 MB | 4 GB | CPU comum (sem SSE4.1), Vulkan opcional | Menos RAM, PC antigo |
| Parakeet **TDT v3 Q8** (25 idiomas) | ~740 MB | 4–6 GB | CPU comum (sem SSE4.1), Vulkan opcional | Alternativa ao Ultra |
| Parakeet **110M Q8** | ~135 MB | 2–4 GB | CPU comum (sem SSE4.1) | **Padrão / primário**: obrigatório na primeira execução, somente inglês |

Notas:

- Whisper/ctranslate2 exige no mínimo **SSE4.1**. Core 2 Quad Q6600 (2007)
  não tem; Q8xxx/Q9xxx (2008) já têm. Nesses PCs antigos, use Parakeet.
- Parakeet/transcribe.cpp escolhe um kernel CPU genérico quando não há
  SSE4.1; também aceita `auto`, `cpu`, `vulkan` ou `cuda` em
  `parakeet_backend`.
- Intel/AMD não aceleram o Whisper via CUDA. Com NVIDIA, o app usa
  `device="cuda"` / `compute_type="float16"` e registra cada tentativa de
  fallback em `kscreeber.log`.

## Como usar

- **Atalho global:** configurável na aba *Geral* — tecla única ou combinação,
  como `Alt+V` ou `Ctrl+Shift+Espaço`. Enquanto a janela de configurações está
  aberta, o atalho global fica pausado e a captura usa um listener próprio.
- **Modos no tray:** *Modo 1* (apertar/apertar → nota `.md`), *Modo 2*
  (segurar/soltar → copiar) e *Modo 3* (segurar/soltar → copiar e colar).
- **Pausar/Retomar:** item do tray; também re-sincroniza teclas "presas" depois
  de suspensão ou bloqueio de tela (watchdog automático do atalho).
- **Abrir Pasta de Notas:** abre `transcriptions/notes/` no Explorer.
- **A janela única de configurações** tem quatro abas:

| Aba | Conteúdo |
| --- | --- |
| **Geral** | captura do atalho, **Durante uma transcrição** (enfileirar ou bloquear — padrão: bloquear), **Apagar em** → dias → *Aplicar* / *Limpar agora*, *Iniciar com o Windows* |
| **Motor / Modelo** | opções Whisper e Parakeet com tamanho do download e selo `Instalado ✓` / `Não baixado`; *Limpar modelo selecionado...* (desabilitado para o modelo primário) |
| **Acesso ao Modelo** | Automático / Offline / Online |
| **Ajuda / Sobre** | este README, em texto somente leitura com rolagem |

### Cancelar um download e modelo primário

A janela de download usa uma barra em loop (não mostra porcentagem), então
depois da primeira execução ela traz o botão **Cancelar download**. Isso permite
desistir rapidamente de um modelo pesado escolhido por engano. Ao cancelar:

- a transferência é interrompida;
- os resíduos do cache (arquivos `.incomplete` e pastas temporárias) são
  removidos — um modelo já instalado que estava apenas sendo atualizado
  continua intacto;
- a seleção volta automaticamente para o último modelo que funcionou (ou para
  o modelo primário, se ainda não havia nenhum), inclusive nos radiobuttons da
  aba *Motor / Modelo*.

O **modelo primário** é o Parakeet 110M, baixado obrigatoriamente na primeira
execução. Ele **não pode ser limpo nem removido**: o botão *Limpar modelo
selecionado...* fica desabilitado quando ele está selecionado. Ele pode ser
atualizado normalmente.

### Se você apertar o atalho durante uma transcrição

A aba *Geral* tem o bloco **Durante uma transcrição** com duas opções:

| Opção | O que acontece |
| --- | --- |
| **Gravar outra mensagem e transcrever em segundo plano** | A gravação nova começa imediatamente; a transcrição dela espera a anterior terminar. |
| **Bloquear uma segunda gravação/transcrição enquanto uma transcrição estiver ativa ou processando** (padrão) | Impede nova gravação/transcrição durante a transcrição em andamento; o app emite dois beeps e mostra aviso no ícone da bandeja e no tooltip. |

Na primeira opção, a saída sempre respeita a ordem das gravações: a
transcrição **primária** é entregue antes da **secundária**, mesmo que a
segunda tenha terminado de processar primeiro. No *Modo 3*, o `Ctrl+V` da
primeira gravação também acontece antes do da segunda. A preferência fica em
`config.json` como `busy_hotkey_action` (`queue` ou `block`); o padrão é
`block`.

## Histórico e limpeza

As transcrições **imediatas** — Modo 2 (*Copiar Texto*) e Modo 3 (*Copiar e
Colar Auto*) — **acrescentam uma linha** em
`transcriptions/notes/00_historico_geral.txt`, no formato
`[AAAA-MM-DD HH:MM:SS] [Modo N] texto`. É uma lista sequencial do que foi
entregue para uso imediato, não apenas da última gravação.

O **Modo 1** (*Nota Markdown*) vira um arquivo `.md` separado dentro de
`notes/` e **não** é gravado no histórico geral. Assim,
`00_historico_geral.txt` não é sobrecarregado pelas transcrições que já têm
destino próprio como notas. Por causa do prefixo `00_`, o arquivo aparece
primeiro na pasta de notas.

Na aba *Geral*, o bloco segue esta ordem: **Apagar em** → número de dias →
texto *dias* → botões **Aplicar** e **Limpar agora** → aviso de que **0 dias
nunca apaga** o histórico automaticamente.

- De `1` a `30` dias: a verificação é feita **apenas na inicialização do app
  seguinte a um reinício do computador** (detectado pelo contador de boot do
  Windows). Reiniciar o app dentro da mesma sessão não dispara limpeza.
- `0` dias: o histórico nunca é apagado por tempo.
- **Limpar agora:** zera o arquivo imediatamente, sem apagar as notas `.md` nem
  mexer na área de transferência.
- O histórico antigo (`transcriptions/kscreeber_history.txt`) é removido
  automaticamente na primeira execução desta versão.
- O estado interno da limpeza por tempo fica em `.kscreeber/cleanup_state.json`,
  em uma pasta reservada do aplicativo. O arquivo antigo
  (`.kscreeber_cleanup.json`) é movido automaticamente para lá e remove a
  necessidade de excluir arquivos de sistema ao compartilhar `notes/`.

## Modelos e acesso à rede

A seleção é única: só o modelo marcado é carregado e, se faltar, só ele é
baixado. Trocar de modelo descarta o anterior da memória; os demais caches
permanecem em disco, mas não são usados sem escolha explícita.

- **Offline (padrão):** depois que o modelo está em cache, o app não acessa a
  internet. Se você trocar para um modelo ainda não baixado, essa escolha
  explícita libera **um único download**; ao concluir, a preferência continua
  Offline e o app volta a funcionar somente com arquivos locais.
- **Automático:** usa o cache quando existe e baixa o modelo escolhido se ele
  faltar.
- **Online:** permite consultar/baixar do Hugging Face a qualquer momento.

Nenhuma opção envia áudio para a internet. A janela de download mostra barra
indeterminada e termina com 100% e botão **OK** habilitado.
**Limpar modelo selecionado...** apaga somente o cache do modelo marcado, com
confirmação; notas e histórico não são afetados.

## Ícones e atalhos

O Windows não permite colocar um ícone personalizado diretamente em arquivos
`.bat` ou `.vbs`. Por isso o pacote traz `visual/kscreeber.ico` — convertido de
`visual/icone.svg` com fundo transparente e vários tamanhos — e o script
`Criar_Atalhos.vbs`, executado automaticamente pelo `Instalar_e_Iniciar.bat`.
Ele cria, na própria pasta do app:

- `kscreeber - Instalar.lnk` → primeira instalação/primeiro uso;
- `kscreeber - Iniciar.lnk` → uso diário, sem terminal.

Ambos exibem o ícone principal do kscreeber no Explorer. A bandeja usa os
ícones 3D de canto de tela: azul (ocioso), vermelho (gravando) e amarelo
(processando). A janela de configurações usa `visual/window_icon.png` (de
`visual/System Icon Window.svg`) como ícone da janela e mostra
`visual/banner.png` na nova dimensão acima das abas. Todos os ativos gerados
e os SVGs usados como fonte, inclusive o backup `visual/visual.svg`, ficam
dentro de `visual/`.

## Diagnóstico

```powershell
venv\Scripts\python.exe diagnostico.py
venv\Scripts\python.exe diagnostico.py --download-whisper --download-parakeet
.\venv\Scripts\python.exe selftest.py
```

Use `python.exe`, não `pythonw.exe`. `diagnostico.py` grava `diagnostico.txt`
ao lado do script e, por padrão, não baixa modelos. Se parar em "Antes de
importar ctranslate2", a CPU não tem SSE4.1 — use Parakeet. `selftest.py`
verifica DLLs CUDA, GPU (`nvidia-smi`) e microfone em 16 kHz/mono.

## Ajustes finos (Whisper)

Em `config.json`:

- `initial_prompt`: exemplos em português com pontuação correta;
- `condition_on_previous_text: true`: mantém contexto entre segmentos;
- `beam_size`: `5` é o padrão; `8` ganha precisão com mais tempo;
- `vad_filter: true`: remove silêncios, mas pode cortar pausas curtas;
- `language: "pt"` fixo; use `"auto"` para detectar o idioma.

## Licença

O código do kscreeber é **MIT** (arquivo `LICENSE`): uso livre, inclusive
comercial, com menção de origem a **Fmac31081991**. Os modelos baixáveis **não** são
redistribuídos e mantêm suas licenças: MIT (Whisper) e **CC BY 4.0** (GGUFs
Parakeet, com créditos a handy-computer, moondream e NVIDIA). Detalhes e avisos
completos em `THIRD_PARTY_LICENSES.md`.

## Estrutura

```text
kscreeber/
  main.py                   - bandeja, watchdog, maquina dos 3 modos e fila de transcricoes
  ui_settings_app.py        - janela unica de configuracoes (4 abas)
  ui_settings.py            - dialogo de atalho legado (scripts/testes)
  ui_progress.py            - barra indeterminada + botao OK ao concluir
  ui_confirm.py             - confirmacao para limpar modelos
  ui_help.py                - visualizador de texto somente leitura
  windows_startup.py        - registro HKCU\...\Run (auto-start)
  recorder.py               - WAV 16 kHz / mono
  transcriber.py            - faster-whisper + DLLs CUDA + fallback em cascata
  parakeet_transcriber.py   - Parakeet via transcribe.cpp / GGUF
  diagnostico.py            - relatorio de compatibilidade para PC antigo
  selftest.py               - teste rapido de GPU CUDA e microfone
  hotkeys.py                - normalizacao/comparacao de atalhos
  config.example.json       - configuracao neutra (sem modelos instalados)
  config.json               - criado na primeira execucao (preferencias locais)
  .gitignore                - lista pastas e arquivos gerados localmente
  LICENSE                   - MIT do codigo do kscreeber
  THIRD_PARTY_LICENSES.md   - licenças/attribuicao dos modelos baixaveis
  requirements.txt          - dependencias completas (com CUDA)
  requirements_antigo.txt   - dependencias sem DLLs CUDA (use no .bat)
  visual/
    banner.png              - faixa do logotipo na nova dimensao (acima das abas)
    window_icon.png         - icone da janela de configuracoes (fundo transparente)
    kscreeber.ico           - icone principal dos atalhos .lnk (varios tamanhos, RGBA)
    tray_idle.png           - icone 3D da bandeja: ocioso (azul)
    tray_recording.png      - icone 3D da bandeja: gravando (vermelho)
    tray_processing.png     - icone 3D da bandeja: processando (amarelo)
    banner.svg              - arte-fonte do banner
    icone.svg               - arte-fonte do icone principal (atalhos)
    System Icon Window.svg  - arte-fonte do icone da janela
    System Tray Icon Standby.svg    - arte-fonte do icone ocioso
    System Tray Icon Record.svg     - arte-fonte do icone gravando
    System Tray Icon Transcribe.svg - arte-fonte do icone processando
    visual.svg              - backup com todos os ativos extraidos
  Criar_Atalhos.vbs         - cria atalhos .lnk com o icone do projeto
  Iniciar_kscreeber.vbs     - launcher silencioso (pythonw.exe)
  Instalar_e_Iniciar.bat    - primeira execucao: cria venv e inicia o app
  venv/                     - ambiente virtual (NAO copiar para outro PC)
  temp_audio/               - .wav temporarios (apagados apos transcricao)
  .kscreeber/               - estado interno (cleanup_state.json)
  models/                   - cache dos modelos Whisper/GGUF
  transcriptions/
    notes/
      00_historico_geral.txt - transcricoes imediatas (Modos 2 e 3; limpeza opcional no boot)
      YYYY-MM-DD_HH-MM-SS.md - notas do Modo 1
```
