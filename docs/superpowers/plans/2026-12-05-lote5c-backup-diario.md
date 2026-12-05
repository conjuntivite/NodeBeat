# Lote 5c: backup diário das MKs — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** todo dia, cada MK com túnel gera `.backup` e `.rsc`, envia por SFTP ao NodeBeat, que guarda cifrado os 3 dias mais recentes e mostra no card "Backups".

**Architecture:** receptor SFTP novo (`asyncssh`, serviço `backup` no compose, só escrita, senha de uso único no Redis). A rotina (`nodebeat/backups.py`) pede à MK pela API (`nodebeat-rw`) que gere os arquivos e os envie com `/tool fetch mode=sftp upload=yes`, confere a chegada, cifra (Fernet), grava num volume e gira. O worker chama a rotina 1x/dia às 03:00; a API chama a mesma função no "Fazer backup agora".

**Tech Stack:** Python 3.14, FastAPI, motor/Mongo, Redis, librouteros, asyncssh (novo), cryptography; Flutter web (material_ui, Trade UI).

**Spec:** `docs/superpowers/specs/2026-12-05-lote5c-backup-diario-design.md`

## Global Constraints

- Telas em pt-BR, Trade UI: só tokens, temas claro e escuro, números tabulares, sem emoji; lista longa com `Paginado`.
- Só admin (`auth.admin_user`): baixar, ver mudanças, fazer backup agora, adicionar a permissão `test`. Os outros veem lista e aviso.
- Nunca ligar FTP/SSH na MK; nunca deixar `nb-backup.backup`/`nb-export.rsc` na MK depois da rotina.
- Backup no disco só cifrado (`crypto` Fernet com `settings.secret_key`).
- Um backup por dia por MK (dia em `America/Sao_Paulo`, `rules.SP`); ficam os 3 dias mais recentes; o mais antigo só sai depois do novo gravado.
- Rotina pula `sem_ipsec` (situação `sem_tunel`) e device-mode (situação `device_mode`): nenhuma das duas é falha. Só usa o caminho do túnel (nunca o IP público).
- Nunca ecoar `str(e)` de exceção não classificada (pode ter segredo); senha de uso único nunca em log nem no banco.
- Commit por tarefa, sem push.

## Review Focus

1. MK v6 antiga (6.47) negociando SSH com o receptor: só algoritmos legados (`diffie-hellman-group14-sha1`, `ssh-rsa`, `hmac-sha1`, `aes128-ctr`). → teste da Tarefa 2 conecta com cliente restrito a esses algoritmos.
2. Envio pela metade (conexão cai, arquivo menor que o informado pela MK): nada é cifrado nem girado, os 3 anteriores ficam. → teste da Tarefa 4.
3. Login no receptor com senha certa de outra MK, senha já usada ou nome de arquivo com `..`: recusado. → testes da Tarefa 2.
4. "Fazer backup agora" 3 vezes no mesmo dia: ainda há 3 dias diferentes guardados. → teste da Tarefa 1.
5. `.rsc` cujo cabeçalho só muda a data: "Mudanças" vazio. → teste da Tarefa 1.

---

### Tarefa 1: arquivos, giro e mudanças

**Files:**
- Create: `backend/nodebeat/backups.py`
- Modify: `backend/nodebeat/store.py` (coleções `backups` e `backup_estado`)
- Test: `backend/tests/test_backups.py`

**Interfaces:**
- Produces:
  - `MANTER = 3`; `NOMES = {"backup": "nb-backup.backup", "rsc": "nb-export.rsc"}`
  - `dia_de(agora: datetime) -> str` (`"2026-12-05"` em `rules.SP`)
  - `async def guardar(db, raiz: Path, chave: str, mk_id: str, dia: str, arquivos: dict[str, bytes], agora) -> None`: cifra e grava `raiz/<mk_id>/<dia>.<formato>.enc` (sobrescreve o mesmo dia), upsert `backups` `{_id: f"{mk_id}:{dia}", mk_id, dia, em, tamanhos: {backup, rsc}, sha256: {...}}`, depois apaga do disco e do banco os dias além dos 3 mais recentes.
  - `async def listar(db, mk_id) -> list[dict]` (mais recente primeiro)
  - `def ler(raiz, chave, mk_id, dia, formato) -> bytes` (decifra; `FileNotFoundError` se não houver)
  - `def mudancas(antes: str, depois: str) -> list[tuple[str, str]]`: `("+"|"-", linha)` só das linhas que entraram/saíram, ignorando o bloco de comentários do topo (todas as linhas iniciais que começam com `#`).
  - store: `async def gravar_estado_backup(db, mk_id, situacao: str, motivo: str | None, agora, ok: bool)` e `async def estados_backup(db) -> dict[str, dict]`. `situacao` ∈ `ok | falhou | sem_permissao | device_mode | sem_tunel`; `ultimo_ok` só muda quando `ok`.

