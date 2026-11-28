# ELE-LLM

![ELE-LLM Interface](ele-llm.png)

ELE (Event Logic Engine) is a local-first, multi-LLM collaboration platform. Use it to chat with models, coordinate multi-agent deliberations, retain memory, search the web, and listen to responses with local Pocket TTS.

## Requirements

- macOS or Linux (Python 3.11, Bash, curl, lsof, and Git).
- Python virtual environment support; on Debian/Ubuntu install `python3.11-venv` if available for your distribution.
- [Ollama](https://ollama.com/) and at least one downloaded model for local inference, or your own supported cloud API credentials.
- Internet access for initial dependency/model downloads and optional web/cloud features. RAM and storage requirements depend on the selected models.

## Quick start

```bash
git clone <github-repository-url>
cd ele-llm
bash launcher.sh
```

For a ZIP download, extract it and run the last command from the extracted directory. On macOS you can also use `Start ELE.command`. The launcher creates isolated Python environments, installs dependencies, checks Ollama, and starts the local dashboard. Open the URL printed in the terminal (usually `http://localhost:5007`). Press Ctrl+C to stop.

*Your browser will open before all ELE components start (Page Cannot Be Displayed). 
Wait for all services to start in terminal. Refresh your browser. Have fun!

## Usage

Choose your models and settings in the dashboard. Web search uses the bundled SearXNG service, started on demand with a generated secret. Local speech uses Pocket TTS; custom voices can be added by the user. Cloud inference and web searches transmit relevant input to external services. Do not submit confidential information to those services unless appropriate.

## Troubleshooting

- Install Python 3.11 and the tools above if the launcher reports missing commands.
- If Ollama is unavailable, install it, start it, and download a model.
- If port 1236 is occupied, stop the conflicting service yourself before restarting ELE.
- If the browser does not open, use the URL printed by the launcher. Set `ELE_NO_BROWSER=1` to disable auto-opening.
- Inspect terminal output and `logs/` for startup failures. Model downloads may take time.

## Development

After installing dependencies in the main virtual environment, run `python -m pytest tests` (install pytest first) and `node --test tests/*.test.js` with Node.js 22. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Copyright (c) 2026 Michael Trejo. Original ELE code is provided under the MIT License; bundled third-party components retain their own licenses. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). ELE is intended for local use; do not expose the dashboard directly to the public internet.
