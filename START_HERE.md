# Start Merchant Scout on the Dell with Codex

1. Unzip this bundle and open the **kappy-codex-handoff** folder as a Codex project on the Dell.
2. Paste this one instruction into Codex:

> Read CODEX_KICKOFF.md and execute it in this project. Continue from the included code and keep CHECKPOINT.md current. Start with a local-only pilot; do not change my Cloudflare Tunnel yet.

That's it. Codex has the source, project rules, skills, test cases and the two-tab research snapshot in this folder. No API key is needed to start implementing or to run the baseline tests. Keep the Codex session running if you expect it to continue; its session, permissions, host uptime and model limits affect what can finish unattended. This bundle does not start a job on your Dell by itself.

For a quick verified demo before making changes: run `python3 server.py`, then open `http://127.0.0.1:8765` **on the Dell**. This baseline has no login yet: **do not expose its port through Cloudflare**. The kickoff asks Codex to add and verify the access controls first.

The repository’s `.agents/skills/` includes **kappy-venue-research** and **kappy-release-verification**. Start Codex in this project root after extracting; it scans that location. You can also name either skill with its dollar-prefixed name in a Codex prompt. See [Codex skills](https://learn.chatgpt.com/docs/build-skills) and [AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md).
The authenticated local pilot is implemented. Start with [PILOT.md](PILOT.md) for
private admin bootstrap and service operation, and [CHECKPOINT.md](CHECKPOINT.md)
for observed results and remaining live-provider/publication gates. The handoff
instructions above are preserved as the original implementation brief.