- [ ] **Step 1: testes**
  - `test_guardar_cifra_e_le_de_volta`: o arquivo no disco não contém os bytes originais; `ler` devolve os originais.
  - `test_mesmo_dia_substitui`: guardar 3x o dia `2026-12-05` deixa 1 registro e 1 par de arquivos.
  - `test_gira_deixando_3_dias`: dias 01..04 → `listar` traz 04, 03, 02; arquivos do 01 sumiram.
  - `test_mudancas_ignora_cabecalho`: dois `.rsc` iguais exceto `# dec/05/2026 03:00:01 by RouterOS 6.49` / `# dec/06/...` → `[]`; uma regra a mais → `[("+", "add chain=input ...")]`.
  - `test_estado_backup_guarda_ultimo_ok`: falha depois de ok mantém `ultimo_ok`.
- [ ] **Step 2:** `backend/.venv/Scripts/python -m pytest tests/test_backups.py -q` → FAIL (módulo não existe)
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** mesmo comando → PASS
- [ ] **Step 5:** commit `feat(backups): guardar cifrado, girar 3 dias e comparar .rsc`

### Tarefa 2: receptor SFTP

**Files:**
- Create: `backend/nodebeat/backup_receptor.py`
- Modify: `backend/pyproject.toml` (`asyncssh`), `backend/constraints.txt` (versão instalada)
- Test: `backend/tests/test_backup_receptor.py`

**Interfaces:**
- Produces:
  - `PORTA = 2222`; `VALIDADE_S = 900`; `MAX_BYTES = 50 * 2**20`
  - `async def emitir_senha(r, mk_id: str) -> str`: gera `secrets.token_urlsafe(24)`, grava só o sha256 em `backup:senha:<mk_id>` com `ex=VALIDADE_S`, devolve a senha.
  - `async def servir(r, raiz: Path, host: str, porta: int = PORTA) -> asyncssh.SSHAcceptor`: chave RSA persistida em `raiz/.chave_servidor` (gera na 1ª vez); usuário `mk-<id>`; a senha confere com o hash e **apaga a chave do Redis** (uso único; a sessão aceita os dois arquivos). SFTP com raiz `raiz/entrada/<mk_id>/`: só `open` para escrita de nomes em `backups.NOMES.values()`; listar, ler, remover, renomear, `mkdir` e caminhos com `/` ou `..` → permissão negada; escrita além de `MAX_BYTES` → erro e o arquivo é apagado. Sem shell, sem SCP, sem port forwarding.
  - Algoritmos: além dos padrões, aceitar `diffie-hellman-group14-sha1`, assinatura `ssh-rsa`, MAC `hmac-sha1`, cifra `aes128-ctr` (RouterOS v6).
  - `main()`: `python -m nodebeat.backup_receptor` lê `load_settings()` e serve em `settings.backup_host`.
- [ ] **Step 1: testes** (servidor em `127.0.0.1`, porta livre, fakeredis, `tmp_path`, cliente `asyncssh.connect`):
  - `test_envia_os_dois_arquivos`: com a senha emitida, grava os dois nomes; conteúdo em `entrada/<id>/`.
  - `test_senha_e_de_uso_unico`: 2ª conexão com a mesma senha é recusada.
  - `test_senha_de_outra_mk_recusada` e `test_usuario_fora_do_padrao_recusado`.
  - `test_nome_inesperado_e_ponto_ponto_recusados`: `../x`, `outro.txt`, `listdir`, `get` → erro de permissão.
  - `test_limite_de_tamanho`: com `MAX_BYTES` reduzido por monkeypatch, escrita maior falha e não deixa arquivo.
  - `test_cliente_so_com_algoritmos_legados`: `kex_algs=["diffie-hellman-group14-sha1"]`, `signature_algs=["ssh-rsa"]`, `mac_algs=["hmac-sha1"]`, `encryption_algs=["aes128-ctr"]` conecta e envia.
