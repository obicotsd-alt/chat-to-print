<p align="center">
  <img src="docs/images/banner.png" alt="Chat to Print: describe a part, see it in 3D, print it on your Bambu Lab printer" width="100%">
</p>

<p align="center">
  <a href="https://github.com/obicotsd-alt/chat-to-print/actions/workflows/test.yml"><img src="https://github.com/obicotsd-alt/chat-to-print/actions/workflows/test.yml/badge.svg?branch=main" alt="Test status"></a>
</p>

<p align="center">
  <a href="#quick-start"><b>Quick start</b></a> ·
  <a href="#choose-your-ai">Choose your AI</a> ·
  <a href="#printers-and-profiles">Printers</a> ·
  <a href="#printing">Printing</a> ·
  <a href="#if-something-goes-wrong">Help</a> ·
  <a href="#settings">Settings</a> ·
  <a href="#security-and-privacy">Security</a>
</p>

Design 3D-printable parts by chatting with Claude, with no CAD skills needed. Chat to Print runs in Docker on your own server, and you use it from a browser on any computer, tablet or phone on your network.

> [!IMPORTANT]
> **This project isn't finished and is still being tested.** Expect bugs, missing pieces and changes that may break things. It comes as is, with no guarantees: check every part and its measurements before you print or rely on it, and [back up](#backing-up) designs you care about.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/desktop-dark.png">
  <img src="docs/images/desktop-light.png" alt="The page: a chat on the left, and the battery holder it designed in 3D on the right, with two versions below" width="100%">
</picture>

## How it works

<table>
  <tr>
    <th width="33%">1. Describe it</th>
    <th width="33%">2. Check and change it</th>
    <th width="33%">3. Slice and print it</th>
  </tr>
  <tr>
    <td><img src="docs/images/step-describe.png" alt="A chat message asking for a battery holder, and the reply"></td>
    <td><img src="docs/images/step-measure.png" alt="Two holes selected on the model, 19 mm apart"></td>
    <td><img src="docs/images/step-slice.png" alt="The slicing window with print time, weight and a print button"></td>
  </tr>
  <tr>
    <td valign="top">Say what you need and any sizes that matter. The model appears in 3D.</td>
    <td valign="top">Measure it, click a spot, and say what to change: "make this hole 6 mm".</td>
    <td valign="top">Your server slices it. Open the result in Bambu Studio and press Print.</td>
  </tr>
</table>

## What you can do

