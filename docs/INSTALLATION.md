# Instalação

## Usuário final (planejado)

O instalador `FinDesk_0.1.0_x64-setup.exe` (NSIS, por usuário, sem privilégios de administrador) será gerado pelo CI. **Ele ainda não foi gerado.** Quando existir:

- O instalador **não é assinado** (não há certificado de assinatura de código). O Windows SmartScreen pode avisar "Editor desconhecido". **Não desative o SmartScreen nem o antivírus.** Se a política da sua organização bloquear apps não assinados, respeite a política.
- O WebView2 já vem no Windows 11. No Windows 10, o instalador baixa o bootstrapper oficial da Microsoft. Em Windows modificados ele pode ter sido removido ou bloqueado por política; nesse caso, instale o WebView2 Runtime oficial da Microsoft (ou peça ao administrador da máquina).
- O app não inicia com o Windows e não cria tarefas agendadas.
- Dados: `%LOCALAPPDATA%\dev.findesk.app\data` · Logs: `%LOCALAPPDATA%\dev.findesk.app\logs`.

## Desenvolvimento

Requisitos: Windows 10/11, Node.js 22+, Python 3.12+ (testado com 3.13.17) e Git.

```powershell
npm ci
```

```powershell
python -m venv engine\.venv
```

```powershell
engine\.venv\Scripts\python -m pip install -r engine\requirements-dev.txt
```

### Modo navegador (não precisa de Rust)

```powershell
npm run dev
```

Acesse `http://127.0.0.1:1420`. A ponte de desenvolvimento inicia o motor Python e guarda os bancos em `%TEMP%\findesk-dev` (ou em `FINDESK_DEV_DATA_DIR`, ver `.env.example`).

### Modo desktop (Tauri)

Requisitos adicionais: Rust stable (MSVC), **Visual Studio Build Tools com "Desenvolvimento para desktop com C++"** e WebView2.

```powershell
npm run tauri dev
```

> Na máquina de desenvolvimento atual, o Build Tools **não pôde ser instalado** (bloqueio por política da organização, código de saída 8008 do winget). Por isso este modo não foi executado. Não contorne a política; use o CI ou outra máquina autorizada.

### Empacotar o motor

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-engine.ps1
```

Gera `src-tauri\binaries\findesk-engine\findesk-engine.exe`, com cerca de 53 MB, em modo pasta. O `-ExecutionPolicy Bypass` vale somente para este processo e não altera a política do sistema. Se a sua organização proibir isso, rode os comandos do script manualmente.

### Instalador

```powershell
npx tauri build
```

Requer o motor empacotado e o Build Tools. Saída em `src-tauri\target\release\bundle\nsis\`.
