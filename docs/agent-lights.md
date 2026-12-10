# TF-X1 Agent status lights

The desktop relay listens to Claude Code and Codex hooks and sends the aggregate
status over HTTPS. Use firmware 0.4.11 or later for nearby discovery and
automatic display status. The display can stay on wall power.

## Windows quick start

1. On your Windows PC, sign in to the
   [customer portal](https://altermater.spotairpod.com/#agent-lights) and select
   **Agent Status Lights → Download Windows relay**. Open the download.
   Windows needs Python 3.9+ available through `py` or `python`.
2. The relay opens the portal for approval. Select **Pair this computer**. The
   relay saves the pairing and installs the Claude Code and Codex hooks.
3. In Codex, open **Settings → Hooks** in the desktop app or enter `/hooks` in
   the CLI. Review and trust the commands ending in `tfx1-hook codex`, then
   start a new turn. If Claude Code was already running, reopen it. Keep the
   relay window open. **Open Windows relay** in the portal launches the installed
   relay with its saved pairing.
4. Connect the displays and your PC to the same Wi-Fi. **Displays** lists nearby
   screens. Your account's nearby displays receive the light automatically.
   Select **Bind display** beside a new screen and confirm its ownership with
   the pairing code that came with it.

**Disconnect computer** revokes the desktop pairing. Pairing another computer
for the account replaces the current one. Discovery needs the local network to
allow UDP between devices. Guest networks may isolate clients.

To add a full-screen status page, open **Display & Clock Faces**, select
**Agent Status Lights** under **Choose Pages**, and click **Save Display Pages**.
Use **Move up** and **Move down** to change the order. Move it to the top to
make it Home, or use **Switch Pages → Agent Status Lights** to show
it immediately. From the display, tap to cycle through your saved pages.

To build a standalone copy, run
`python tools/build_agent_lights_bat.py PATH/TFX1-Agent-Lights.bat`.
The standalone file contains the relay code.

## Manual setup for older firmware or other operating systems

1. Sign in to the customer portal, select your display and open **Agent Status
   Lights**. Under **Manual pairing for an older relay**, create and copy a
   pairing token. **Disconnect relay** revokes that token.
2. With Python 3.9 or newer, run the commands below from the repository.
   Replace the example MAC with the one in **Device Overview** and paste the
   pairing token at the prompt. For an isolated local server, use
   `--server http://127.0.0.1:PORT` during configuration.

   ```sh
   python tools/agent_lights.py configure --mac 02:00:00:00:00:01
   python tools/agent_lights.py install claude
   python tools/agent_lights.py install codex
   python tools/agent_lights.py run
   ```

3. Restart the Agent clients, and review and trust the TF-X1 hooks when the
   client prompts you. Keep the desktop relay running while using the lights.
   Install only the integrations you use. To remove one, run
   `python tools/agent_lights.py uninstall claude` or use `codex` in its place.
   The installer preserves existing hooks and backs up changed settings.

The collector keeps recent session state locally. The relay sends discovered
display MAC addresses, the current state, and whether it has seen recent events.
The credential stays in the current
user's `.tfx1-agent/pairing.json`. Prompts,
responses, tool inputs and project paths stay on the computer.

## What the light means

| Display | Meaning |
| --- | --- |
| Purple **Working** | An Agent is handling a turn, including tool execution. |
| Amber **Needs you** | A session is waiting for approval or input. This takes priority over other sessions. |
| Green **Turn complete** | A turn finished normally. The signal lasts up to 90 seconds. |

When the Agent exposes a tool completion event, the matching tool clears its
wait. An approval may continue to show as waiting until that event arrives.
When the desktop relay disconnects, the display clears its last relay status
after about 50 seconds. Sessions that end normally clear their local state.

Use **Device Overview → Device name** to rename an individual display.
Firmware 0.4.10 saves that name locally when it next syncs. Use **Placement**
for independent notes such as where the display is currently set up.

[Claude Code Hooks](https://code.claude.com/docs/en/hooks) ·
[Codex Hooks](https://learn.chatgpt.com/docs/hooks)
