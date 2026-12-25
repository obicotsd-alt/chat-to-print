# Chat to Print

Describe a part in a chat, watch it appear in 3D, measure it, ask for changes, then slice it for a Bambu Lab printer. It runs in Docker on your own server, and works from any phone or computer on your network.

- **Chat:** say what you want, or attach a photo with a measurement in it, or a 3D model to change, use as a starting point or fit something to (3MF, STL, STEP, OBJ, PLY, OFF, GLB).
- **Versions:** every change is kept as a button under the model. Open an old one and carry on from there.
- **Measure:** pick corners, edges, circles and faces for lengths, diameters, areas, distances and angles. What you pick also goes along with your next message, so "make this hole 6 mm" works.
- **Slice & print:** Bambu Studio's own slicer runs on the server. *Print* opens the sliced file in Bambu Studio on your computer, and you press Print there, so Bambu Cloud and Bambu Handy keep working as usual.

## Set up

You need a 64-bit Intel or AMD machine (Bambu Studio has no ARM build for Linux) with about 8 GB of memory and 10 GB of disk, [Docker Engine with Compose](https://docs.docker.com/engine/install/ubuntu/), and an AI. Use any of these, and switch between them at the top right of the page:

- **Your own Claude plan** (Pro, Max or higher). The app runs Claude Code on your server, signed in as you, and messages count toward your plan's normal limits, shared with claude.ai. On any computer with [Claude Code](https://code.claude.com/docs/en/setup), run `claude setup-token`, approve it in the browser, and put the token it prints in `.env` as `CLAUDE_CODE_OAUTH_TOKEN`. It lasts a year. This is for your own use only: Anthropic doesn't allow sharing a plan, so if other people will use the site, use an API key.
- **A [Claude API key](https://platform.claude.com)**, billed by use and separate from a plan. Put it in `.env` as `ANTHROPIC_API_KEY`.

- **A model on another computer on your network**, in Unsloth, LM Studio, Ollama or anything else with the OpenAI chat API. See [Local AI](#local-ai).

The switch applies to everyone using the site, from the next message on. Existing designs carry on with whichever AI you choose. If a token and a key are both filled in, the plan is used until you switch.

```bash
git clone https://github.com/obicotsd-alt/chat-to-print.git
cd chat-to-print
cp .env.example .env
nano .env                      # add your plan token or API key, and choose a password
docker compose up -d --build   # several minutes the first time
```

Then open `http://<server address>:8080`.

To update: `git pull && docker compose up -d --build`. Designs live in the `chat-to-print_designs` volume and survive updates. `docker compose down -v` deletes them.

## Local AI

1. On the computer with the model, start its server and let it accept connections from the network. In LM Studio: *Developer*, start the server, and turn on *Serve on Local Network* in its settings. In Unsloth: *Settings > API > Remote & LAN*, press *Start* under *LAN access*, and create an API key. For Ollama: set `OLLAMA_HOST=0.0.0.0`. Allow the port (LM Studio 1234, Unsloth usually 8888, Ollama 11434) through that computer's firewall, for your home network only.
2. Load a model that supports **tool use**, with a context length of at least 16,000 tokens (32,000 is better). The usual default of 4,096 is too short. A model that also sees pictures can use your photos and check its own designs.
3. On the page, choose *Local AI* at the top right, enter the address, such as `http://192.168.1.50:1234`, and the key if it has one, and pick the model.

Your messages and photos then stay on your network. Expect weaker designs than from Claude, especially from small models: check the measurements before you print.

## Printing

Click *Print: open in Bambu Studio* on a computer that has it installed. It says the file isn't from a trusted site, because it comes from your server: choose Yes. The sliced file opens, and you print it as usual.

On Windows, Bambu Studio's installer sets up these links; the zip version doesn't. If it stays on *Importing Model*, finish Bambu Studio's first-time setup, including its network plug-in, which Bambu Cloud printing needs too. If nothing opens, use *Download the sliced file* and open that. On Linux, the AppImage has to be registered for `bambustudio://` links first. On a computer with several slicers, another one may have taken those links over.

## Settings

All in `.env`: the port, the Claude model and effort, and the default printer, quality, filament and plate. After a change, run `docker compose up -d`. The instructions Claude gets assume a P1S with a 0.4 mm nozzle. For another printer, also edit the printing rules in `app/agent.py`.

## Security

Keep it on your home network. It has one shared password and plain HTTP, so don't forward its port to the internet. For access away from home, use a VPN such as Tailscale.

Claude writes a small program for each model. These run in the `worker` container, which has no internet, no token or API key and no saved designs, and each has time and memory limits.

With a plan, Claude Code runs in the `app` container without its own tools: it can't run commands or open files there, only use this app's design tools. The token in `.env` gives access to your plan, so treat it like a password.

Your messages and photos, and pictures of the models, are sent to Anthropic, unless you use a local AI. With a plan, your claude.ai privacy settings apply to them. Everything else stays on your server.

## Tests

GitHub builds the containers on every push and uses them in a real browser, with a stand-in for Claude (`tests/fake_claude.py`), so tests need no key. They don't cover the quality of real designs, or Bambu Studio opening the link.
