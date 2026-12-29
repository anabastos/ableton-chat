# Fase 2 — Hermes com tools nativas (relay reverso)

## O problema

O Hermes roda no NAS (container). O Live roda no PC da Ana (Windows), escutando só em
`127.0.0.1:9877`. O NAS não alcança o PC (NAT doméstico). O caminho atual do
modo `hermes` é o protocolo de texto (`ableton_calls`), que funciona mas custa
~12 s e ~17k tokens de prompt por chamada (o Hermes injeta o system prompt dele).

## O desenho

```
NAS (container)                                   PC da Ana (Windows)
┌────────────────────────────┐                ┌──────────────────────────────┐
│ Hermes gateway             │                │ ableton-chat server          │
│  └─ MCP "ableton" (uvx) ───┼── 127.0.0.1:9877 (shim)                        │
│      → relay TCP↔long-poll │◄── HTTPS ──────┤  relay client (long-poll)    │
│  tunnel app.portellolabs.co│                │      │ 127.0.0.1:9877         │
└────────────────────────────┘                │      ▼                       │
                                              │ Remote Script (Live)         │
                                              └──────────────────────────────┘
```

1. **No PC** (`ableton_chat/relay_client.py`): thread que faz long-poll
   `GET https://app.portellolabs.co/ableton-relay/next?id=<pc>` (segura 25 s,
   devolve bytes na hora que chegam) e `POST …/send?id=<pc>` com o que o Live
   respondeu. Ela é o cliente TCP do Remote Script: conecta em
   `127.0.0.1:9877`, repassa bytes pro NAS e traz de volta.
2. **No NAS** (`relay_server.py`, atrás do mesmo cloudflared, path
   `^/ableton-relay`): um servidor TCP em `127.0.0.1:9877` **dentro do
   container** (o lugar que o `mcp-server-ableton-live` procura) que, ao
   receber conexão do MCP server, canaliza os bytes pro long-poll do PC.
   Path preservado pelo túnel → o proxy precisa aceitar o prefixo `/ableton-relay`
   (ou uma regra de hostname, ex. `hermes.portellolabs.co`).
3. **No Hermes**: adicionar o MCP server (`hermes mcp add ableton -- uvx
   mcp-server-ableton-live@2.0.1`), e o agente desta sessão passa a ter
   `mcp__ableton__*`. Aí o modo `hermes` do chat vira `curl` no
   `/v1/chat/completions` com `tools` nativas do lado do Hermes (o loop é dele).
   O `ableton-chat` deixa de precisar do protocolo de texto.

## Pegadinhas conhecidas

- O `mcp-server-ableton-live` (2.0.1) aceita `ABLETON_PORT` no cliente e
  `ABLETON_MCP_PORT` no Remote Script; o relay pode usar portas diferentes das
  9877 para não conflitar com um MCP server local na mesma máquina.
- O Remote Script declara `BRIDGE_PROTOCOL = 2`; o MCP server checa a versão no
  handshake (`doctor --json` mostra `bridge_protocol`).
- Cloudflared não tira prefixo de path: um path `/ableton-relay/...` chega
  inteiro no origin, então o relay precisa ignorar o prefixo (ou usar
  hostname próprio, ex. `hermes.portellolabs.co` → `127.0.0.1:8642/9877`).
- Segurança: o túnel é público. O relay deve exigir um segredo compartilhado
  (`RELAY_TOKEN`), porque a porta 9877 do Live não tem auth.

## Alternativa mais simples (se der preguiça)

Rodar o `hermes` CLI dentro do próprio PC (WSL) (perfil separado, `hermes chat -q`),
usando o mesmo MCP local. Perde a memória/sessão do Hermes do NAS, mas é 10
linhas (mais um "cérebro" que faz `subprocess` no `hermes chat -q`).
