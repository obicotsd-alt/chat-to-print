# Chat to Print

Describe a part in a chat, watch it appear in 3D, measure it, ask for changes, then slice it for a Bambu Lab printer. It runs in Docker on your own server, and works from any phone or computer on your network.

- **Chat:** say what you want, or attach a photo with a measurement in it, or a 3D model to change, use as a starting point or fit something to (3MF, STL, STEP, OBJ, PLY, OFF, GLB).
- **Versions:** every change is kept as a button under the model. Open an old one and carry on from there.
- **Measure:** pick corners, edges, circles and faces for lengths, diameters, areas, distances and angles. What you pick also goes along with your next message, so "make this hole 6 mm" works.
- **Slice & print:** Bambu Studio's own slicer runs on the server. *Print* opens the sliced file in Bambu Studio on your computer, and you press Print there, so Bambu Cloud and Bambu Handy keep working as usual.

## Set up

You need a 64-bit Intel or AMD machine (Bambu Studio has no ARM build for Linux) with about 8 GB of memory and 10 GB of disk, [Docker Engine with Compose](https://docs.docker.com/engine/install/ubuntu/), and a [Claude API key](https://platform.claude.com). The API is billed by use, separately from a claude.ai plan.

```bash
git clone https://github.com/obicotsd-alt/chat-to-print.git
cd chat-to-print
cp .env.example .env
nano .env                      # add your API key and choose a password
docker compose up -d --build   # several minutes the first time
```

Then open `http://<server address>:8080`.

To update: `git pull && docker compose up -d --build`. Designs live in the `chat-to-print_designs` volume and survive updates. `docker compose down -v` deletes them.

## Printing

Click *Print: open in Bambu Studio* on a computer that has it installed. It says the file isn't from a trusted site, because it comes from your server: choose Yes. The sliced file opens, and you print it as usual.

If nothing opens, use *Download the sliced file* and open that. On Linux, the AppImage has to be registered for `bambustudio://` links first. On a computer with several slicers, another one may have taken those links over.

## Settings

All in `.env`: the port, the Claude model and effort, and the default printer, quality, filament and plate. After a change, run `docker compose up -d`. The instructions Claude gets assume a P1S with a 0.4 mm nozzle. For another printer, also edit the printing rules in `app/agent.py`.

## Security

Keep it on your home network. It has one shared password and plain HTTP, so don't forward its port to the internet. For access away from home, use a VPN such as Tailscale.

Claude writes a small program for each model. These run in the `worker` container, which has no internet, no API key and no saved designs, and each has time and memory limits.

Your messages and photos, and pictures of the models, are sent to Anthropic's API. Everything else stays on your server.

## Tests

GitHub builds the containers on every push and uses them in a real browser, with a stand-in for Claude (`tests/fake_claude.py`), so tests need no key. They don't cover the quality of real designs, or Bambu Studio opening the link.
