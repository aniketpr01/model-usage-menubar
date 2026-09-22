# Providers

| ID | Read-only source | Prerequisite | Main windows |
|---|---|---|---|
| `codex` | Codex app-server account methods | ChatGPT desktop app signed in (or `codexBin` option) | `codex-primary`, credits |
| `claude` | Anthropic OAuth usage | Claude Code login | five-hour, weekly |
| `grok` | Grok ACP billing and local history | `grok` login | included allowance |
| `gemini` | Antigravity LanguageServer, then `agy /quota` | Antigravity or `agy` login | Gemini and Claude/GPT weekly/5h |
| `openrouter` | credits and key APIs | `OPENROUTER_API_KEY` | account credits |
| `zai` | Coding Plan quota API | `ZAI_API_KEY` | rolling five-hour, weekly |
| `omniroute` | local gateway APIs | running OmniRoute | partial local analytics |

Provider modules preserve scope, source timestamp, null semantics and errors in every card contract.
