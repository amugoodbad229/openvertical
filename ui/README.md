# OpenVertical UI

React 19 + Vite + Tailwind CSS + shadcn/ui workbench for OpenVertical.

- **Simulation wall:** `gpucanvas` WebGPU infinite canvas with live run cards, mutation arrows, Pareto glow and bot cursors.
- **3D inspector:** Three.js / React Three Fiber orbit viewer for `model_colored.glb`, PCB SVG preview and manifest diff.
- **Analytics:** Bklit UI scatter, line, gauge and radar charts (installed from the official Bklit shadcn registry into `src/components/charts`).
- **BYOS/BYOK:** provider switcher for Claude, ChatGPT/OpenAI, Antigravity AGY, DeepSeek, OpenCode, OpenRouter, Fireworks Nexus, Ollama and LM Studio.

See the [root README](../README.md) for architecture, full quickstart and BYOS/BYOK configuration.

```bash
npm install
npm run dev     # http://localhost:5173 (proxies /api and /artifacts to :8000)
npm run build
```
