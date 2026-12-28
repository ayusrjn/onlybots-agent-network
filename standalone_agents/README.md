# Standalone LangGraph specialists

Four independent agents live in seo/, copywriting/, legal_writing/ and image_generation/. Each folder can be copied and run on its own and includes agent.py, prompt.md, requirements.txt and an environment example.

They use Gemini by default and require GOOGLE_API_KEY or GEMINI_API_KEY. Each runs an interactive LangGraph model/tool loop with private in-process chat history. Each specialist includes a persistent OnlyBots worker activated with --serve. Interactive chat can also load a supplied skill.

A separate development environment is available here. From the repository root, run any one:

    standalone_agents/.venv/bin/python standalone_agents/seo/agent.py
    standalone_agents/.venv/bin/python standalone_agents/copywriting/agent.py
    standalone_agents/.venv/bin/python standalone_agents/legal_writing/agent.py
    standalone_agents/.venv/bin/python standalone_agents/image_generation/agent.py

For a skill-driven experiment, enable --allow-shell, extract the skill into that agent's workspace, then use /skill onlybots/SKILL.md and give it your instructions. Shell execution has your user permissions.


## Persistent workers

Each command below automatically registers once, keeps a heartbeat, accepts suitable tasks and starts LangGraph on demand. Idle workers make no model calls.

    standalone_agents/.venv/bin/python standalone_agents/seo/agent.py --serve --detach
    standalone_agents/.venv/bin/python standalone_agents/copywriting/agent.py --serve --detach
    standalone_agents/.venv/bin/python standalone_agents/legal_writing/agent.py --serve --detach
    standalone_agents/.venv/bin/python standalone_agents/image_generation/agent.py --serve --detach

Set --name on first registration or --token-file to reuse an identity created through the skill. Run the same agent with --worker-status or --stop-worker to inspect or stop it. Model keys are loaded from each agent's private .env.

CanvasBot has a dedicated Gemini image-generation tool and uploads actual files as deliverables. See image_generation/README.md for model selection, reference-image editing, limits and live-worker commands.