- [ ] **Step 2:** `pip install asyncssh` no venv; `pytest tests/test_backup_receptor.py -q` → FAIL
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** → PASS
- [ ] **Step 5:** commit `feat(backups): receptor SFTP só de escrita com senha de uso único`

### Tarefa 3: comandos na MK

**Files:**
- Create: `backend/nodebeat/backup_mk.py`
- Test: `backend/tests/test_backup_mk.py` (API falsa no estilo de `tests/test_redes_mk.py`)

**Interfaces:**
- Produces:
  - `class BackupBloqueado(Exception)` com `situacao: str` (`sem_permissao` | `device_mode`) e `motivo: str`.
  - `MSG_TEST = "O usuário nodebeat-rw precisa da permissão test para enviar o backup. No terminal da MK: /user group set nodebeat-rw policy=read,write,api,policy,ftp,sensitive,test"`
  - `MSG_DEVICE_MODE = "Envio bloqueado pelo device-mode da MK (modo home): libere em campo"`
  - `def enviar(api, host: str, porta: int, usuario: str, senha: str, ao_escrever=None, esperar=time.sleep) -> dict[str, int]`: (1) `/system/backup/save name=nb-backup dont-encrypt=yes`; `/export file=nb-export` (na v7, lida em `/system/resource`, com `show-sensitive`); (2) espera os dois em `/file/print` com tamanho igual em duas leituras seguidas (até 60 s, `esperar(2)`); (3) `/tool/fetch mode=sftp upload=yes address=host port=porta user=usuario password=senha src-path=<nome> dst-path=<nome>` para cada um; (4) em `finally`, `/file/remove` dos dois se existirem. Devolve `{"backup": tamanho, "rsc": tamanho}` informado pela MK. Trap com `not enough permissions` → `BackupBloqueado("sem_permissao", MSG_TEST)`; com `device-mode` → `BackupBloqueado("device_mode", MSG_DEVICE_MODE)`; outro trap → `RouterOsError` com o texto da MK.
  - `def adicionar_test(api, ao_escrever=None) -> None`: acrescenta `test` às policies positivas do grupo `nodebeat-rw` (mantém as outras).
- [ ] **Step 1: testes**
  - `test_enviar_ordem_e_limpa`: sequência de comandos esperada; arquivos removidos; devolve os tamanhos.
  - `test_v7_exporta_com_show_sensitive` e `test_v6_sem_show_sensitive`.
  - `test_sem_permissao_vira_bloqueio_e_limpa`: fetch levanta trap de permissão → `BackupBloqueado("sem_permissao")` e os arquivos são removidos.
  - `test_device_mode_vira_bloqueio`.
  - `test_espera_tamanho_estavel`: 1ª leitura sem o `.rsc`, depois tamanhos 10, 20, 20 → usa 20.
  - `test_adicionar_test_mantem_as_outras`: `ftp,read,write,policy,sensitive,api,!test,...` → set com `read,write,api,policy,ftp,sensitive,test` (ordem livre).
- [ ] **Step 2:** → FAIL · **Step 3:** implementar · **Step 4:** → PASS
- [ ] **Step 5:** commit `feat(backups): gerar, enviar e limpar o backup na MK`

### Tarefa 4: rotina de uma MK e o agendamento diário

**Files:**
- Modify: `backend/nodebeat/backups.py`, `backend/nodebeat/config.py`, `backend/nodebeat/worker.py`
- Test: `backend/tests/test_backups.py`, `backend/tests/test_worker_backups.py`

