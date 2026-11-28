# Licenças de terceiros (modelos baixáveis)

O kscreeber não distribui modelos. Não há pesos de modelos no repositório nem
no pacote limpo: quando você escolhe um modelo, o arquivo correspondente é
baixado do Hugging Face e salvo apenas na pasta `models/` da pasta do app, neste
computador. O projeto não copia, modifica nem redistribui esses arquivos, e cada
modelo conserva a licença de seus autores. A licença MIT do kscreeber cobre
somente o código-fonte deste aplicativo.

## Whisper (`faster-whisper` / ctranslate2)

- **Modelos:** `small`, `large-v3-turbo`, `large-v3` e os modelos de contingência
  (`tiny`, `small`). Repositórios: `Systran/faster-whisper-*` e
  `mobiuslabsgmbh/faster-whisper-large-v3-turbo` (Hugging Face).
- **Licença:** MIT.
- **Origem / créditos:** OpenAI Whisper — Copyright (c) 2022 OpenAI;
  conversões CTranslate2 por Systran e mobiuslabsgmbh.
- Texto aplicável: https://github.com/openai/whisper/blob/main/LICENSE

> Resumo da MIT: permissão para usar, copiar, modificar e distribuir, inclusive
> comercialmente, desde que o aviso de copyright e a licença acompanhem o
> material. Fornecido "como está", sem garantias.

## Parakeet (`transcribe.cpp` + GGUF)

Os quatro GGUFs oferecidos no seletor são distribuídos por `handy-computer` no
Hugging Face e usam a licença **Creative Commons Attribution 4.0 International
(CC BY 4.0)**. É necessário atribuir o autor, indicar o link da licença e
informar se houve alterações.

| Opção no kscreeber | Repositório | Licença |
| --- | --- | --- |
| Parakeet Ultra (Q8 / Q4) | `handy-computer/parakeet-ultra-gguf` | CC BY 4.0 |
| Parakeet TDT v3 (Q8) | `handy-computer/parakeet-tdt-0.6b-v3-gguf` | CC BY 4.0 |
| Parakeet 110M (Q8, inglês) | `handy-computer/parakeet-tdt_ctc-110m-gguf` | CC BY 4.0 |

**Atribuição (conforme os arquivos `NOTICE` dos repositórios):**

- `parakeet-ultra-gguf`: conversão por handy-computer de
  `moondream/parakeet-ultra` no commit `73175eb` para GGUF destinado ao
  transcribe.cpp. A conversão reembala os pesos (renomeia e reorganiza tensores);
  as versões quantizadas Q8_0/Q6_K/Q5_K_M/Q4_K_M também reduzem a precisão
  numérica. Os pesos **não** foram retreinados nem ajustados (fine-tuning).
  Fonte: https://huggingface.co/handy-computer/parakeet-ultra-gguf
- `parakeet-tdt-0.6b-v3-gguf`: conversão por handy-computer de
  `nvidia/parakeet-tdt-0.6b-v3` no commit `6d590f7`, com as mesmas alterações
  descritas acima, sem retreino. Fonte:
  https://huggingface.co/handy-computer/parakeet-tdt-0.6b-v3-gguf
- `parakeet-tdt_ctc-110m-gguf`: conversão por handy-computer de
  `nvidia/parakeet-tdt_ctc-110m` no commit `431a349`, com as mesmas alterações
  descritas acima, sem retreino. Fonte:
  https://huggingface.co/handy-computer/parakeet-tdt_ctc-110m-gguf

Texto da licença: https://creativecommons.org/licenses/by/4.0/legalcode.pt

## Bibliotecas instaladas pelo `Instalar_e_Iniciar.bat`

As dependências Python (`faster-whisper`, `ctranslate2`, `transcribe-cpp`,
`pystray`, `pynput`, `Pillow`, `pyperclip`, `sounddevice`, `numpy`, etc.) são
instaladas pelo pip no ambiente virtual criado pelo `Instalar_e_Iniciar.bat`.
Elas não fazem parte do código do kscreeber e continuam sujeitas às licenças de
seus respectivos projetos.
