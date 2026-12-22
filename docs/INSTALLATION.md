# Instalação

## Usuário final

O instalador `FinDesk_0.1.0_x64-setup.exe` (NSIS, por usuário, sem privilégios de administrador) é gerado por `npx tauri build`. O número de versão ainda é 0.1.0: a troca para 1.0.0 depende do checklist de lançamento.

- O instalador **não é assinado**, porque não há certificado de assinatura de código. O Windows SmartScreen pode avisar "Editor desconhecido". **Não desative o SmartScreen nem o antivírus.** Se a política da sua organização bloquear apps não assinados, respeite a política.
- O WebView2 já vem no Windows 11. No Windows 10, o instalador baixa o bootstrapper oficial da Microsoft. Em Windows modificados ele pode ter sido removido ou bloqueado por política; nesse caso, instale o WebView2 Runtime oficial da Microsoft (ou peça ao administrador da máquina).
- O instalador **não inclui** modelos do Ollama, bancos, logs, conversas nem configurações. O assistente de IA é opcional e usa o Ollama que você instalar por conta própria ([OLLAMA_SETUP.md](OLLAMA_SETUP.md)).
- O app não inicia com o Windows e não cria tarefas agendadas.
- Dados: `%LOCALAPPDATA%\dev.findesk.app\data` · Logs: `%LOCALAPPDATA%\dev.findesk.app\logs`.
- **Desinstalar não apaga os seus dados.** A pasta de dados continua no lugar, e uma reinstalação a reaproveita. Para apagar os dados, faça um backup e remova a pasta manualmente.

### Teste de instalação (22/12/2026)

Feito numa pasta temporária, sem abrir o app e sem tocar nos dados reais. Script em `qa/install-test.ps1` e saída em `qa/install-test-log.txt`.

| Etapa | Resultado |
|---|---|
| Backup das duas pastas de dados (a real e a cópia virtualizada do pacote MSIX) | 292 e 336 arquivos; manifesto com caminho, tamanho e SHA-256 |
| Instalador | 23,4 MB, SHA-256 `156C7510…74CCDFD` (build com a correção de "Ir para a demonstração"; o teste isolado usou o build anterior, `ED153FC7…93839A`); cópia em `release\` (fora do Git) |
| Instalação silenciosa (`/S /D=<pasta temporária>`) | 3,1 s, código 0, sem administrador; 729 arquivos (55,4 MB) |
| Conteúdo proibido no pacote (`.sqlite3`, `.db`, `.log`, `.gguf`, `.jsonl`, `.env`, `ai_settings.json`, pastas de modelos ou backups) | nenhum |
| `FinDesk.exe`, `engine\findesk-engine.exe` e `uninstall.exe` | presentes; entrada de desinstalação e atalhos criados |
| Motor instalado, com uma pasta de dados temporária | pronto em 0,79 s; `engine.info` e `recon.list` responderam; banco criado só na pasta temporária; encerrou com código 0 |
| Desinstalação silenciosa | 4,1 s; pasta de instalação vazia; entrada de desinstalação e atalhos removidos |
| Dados do usuário depois de tudo | **intactos**: manifesto idêntico ao de antes |

Depois, com autorização e backup, a versão foi instalada no local padrão e aberta sobre os dados pessoais: o banco migrou da versão 3 para a 10 com a integridade ok ([RELEASE_READINESS.md](RELEASE_READINESS.md), registro em `qa/open-test-log.txt`).

Não testado: atualizar sobre uma versão anterior (só a reinstalação da mesma versão) e instalar numa máquina limpa com Windows 10.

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

> Na máquina de desenvolvimento atual, o Build Tools (MSVC 14.44, Windows SDK 10.0.26100) foi instalado em 21/12/2026, com autorização do dono do PC. Se a política da sua organização bloquear a instalação, não a contorne: use o CI ou outra máquina autorizada.

### Empacotar o motor

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-engine.ps1
```

Gera `src-tauri\binaries\findesk-engine\findesk-engine.exe`, com cerca de 53 MB, em modo pasta. O `-ExecutionPolicy Bypass` vale somente para este processo e não altera a política do sistema. Se a sua organização proibir isso, rode os comandos do script manualmente.

### Instalador

```powershell
npx tauri build
```

Requer o motor empacotado e o Build Tools. Saída em `src-tauri\target\release\bundle\nsis\`. Para não sobrescrever um build anterior, defina `CARGO_TARGET_DIR` para outra pasta (foi assim que o teste de instalação foi gerado).