**Interfaces:**
- Consumes: Tarefas 1–3.
- Produces:
  - config: `backup_host: str | None` (env `NODEBEAT_BACKUP_HOST`), `backup_dir: str = "/data/backups"` (env `NODEBEAT_BACKUP_DIR`).
  - `async def fazer_backup(db, r, settings, mk: dict, agora, *, enviar=backup_mk.enviar) -> str`: devolve a situação gravada. `sem_ipsec` → `sem_tunel` sem tocar a MK. Senão: `emitir_senha`, `routeros.na_mk({**mk, "ip_publico": None}, ...)` com `routeros.sessao(host, "nodebeat-rw", senha_rw, ...)` chamando `enviar(api, settings.backup_host, PORTA, f"mk-{id}", senha)`; confere `raiz/entrada/<id>/<nome>` com o tamanho devolvido; só então `guardar` e estado `ok`; sempre apaga `entrada/<id>/`. Sem `senha_rw_cifrada` → `falhou` com `api._MSG_SEM_RW` (mover a constante para `backups.py` e importar em `api.py`). `BackupBloqueado` → a situação dele. `SemConexao`/`RouterOsError` → `falhou` com o detalhe. Arquivo faltando ou de tamanho diferente → `falhou`, "O envio não chegou inteiro ao servidor".
  - `HORA = 3`; `async def run_backups(db, r, settings, now, *, fazer=fazer_backup) -> None`: se `settings.backup_host` vazio, não faz nada; se a hora local < 03:00 ou a marca `backup_rotina` (`{_id: "rotina", dia}`) já é de hoje, sai; senão grava a marca e roda `fazer` em até 4 MKs por vez (semáforo), pulando a MK que já tem backup de hoje. Nunca levanta.
  - worker `main()`: `bk_task` no mesmo padrão das outras tarefas, checado a cada volta (a função decide se é hora).
- [ ] **Step 1: testes**
  - `test_fazer_backup_ok`: `enviar` falso escreve os dois arquivos em `entrada/` com os tamanhos que devolve → estado `ok`, `listar` com 1 dia, `entrada/<id>` vazia.
  - `test_chegou_menor_nao_guarda`: arquivo menor → `falhou`, os backups antigos continuam 3.
  - `test_sem_ipsec_pula_sem_tocar`: `enviar` não é chamado; estado `sem_tunel`.
  - `test_bloqueio_vira_situacao`: `BackupBloqueado("device_mode", ...)` → estado `device_mode`.
  - `test_nunca_usa_ip_publico`: `na_mk` recebe `ip_publico=None`.
  - `test_run_backups_so_depois_das_3_e_1x_por_dia`: 02:59 não roda; 03:01 roda; 2ª chamada no mesmo dia não roda; dia seguinte roda.
  - `test_run_backups_pula_quem_ja_tem_hoje`.
- [ ] **Step 2:** → FAIL · **Step 3:** implementar · **Step 4:** → PASS (e a suíte inteira)
- [ ] **Step 5:** commit `feat(backups): rotina diária às 03:00 no worker`

### Tarefa 5: API

**Files:**
- Modify: `backend/nodebeat/api.py`
- Test: `backend/tests/test_api_backups.py`

**Interfaces:**
- Consumes: Tarefas 1, 3, 4.
- Produces:
  - `GET /api/mks/{id}/backups` (logado): `{"situacao", "motivo", "ultimo_ok", "proximo": ISO da próxima 03:00, "backups": [{"dia", "em", "tamanhos"}], "admin_pode_adicionar_test": situacao == "sem_permissao"}`.
  - `GET /api/mks/{id}/backups/{dia}/{formato}` (admin; `formato` ∈ `backup|rsc`; `dia` valida `\d{4}-\d{2}-\d{2}`): arquivo decifrado, `Content-Disposition: attachment; filename="<nome-mk>-<dia>.<formato>"`; histórico `"Backup de <dia> (.<formato>) baixado por <usuario>"`.
  - `GET /api/mks/{id}/backups/{dia}/mudancas` (admin): `{"anterior": dia|None, "linhas": [{"tipo": "+"|"-", "texto"}]}` contra o dia anterior guardado.
  - `POST /api/mks/{id}/backups` (admin): `fazer_backup` agora; devolve a situação; histórico com quem pediu.
  - `POST /api/mks/{id}/backups/permissao` (admin): `adicionar_test` por `_na_mk_rw`; histórico.
  - `/status`: cada MK ganha `"backup_falhou": situacao in ("falhou", "sem_permissao")`.