- **Start from a photo.** Include a ruler or a known measurement for scale.
- **Start from a model.** Attach a 3MF, STL, STEP, OBJ, PLY, OFF or GLB file to change it, or to fit something to it.
- **Measure anything.** Pick corners, edges, circles and faces to get lengths, diameters, areas, distances and angles.
- **Go back at any time.** Every change is kept as a version, and you can carry on from any of them.
- **Get warned.** Parts that are too big for your printer, have gaps or float in mid-air are pointed out before you print.
- **Edit it yourself.** Take any version into Fusion, Tinkercad or another CAD program, and [bring it back](#editing-in-a-cad-program) as the next version.
- **Pick your AI.** Chat to Print is built for Claude, through your plan or an API key. You can also try a model on your own network, which is experimental.

## Quick start

**You need:**

- A 64-bit Intel or AMD computer to act as the server, with about 8 GB of memory and 10 GB of free disk space. ARM machines such as a Raspberry Pi won't work, because Bambu Studio has no ARM version for Linux.
- [Docker Engine with Compose](https://docs.docker.com/engine/install/).
- [An AI to use](#choose-your-ai).
- A Bambu Lab printer (A1, P1, P2, P3, X1, X2, H2 or H3 series), and Bambu Studio on the computer you print from.

**1. Download it**

```bash
git clone https://github.com/obicotsd-alt/chat-to-print.git
cd chat-to-print
cp .env.example .env
```

**2. Add your details**

Open the settings file with `nano .env` and fill in:

| Setting | What to enter |
|---|---|
| `APP_PASSWORD` | A password you make up, at least 8 characters. You'll use it to sign in. |
| `CLAUDE_CODE_OAUTH_TOKEN` **or** `ANTHROPIC_API_KEY` | Your [Claude plan token or API key](#choose-your-ai). Leave both empty to use only a local AI, which is [experimental](#choose-your-ai). |

**3. Start it**

```bash
docker compose up -d --build
```

The first start takes several minutes. Then open `http://<server address>:8080` and sign in.

**Try this first:** *"A desk holder for 6 AA batteries, with AA on the front"*

> [!TIP]
> To update later, run `git pull && docker compose up -d --build`. Your designs are kept.

## Choose your AI

**Chat to Print is made to be used with Claude.** Local AI is an experimental extra.

| | Best for | Cost | Set up |
|---|---|---|---|
| **Claude plan** | People who already have Pro, Max or higher | Counts toward your plan's limits | In `.env` |
| **Claude API key** | Sharing the site with other people | Billed by use | In `.env` |
| **Local AI** (experimental) | Trying a model on your own network | Free, on your own hardware | On the page |

> [!WARNING]
> Local AI hasn't been extensively tested, and there are no guarantees about how well or how fast it works. Results depend on the model and your hardware. Expect weaker designs than from Claude, and check every part before you print it.

Switch at the top right of the page at any time. The switch applies to everyone using the site, from the next message on.

<details>
<summary><b>Set up a Claude plan</b></summary>
<br>

1. On any computer with [Claude Code](https://code.claude.com/docs/en/setup), run `claude setup-token` and approve it in the browser.
2. Put the token it prints in `.env` as `CLAUDE_CODE_OAUTH_TOKEN`. It lasts a year.
3. Run `docker compose up -d`.

Messages share your plan's normal limits with claude.ai. This is for your own use only: Anthropic doesn't allow sharing a plan, so use an API key if other people will use the site.

</details>

<details>
<summary><b>Set up a Claude API key</b></summary>
<br>

1. Create a key at [platform.claude.com](https://platform.claude.com), and set a monthly spend limit there too.
2. Put it in `.env` as `ANTHROPIC_API_KEY`.
3. Run `docker compose up -d`.

API use is billed separately from a Claude plan. If you fill in both, the plan is used until you switch.

</details>

<details>
<summary><b>Set up a local AI (experimental)</b>: LM Studio, Ollama, Unsloth and others</summary>
<br>

This is meant to work with anything that offers the OpenAI chat API, but only a few models have been tried.

1. On the computer with the model, start its server and let it accept connections from your network:

   | App | What to do | Usual port |
   |---|---|---|
   | **LM Studio** | In *Developer*, start the server and turn on *Serve on Local Network* in its settings | 1234 |
   | **Ollama** | Set `OLLAMA_HOST=0.0.0.0` | 11434 |
   | **Unsloth** | In *Settings > API > Remote & LAN*, press *Start* under *LAN access*, and create an API key | 8888 |

2. Allow that port through the computer's firewall, for your home network only.
3. Load a model that supports **tool use**, with a context length of at least 16,000 tokens. 32,000 is better, and the usual default of 4,096 is too short. A model that also sees pictures can use your photos and check its own designs.
4. On the page, choose *Local AI* at the top right, enter the address, such as `http://192.168.1.50:1234`, and the key if there is one, then pick the model.

Small models struggle most. If a part doesn't come out right, switch to Claude.

</details>

## Printers and profiles

The first time you sign in, tick the Bambu Lab printers you have and their nozzle sizes. For each one, choose:

- **Bambu's stock profiles.** They're included, so there's nothing to download.
- **Only your own profiles.** Upload at least one process and one filament profile for that printer, or you won't be able to slice.

You can also use both together. To get your own profiles, choose **File > Export > Export Preset Bundle** in Bambu Studio, then **Upload profiles** on the page. It takes `.bbscfg`, `.bbsflmt`, `.zip` and `.json` files. Scripts that run after slicing are left out.

If you have more than one printer, pick the one to design for there or in the **Slice & print** window. To change anything later, open **Designs > Printers and profiles**. These choices apply to everyone using the site.

## Printing

1. Press **Slice & print**, choose the filament and quality, and press **Slice**.
2. Press **Print: open in Bambu Studio**.
3. Bambu Studio warns that the file isn't from a trusted site, because it comes from your own server. Choose **Yes**.
4. Print as usual. Bambu Cloud and Bambu Handy keep working.

> [!NOTE]
> **On a phone or tablet** you can design, measure and slice, but the last step needs a computer with Bambu Studio. You can also download the sliced file and send it to that computer.

Real prints have only been tried on a **P1S** so far. The other printers use Bambu's own profiles, but check the first few prints closely.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-dark.png">
    <img src="docs/images/phone-light.png" alt="The same design on a phone" width="280">
  </picture>
</p>

## Editing in a CAD program

Press **Download & edit** under the model and pick the file for your program:

| Program | File | What you get |
|---|---|---|
| Fusion, FreeCAD, Onshape and similar | STEP | A true solid with exact faces and holes |
| Tinkercad | STL | One solid shape to cut, join and resize |
| To keep, or to start from an older version | ZIP | Every version, its script with the main sizes, and a list of what changed |

When you're done, export your part (STEP is best), press **Download & edit** again, and choose **Add your edited file**. It becomes the next version, so you can slice it, go on in the chat, or go back.

> [!NOTE]
> A STEP file holds the finished shape, not the steps that made it, so there are no sketches or timeline to edit. A version that started as a mesh, such as an STL, has no STEP file. Ask in the chat to rebuild it as an exact solid first.

## Backing up

Open **Designs** and press **Back up all**. You get one ZIP with every design, version, photo and chat, and no passwords or keys. Keep it somewhere other than the server.

To bring designs back, or move them to a new server, press **Restore a backup** in the same place. It adds the designs that are missing and never changes the ones already there. Sliced files aren't included, so slice again when you need one.

## If something goes wrong

| Problem | What to try |
|---|---|
| Nothing opens when you press Print | On Windows, install Bambu Studio with its installer, because the zip version doesn't set up these links. On Linux, register the AppImage for `bambustudio://` links. Or download the sliced file and open that. |
| Bambu Studio stays on *Importing Model* | Finish its first-time setup, including the network plug-in. |
| A different slicer opens | It has taken over the links. Download the sliced file and open it in Bambu Studio. |
| The page doesn't load | Run `docker compose ps` to see whether both parts are running, and `docker compose logs --tail 50` to see why not. |

Still stuck? [Open an issue](https://github.com/obicotsd-alt/chat-to-print/issues) and say what you did and what you saw. Leave out your password, token and keys.

## Settings

Everything is in `.env`. After a change, run `docker compose up -d`.

| Setting | What it does | Default |
|---|---|---|
| `PORT` | The port the page uses | `8080` |
| `CLAUDE_USE` | Which Claude to start with if both are filled in: `plan` or `api` | `plan` |
| `CLAUDE_MODEL` | The Claude model for new designs | `claude-opus-5-6` |
| `CLAUDE_EFFORT` | `low` (cheaper), `medium` or `high`, for new designs | `medium` |
| `PRINTER_PROFILE` | Your printer | `Bambu Lab P1S 0.4 nozzle` |
| `PROCESS_PROFILE` | Print quality | `0.20mm Standard @BBL X1C` |
| `FILAMENT_PROFILE` | Filament | `Generic PLA` |
| `PLATE` | Build plate | `Textured PEI Plate` |

Spell the last four exactly as Bambu Studio does.

The last four are only starting points. What you choose [on the page](#printers-and-profiles) comes first.

> [!WARNING]
> Your designs live in the `chat-to-print_designs` Docker volume. `docker compose down -v` deletes them for good, so [back up](#backing-up) first.

## Security and privacy

**Keep it on your home network.** It has one shared password and no encryption, so don't forward its port to the internet. To use it away from home, connect through a VPN such as Tailscale.

- **What leaves your server:** with Claude, your messages, photos and pictures of the models go to Anthropic. With a local AI, they stay on your network.
- **Your keys:** treat the plan token and API key in `.env` like passwords, and never share or commit that file.

<details>
<summary><b>How the parts are kept apart</b></summary>
<br>

```mermaid
flowchart LR
    B["Your browser"] <--> A["app<br>page, chat, saved designs"]
    A <--> C["Claude or your local AI"]
    A <--> W["worker<br>builds models, slices"]
    A -. "sliced file" .-> S["Bambu Studio<br>on your computer"]
    S --> P["Printer"]
```

The AI writes a small program for each model. These run in the `worker` container, which has no internet, no keys and no saved designs, and each has time and memory limits.

With a Claude plan, Claude Code runs in the `app` container without its own tools. It can't run commands or open files there, and can only use this app's design tools. Your claude.ai privacy settings apply.

</details>

## For developers

| Folder | What's in it |
|---|---|
| [`app/`](app) | The web server, the page and the AI connections |
| [`worker/`](worker) | Building models with [build123d](https://github.com/gumyr/build123d), and slicing with Bambu Studio |
| [`tests/`](tests) | Browser tests, with a stand-in for Claude |

GitHub builds the containers on every push and tests them in a real browser. The tests need no API key. They don't cover the quality of real designs, or Bambu Studio opening the link.

## License

**Free for personal, noncommercial use. Commercial use is not allowed.**

You can use, change and share it for noncommercial purposes under the [PolyForm Noncommercial License 1.0.0](LICENSE), as long as you pass on the license and its copyright notice. The license also counts use by charities, schools and government bodies as noncommercial.

Bambu Studio and the other tools it downloads have their own licenses.

---

<sub>An independent project, not affiliated with or endorsed by Bambu Lab or Anthropic. AI designs can be wrong: check them before you print, and don't rely on them where a failure could hurt someone.</sub>
