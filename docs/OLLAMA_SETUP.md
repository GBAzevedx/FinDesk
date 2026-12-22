# Instalação do Ollama para o FinDesk AI

O FinDesk AI usa o **Ollama oficial** rodando no próprio computador. O FinDesk não instala, não atualiza e não baixa modelos sozinho: estes passos são manuais e feitos uma única vez.

## Requisitos

| | Mínimo prático | Medido neste PC |
|---|---|---|
| RAM | 8 GB, com uns 4 GB livres para o modelo | 15,9 GB; o modelo carregado usa cerca de 3,1 GB |
| Disco | 3 GB para o qwen3:4b, mais folga | Modelo: 2,50 GB (2.497.293.931 bytes) |
| GPU | Opcional. Sem GPU funciona só com CPU, mais devagar | GTX 1650 4 GB: cerca de 86% das camadas na GPU (Vulkan) |
| Sistema | Windows 10/11 64 bits, macOS 12+ ou Linux | Windows 11 Pro 26300 |

## Windows (como foi feito aqui)

1. Baixe o instalador oficial em **ollama.com/download** (`OllamaSetup.exe`). Ele instala por usuário em `%LOCALAPPDATA%\Programs\Ollama`, sem precisar de administrador.
2. Abra o Ollama: o ícone aparece na bandeja. O serviço escuta somente em `127.0.0.1:11434`.
3. Desative a nuvem do Ollama: crie ou edite `%USERPROFILE%\.ollama\server.json` com o conteúdo abaixo e reinicie o Ollama pela bandeja.
   ```json
   { "disable_ollama_cloud": true }
   ```
4. Baixe o modelo:
   ```powershell
   ollama pull qwen3:4b
   ```
5. Confira:
   ```powershell
   ollama list
   ```
   ```powershell
   ollama ps
   ```
6. No FinDesk, vá em **Configurações → Inteligência Artificial**, clique em **Testar conexão** e ative o assistente.

### GPU NVIDIA com driver antigo (o caso deste PC)

Com o driver **546.17** (CUDA 12.3), o backend CUDA do Ollama 0.40 falha ao carregar o modelo com "device kernel image is invalid": o Ollama exige um driver mais novo. Como esta fase proíbe mexer em drivers, a GPU passou a ser usada pelo backend **Vulkan**, que já vem no Ollama, por meio de uma variável **só do usuário**:

```powershell
[Environment]::SetEnvironmentVariable('OLLAMA_LLM_LIBRARY', 'vulkan', 'User')
```

Depois, feche o Ollama pela bandeja e abra de novo. Resultado medido: cerca de 86% GPU / 14% CPU, 15 a 21 tokens/s.

Quem puder atualizar o driver da NVIDIA (versão recente do site oficial) pode remover a variável e testar o CUDA. **Isso não foi feito nem medido aqui.**

### Ajustes opcionais medidos neste PC

```powershell
[Environment]::SetEnvironmentVariable('OLLAMA_FLASH_ATTENTION', '1', 'User')
```

```powershell
[Environment]::SetEnvironmentVariable('OLLAMA_KV_CACHE_TYPE', 'q8_0', 'User')
```

Com os dois, o cache KV fica em 306 MiB (medido, contexto de 4.096), contra cerca de 576 MiB calculados para f16. A velocidade ficou igual ou melhor. Ver [AI_BENCHMARKS.md](AI_BENCHMARKS.md). Para desfazer qualquer variável, troque o valor por `$null`.

### Pasta dos modelos em outro disco

Por padrão, os modelos ficam em `%USERPROFILE%\.ollama\models`. Para usar outro disco, defina `OLLAMA_MODELS` (variável do usuário) **antes** de baixar o modelo. Se esse disco for desconectado:

- as Configurações mostram "Inacessível";
- o assistente responde com `ai_storage_unavailable` ("conecte o disco; nada será baixado automaticamente");
- o resto do FinDesk continua funcionando;
- nenhum download é iniciado.

## Outro computador Windows

1. Instale o FinDesk (instalador NSIS) e o Ollama oficial (passos 1 a 5 acima).
2. Se houver GPU NVIDIA, teste primeiro sem variáveis. Se o log do Ollama (`%LOCALAPPDATA%\Ollama\server.log`) mostrar falha de CUDA, use a variável do Vulkan.
3. Em **Configurações → Inteligência Artificial**, use **Teste de desempenho**: ele mede carga, primeiro token, tokens/s e divisão CPU/GPU **daquele** computador. Os números deste documento valem só para o PC onde foram medidos.

## macOS (Apple Silicon)

> Não testado nesta fase: não havia Mac disponível. Os passos seguem a documentação oficial do Ollama.

1. Baixe o Ollama para macOS em **ollama.com/download** e arraste-o para Aplicativos. Ele usa a GPU do chip (Metal) automaticamente.
2. `~/.ollama/server.json` com `{ "disable_ollama_cloud": true }`.
3. Rode `ollama pull qwen3:4b` no Terminal.
4. O FinDesk desktop é distribuído hoje só para Windows (Tauri, instalador NSIS). Num Mac, o motor e a interface rodam em modo de desenvolvimento (`npm run dev`); um pacote `.dmg` exigiria compilar o shell no macOS e não foi feito.

## Linux

Instalação oficial: script de ollama.com/download ou o pacote da distribuição. A pasta de configuração é `~/.ollama`. Não testado nesta fase.

## Modelo alternativo (se o qwen3:4b for lento demais)

Conforme a especificação da fase 9, a alternativa antes de qualquer outro download é o **qwen3:1.7b**, um modelo híbrido menor que aceita desligar o raciocínio. Neste PC ele foi baixado com autorização em 22/12/2026 (1,4 GB). É de 4 a 7 vezes mais rápido, mas analisa divergências pior. Ver [AI_BENCHMARKS.md](AI_BENCHMARKS.md).

```powershell
ollama pull qwen3:1.7b
```

Depois, selecione-o em Configurações → Inteligência Artificial → Modelo. Para remover um modelo: `ollama rm <nome>`.