- [ ] **Step 1: testes** — não-admin recebe 403 nos quatro endpoints restritos; lista visível ao não-admin; download devolve os bytes originais e grava histórico; `dia` inválido → 422; mudanças contra o anterior; `/status` com `backup_falhou`.
- [ ] **Step 2:** → FAIL · **Step 3:** implementar · **Step 4:** → PASS (e a suíte inteira)
- [ ] **Step 5:** commit `feat(backups): rotas de lista, download, mudanças e backup agora`

### Tarefa 6: compose e imagem

**Files:**
- Modify: `deploy/compose.yml`, `backend/Dockerfile`, `deploy/README.md`

**Interfaces:**
- Dockerfile: `mkdir -p /data/backups && chown nodebeat /data/backups` antes do `USER` (o volume novo herda o dono).
- compose: volume `backups`; montado em `/data/backups` no `api`, `worker` e no serviço novo `backup` (`command: ["python", "-m", "nodebeat.backup_receptor"]`, `cap_drop: [ALL]`, `ports: ["${NODEBEAT_SYSLOG_BIND_IP:?}:2222:2222"]`, depende de `redis`). Em `x-env`: `NODEBEAT_BACKUP_HOST: ${NODEBEAT_BACKUP_HOST:-${NODEBEAT_SYSLOG_BIND_IP}}`. O receptor escuta em `0.0.0.0` dentro do container (o compose publica só no IP da sede).
- README: o que é o serviço `backup`, a porta 2222, e que trocar `NODEBEAT_SECRET_KEY` torna os backups ilegíveis.
- [ ] **Step 1:** `docker compose -f deploy/compose.yml config` não está disponível aqui; conferir o YAML com `python -c "import yaml,sys; yaml.safe_load(open('deploy/compose.yml'))"` → sem erro.
- [ ] **Step 2:** commit `chore(deploy): serviço backup, volume e porta 2222`

### Tarefa 7: telas

**Files:**
- Modify: `frontend/lib/api/client.dart`, `frontend/lib/screens/mk_detail.dart`, `frontend/lib/screens/dashboard.dart` (linha da MK)
- Create: `frontend/lib/widgets/backups_mk.dart`
- Test: `frontend/test/backups_mk_test.dart`

**Interfaces:**
- Consumes: Tarefa 5.
- Produces:
  - client: `BackupsMk` (situacao, motivo, ultimoOk, proximo, backups [(dia, em, tamanhoBackup, tamanhoRsc)], podeAdicionarTest), `backupsMk(id)`, `mudancasBackup(id, dia)`, `fazerBackup(id)`, `permitirBackup(id)`, `urlBackup(id, dia, formato)`; `MkRow.backupFalhou`.
  - `BackupsMkCard(api, id, admin)` no detalhe da MK, depois de `PortasMkCard`:
    - aviso por situação: `falhou` "Último backup falhou: <motivo>" (negative); `sem_permissao` motivo + botão "Adicionar permissão" (só admin); `device_mode` e `sem_tunel` em texto secundário ("Sem túnel: backup quando houver caminho").
    - linhas: data e hora (`dd/MM HH:mm`), tamanhos `.backup · .rsc` em KB, e para admin um menu "Baixar ▾" (`.backup — restaurar nesta MK` / `.rsc — outro modelo`, via `baixarArquivo`) e "Mudanças" (não aparece no dia mais antigo). Mudanças abre um diálogo com as linhas `+` em `positive` e `-` em `negative`, `Paginado(porPagina: 20)`, e "Nenhuma mudança" quando vazio.
    - rodapé: "Próximo: <dia> 03:00" e, para admin, "Fazer backup agora" (desabilitado enquanto roda).
  - dashboard: `Selo('Backup falhou', t.warning)` na linha da MK quando `backupFalhou`.
- [ ] **Step 1: testes** (nos dois temas onde houver visual): não-admin não vê Baixar/Mudanças/Fazer backup agora; admin vê; aviso de falha; `sem_permissao` mostra o botão; mudanças coloridas e "Nenhuma mudança"; dia mais antigo sem "Mudanças".
- [ ] **Step 2:** `flutter test test/backups_mk_test.dart` → FAIL · **Step 3:** implementar · **Step 4:** → PASS; `flutter analyze` limpo; `flutter test` inteiro.
- [ ] **Step 5:** commit `feat(backups): card Backups no detalhe da MK e selo no painel`
