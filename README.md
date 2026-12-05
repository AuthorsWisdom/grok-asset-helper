# grok-asset-helper

Command line tool that asks the xAI Grok API for placeholder game assets: NPC dialogue, item and quest text, a room layout, and a sprite. The text comes back as JSON, and from that JSON the tool writes Ink, Yarn Spinner, an ASCII grid, and a Tiled map. Sprites are generated, then scaled down to pixel art on your machine.

It is for filling a scene while the real art and writing are still ahead. The lines and pictures are placeholders.

Christopher Espinoza, Seven Swords Productions.
[AuthorsWisdom](https://github.com/AuthorsWisdom) on GitHub.

[gbc-tile-packer](https://github.com/AuthorsWisdom/gbc-tile-packer) checks and packs Game Boy and Game Boy Color PNGs. `sprite --gbc` writes a PNG that checker can read. The two programs do not share code.

## Install

Python 3.10 or newer.

```bash
git clone https://github.com/AuthorsWisdom/grok-asset-helper.git
cd grok-asset-helper
pip install .
```

`pipx install .` installs the `grok-asset-helper` command without touching the rest of a Python install. From a checkout, `python -m grok_asset_helper` is the same command.

```bash
pip install -e ".[dev]"
python -m pytest
```

## API key

Create a key the way the [xAI quickstart](https://docs.x.ai/developers/quickstart) describes, then export it:

```bash
export XAI_API_KEY=your-key
```

The key is read only from `XAI_API_KEY`. There is no flag for it, so it does not land in your shell history, and the tool does not write it into the files it creates. Do not commit a key. A local `.env` is gitignored, but this program does not load `.env` for you.

## What a command calls

Dialogue and levels use the [Responses API](https://docs.x.ai/developers/model-capabilities/text/generate-text): `POST https://api.x.ai/v1/responses` with model `grok-4.7`. The request asks for [structured JSON](https://docs.x.ai/developers/model-capabilities/text/structured-outputs), sets `store` to false so the prompt is not kept on the server for 30 days, and sets reasoning effort to `low`. The model's own default is `high`. `--effort` can raise it. `--max-output-tokens` caps the reply, and that cap includes reasoning tokens.

Sprites use [image generation](https://docs.x.ai/developers/model-capabilities/images/generation): `POST https://api.x.ai/v1/images/generations` with model `grok-imagine-image-2.0`. The request asks for `b64_json` (the URLs the API returns are temporary), `aspect_ratio` `1:1`, `quality` `low`, and `resolution` `1k`. `--quality` and `--resolution` change those.

`--model` overrides the model name. `--api-base` overrides the API root, which defaults to `https://api.x.ai/v1`.

Each command prints the token counts, or the image cost, that the API reported. That line goes to stderr. The asset goes to stdout or to the files named below.

## Dialogue, items, and quests

```bash
grok-asset-helper dialogue "a miller who will not go down into the dry well"
grok-asset-helper dialogue "a rusty key to the mill" --kind item -o key.json
grok-asset-helper dialogue "bring the miller proof you went below" --kind quest --format ink
```

`--kind` is `dialogue` (the default), `item`, or `quest`. `--format` is `json` (the default), `ink`, or `yarn`. Without `-o`, the text is printed. With `-o`, it is written to that path.

The model returns JSON. Ink and Yarn Spinner are rendered locally from that JSON, so a bad knot cannot sneak in from the model. The Ink subset is a comment, a knot, bracketed choices, and `-> END`. The Yarn subset is a node, `->` options, `<<jump>>`, and `<<stop>>`. The opening dialogue knot is `start`.

### Example (a fixture, not a live API response)

`examples/well.ink` is the Ink for a hand-written tree. The same tree is in `examples/well.json` and `examples/well.yarn`. The tests render it again and compare.

```ink
// The Dry Well
// speaker: Mara

=== start ===
The well's been dry since the thaw. I hear water under the mill, but I won't go down there.
* [Offer to look under the mill] -> mill
* [Leave her to the buckets] -> END

=== mill ===
There's a grate in the wheel pit. If you bring me a coin from the dark, I'll know you went.
-> END
```

An item, from `examples/item.json`:

```json
{
  "kind": "item",
  "name": "Rusty Key",
  "summary": "A small iron key, pitted with rust.",
  "description": "It still turns, if you lean on it.",
  "flavor": "The mill door, if the lock isn't new."
}
```

A quest in Ink is `examples/quest.ink`. The first stage is the entry knot. Rewards are lines on the last stage.

## Levels

```bash
grok-asset-helper level "a mill cellar with a chest and a puddle" --width 16 --height 12 -o out/cellar
```

That writes four files from one JSON object:

| File | What it is |
| --- | --- |
| `cellar.json` | Name, size, legend, rows, and a one-line note |
| `cellar.txt` | The same grid as ASCII, with the legend above it |
| `cellar.tmj` | A Tiled map, JSON format version 1.10, one orthogonal tile layer |
| `cellar.tileset.png` | A solid-color strip the map references. Tiled looks for it beside the `.tmj` |

The glyphs are fixed:

| Glyph | Meaning |
| --- | --- |
| `#` | wall |
| `.` | floor |
| `D` | door |
| `C` | chest |
| `S` | stairs |
| `~` | water |
| `*` | one marker, such as where the player starts |

Width and height are cells, from 4 to 64. The default is 16 by 12. `--tile-size` is the Tiled tile in pixels, from 8 to 64, default 16. Use 8 when the cells should line up with Game Boy tiles. `--name` replaces the name the model picked. Without `-o`, the files are written in the current directory under a slug of the room name.

The checked-in cellar uses 8px tiles. It is a fixture, built by the same writer the command uses, not a response from the API.

```text
Mill Cellar 6x5
# wall
. floor
D door
C chest
S stairs
~ water
* marker

######
#D..C#
#....#
#.*S~#
######

A chest sits across from the stairs, and the water is only a puddle.
```

## Sprites

```bash
grok-asset-helper sprite "a small gold coin" -o coin.png
grok-asset-helper sprite "a sprout" --size 32 --palette pico-8 -o sprout.png
grok-asset-helper sprite "a small gold coin" --gbc --size 16 -o coin.png
```

The image API draws a picture on a magenta field. The tool then:

1. Knocks out a flat border, and any magenta connected to that border. `--keep-background` skips this.
2. Scales to a square with nearest-neighbor. `--size` is 8 to 256, default 32.
3. Optionally snaps colors to the PICO-8 palette or to four greens (`--palette pico-8` or `--palette gameboy`).

`--gbc` is the Game Boy Color path. The size must be a multiple of 8. The picture is padded to an 8×8 grid and reduced to four indexes: transparent, plus three opaque colors. Alpha below 128 is transparent, which is the same cutoff `gbc-tile-packer` uses for object color 0. Opaque colors are stored as the 8-bit expansion of a 5-bit channel, where 0 stays 0 and 31 becomes 255, so a later check does not have to round them. One palette covers the whole sprite, which keeps every 8×8 cell inside the three-opaque-color tile limit. A sheet of many characters would need to be split by hand.

```bash
gbc-tile-packer check coin.png --kind sprite
```

The picture below is a disc drawn in code and run through that quantizer. It is not an image from the API.

![A 16 by 16 coin, two golds on transparent, from the Game Boy Color quantizer](examples/coin.png)

## Costs

Prices below are from the xAI docs as of 5 December 2026. Read [the models page](https://docs.x.ai/developers/models) before a batch. They move.

`grok-4.7`, when the prompt is under 200,000 tokens:

| | Per 1M tokens |
| --- | --- |
| Input | $2.00 |
| Cached input | $0.50 |
| Output | $6.00 |

A prompt that reaches 200,000 tokens is billed at double those rates for every token in the request. Output tokens include reasoning. One thousand output tokens at $6 per million is $0.006, so a short dialogue is cents, not dollars, unless reasoning runs long. The usage line on stderr is the count that was billed. `--effort low` is the default here because a placeholder does not need the model's high-effort default.

`grok-imagine-image-2.0` is listed at $0.04 per image on the models page. The [November 2026 quality note](https://docs.x.ai/developers/migration/imagine-image-quality-nov-2) is more specific: low quality is $0.04 at 1k and $0.06 at 2k, and you pay for the quality that was actually served. This tool sends `quality: low` and `resolution: 1k` unless you change them. `auto` currently serves low for a new image, but pinning `low` means a later change to `auto` does not change the bill. When the response includes `cost_in_usd_ticks`, the command prints that cost. Ticks are 1e-10 USD.

## Exit status

| Exit | Meaning |
| --- | --- |
| 0 | The asset was written. |
| 1 | The API failed, or the JSON did not match the shape this tool accepts. |
| 2 | The command or the environment is wrong. A missing `XAI_API_KEY` is this status. |

A room with two `*` markers, a dialogue link to a missing node, or a Game Boy Color size that is not a multiple of 8 is refused. The tool does not quietly repair the model's grid.

## Development

```bash
pip install -e ".[dev]"
python -m pytest
```

The tests do not call the network. They mock the HTTP client and compare output to the fixtures in `tests/fixtures` and `examples`. GitHub Actions runs the same suite on Python 3.10 and 3.12.

## License

MIT. See [LICENSE](LICENSE).
