"""Build an immutable local editorial study, with no source-repo or hosting writes."""

# ruff: noqa: E501 -- HTML templates and exact user feedback are intentionally verbatim.

import argparse
import base64
import hashlib
import html
import io
import json
import os
import shutil
import threading
from pathlib import Path
from urllib.request import urlopen

from arts import PALETTE, arena, player, prop
from PIL import Image

from portfolio_agent.art_generation import generate_artwork
from portfolio_agent.artwork import ArtworkLibrary
from portfolio_agent.config import AgentConfig
from portfolio_agent.database import LocalDatabase
from portfolio_agent.feedback import FeedbackMemory, Preference
from portfolio_agent.pixel_drawing import PixelDrawing
from portfolio_agent.preview_server import TYPES, snapshot_server
from portfolio_agent.visual_memory import VisualMemory

REPO = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).resolve().parent
RUNTIME = REPO / ".portfolio-agent/dashboard-live-pilot"
PROJECT = "cbertrand451/illini-basketball-dashboard"
REVISION = "57ac4bf8d470699b46ad964e75baedcd0519608c"
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/pixelifysans/PixelifySans%5Bwght%5D.ttf"
LICENSE_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/pixelifysans/OFL.txt"


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def feedback():
    config = AgentConfig.load(RUNTIME / "config.json")
    memory = FeedbackMemory(config, LocalDatabase(config.state_path))
    directions = [
        (
            None,
            "visual",
            "subject_first",
            "The subject of the project supplies its themes. Dashboard is a presentation format, not a theme. Avoid a generic technical desk for every project.",
        ),
        (
            None,
            "visual",
            "source_palette",
            "Look for colors defined in the source repository first and use them in the art and page. When no colors are defined, use artistic judgment.",
        ),
        (
            None,
            "layout",
            "human_story_flow",
            "Use a human-focused, interactive story with a large pixel-art hero and varied illustrated chapters throughout. Avoid conventional top-right page navigation and a single illustration above static website sections.",
        ),
        (
            None,
            "writing",
            "readability",
            "Use Pixelify Sans, the font in the Illini basketball story study, as the normal font across all project pages: body copy, buttons and supporting text. Maintain semantic text, contrast and accessibility.",
        ),
        (
            None,
            "interaction",
            "whole_page_motion",
            "Use many purposeful movable pixel components throughout the page, with keyboard/touch interaction, pause and reduced-motion support. Reading must never depend on completing game controls.",
        ),
        (
            None,
            "layout",
            "project_individuality",
            "Choose each project's own layout, story structure and components. The basketball trail belongs to the Illini project. Other projects do not need a trail; when a trail fits, its form can differ.",
        ),
        (
            PROJECT,
            "interaction",
            "motion_continuity",
            "The user likes all current motion. Preserve the exact dribble timing, bounce positions, scroll-follow behavior and ambient interactions while correcting sprite anatomy and ball edges.",
        ),
        (
            PROJECT,
            "visual",
            "project_themes",
            "UIUC, Fighting Illini and basketball are the actual themes. Use the source orange #FF5F05 and navy #13294B, with source blue #1D58A7 and gold #FCB316 as accents. This overrides the old cozy desk direction.",
        ),
        (
            PROJECT,
            "layout",
            "basketball_journey",
            "A pixel basketball player dribbling along a story path can lead through gathering data, preparing records, building player profiles and exploring results. A decorative player is explicitly requested; game mechanics are not.",
        ),
        (
            PROJECT,
            "visual",
            "title_continuity",
            "Retain the existing dimensional title treatment the user likes. Give it a strong hero focus and avoid placing nonpixel typography directly beside it.",
        ),
    ]
    for scope, category, key, value in directions:
        memory.record(
            Preference(
                repository=scope, category=category, key=key, disposition="prefer", value=value
            ),
            memory.history()["revision"],
            apply=True,
        )
    return memory.brief(PROJECT, "case_study"), VisualMemory(REPO / "visual-library").brief(PROJECT)


def export_art(out, brief):
    recipes, provenance = {}, []
    revision = digest(brief.model_dump_json().encode())[:16]
    pieces = {
        "arena": arena(),
        **{key: prop(key) for key in ("collect", "records", "profiles", "map", "hoop")},
    }
    for key, drawing in pieces.items():
        library = ArtworkLibrary(RUNTIME / "story-artwork" / revision / key)
        recipe = drawing.recipe()
        recipes[key] = recipe.model_dump(mode="json")
        image = Image.new("RGBA", (drawing.width, drawing.height))
        for index in range(0, len(drawing.ops), 35):
            chunk = PixelDrawing(
                width=drawing.width,
                height=drawing.height,
                palette=PALETTE,
                frames=(tuple(drawing.ops[index : index + 35]),),
            )
            code = digest(chunk.model_dump_json().encode())[:16]
            record = generate_artwork(
                library,
                key=f"illini-story-{key}-{code}",
                project=PROJECT,
                role="reference",
                prompt=f"Original UIUC basketball story: {key}, transparent recipe layer {index // 35}.",
                style_brief=brief,
                drawing=chunk,
            )
            data = library.get(record.id)[1]
            image.alpha_composite(Image.open(io.BytesIO(data)).convert("RGBA"))
            provenance.append(
                {
                    "scene": key,
                    "layer": index // 35,
                    "artwork_id": record.id,
                    "recipe_sha256": digest(chunk.model_dump_json().encode()),
                }
            )
        image.save(out / "assets" / f"{key}.png")
    sprite = player()
    library = ArtworkLibrary(RUNTIME / "story-artwork" / revision / "player")
    recipes["player"] = sprite.model_dump(mode="json")
    atlas = Image.new("RGBA", (192, 64))
    for index, ops in enumerate(sprite.frames):
        single = PixelDrawing(width=48, height=64, palette=PALETTE, frames=(ops,))
        code = digest(single.model_dump_json().encode())[:16]
        record = generate_artwork(
            library,
            key=f"illini-story-player-{index}-{code}",
            project=PROJECT,
            role="reference",
            prompt=f"Original generic dribbling basketball player, animation frame {index}.",
            style_brief=brief,
            drawing=single,
        )
        data = library.get(record.id)[1]
        atlas.paste(Image.open(io.BytesIO(data)), (index * 48, 0))
        provenance.append({"scene": "player", "frame": index, "artwork_id": record.id})
    atlas.save(out / "assets/player.png")
    write_json(out / "recipes.json", recipes)
    write_json(out / "artwork-provenance.json", provenance)


def build(out):
    out.mkdir(parents=True, exist_ok=False)
    (out / "assets").mkdir()
    brief, references = feedback()
    write_json(out / "style-brief.json", brief.model_dump(mode="json"))
    write_json(out / "visual-memory.json", references)
    approved_path = REPO / "docs/pilot-previews/illini-dashboard-study-v1/approved-wording.json"
    approved = json.loads(approved_path.read_text(encoding="utf-8"))
    copy = approved["wording"]
    write_json(out / "approved-wording.json", approved)
    export_art(out, brief)
    # Preserve title geometry. Only its material palette changes to the source theme.
    title = (approved_path.parent / "assets/title.svg").read_text(encoding="utf-8")
    for old, new in {
        "#131c29": "#081322",
        "#493a35": "#13294B",
        "#a1714c": "#b53c06",
        "#fff0cd": "#fff5df",
        "#e5d7b6": "#ffab72",
        "#c59564": "#FF5F05",
    }.items():
        title = title.replace(old, new)
    (out / "assets/title.svg").write_text(title, encoding="utf-8")
    cache = RUNTIME / "story-font"
    cache.mkdir(exist_ok=True)
    for filename, url in (("pixelify.ttf", FONT_URL), ("OFL.txt", LICENSE_URL)):
        path = cache / filename
        if not path.exists():
            with urlopen(url, timeout=30) as response:
                path.write_bytes(response.read())
        shutil.copyfile(path, out / "assets" / filename)
    for filename in ("story.css", "story.js"):
        shutil.copyfile(SOURCE / filename, out / "assets" / filename)
    script = (out / "assets/story.js").read_bytes()
    integrity = "sha256-" + base64.b64encode(hashlib.sha256(script).digest()).decode()
    csp = f"default-src 'none'; img-src 'self'; font-src 'self'; style-src 'self'; script-src '{integrity}'; connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'"
    head = f'<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="{csp}"><link rel="stylesheet" href="assets/story.css"><script src="assets/story.js" integrity="{integrity}" defer></script>'
    e = html.escape
    tech = "".join(f"<li><b>{e(name)}</b>{e(purpose)}</li>" for name, purpose in copy["technology"])
    page = f"""<!doctype html><html lang="en"><head>{head}<title>Illini Basketball · story study</title></head><body>
<a class="skip" href="#main">Skip to the story</a><button id="motion" class="motion-control" aria-pressed="false">Ⅱ Pause motion</button>
<main id="main"><section class="hero" aria-labelledby="title"><img class="arena" src="assets/arena.png" alt="Original pixel illustration of an orange-and-navy Illinois basketball arena, with a campus skyline, crowd, hardwood court and basket." width="512" height="320"><div class="hero-shade" aria-hidden="true"></div><div class="beam one" aria-hidden="true"></div><div class="beam two" aria-hidden="true"></div>
<div class="hero-tools"><button id="lights" aria-pressed="true">Court lights: on</button></div><div class="hero-flag left" aria-hidden="true">I</div><div class="hero-flag right" aria-hidden="true">I</div><i class="star s1" aria-hidden="true"></i><i class="star s2" aria-hidden="true"></i><i class="star s3" aria-hidden="true"></i>
<div class="hero-title"><p class="ticket">UIUC / FIGHTING ILLINI / BASKETBALL</p><h1 id="title" class="sr">{e(copy["title"])}</h1><img class="title-art" src="assets/title.svg" alt="" aria-hidden="true" width="150" height="80"></div><div class="hero-player sprite" aria-hidden="true"></div>
<div class="hero-bottom"><a class="pixel-button" href="#journey-start">Follow the bounce <span aria-hidden="true">↓</span></a><p class="hero-caption">From the athletics archive to a closer look at the game.</p></div></section>
<section class="journey-intro" id="journey-start"><p class="eyebrow">EVERY RECORD HAS A STORY</p><h2>Illinois basketball.<br>A different way to see it.</h2><p>{e(copy["intro"])}</p></section>
<div class="journey"><svg class="court-route" aria-hidden="true"><path class="route-line"></path><path class="route-dashes"></path></svg><div class="route-player sprite" aria-hidden="true"></div>
<section class="court-stop" id="gather" aria-labelledby="gather-title"><div class="story-copy clipboard"><div class="chapter"><span>01</span> GATHER THE GAME</div><h2 id="gather-title">It starts with<br>the source.</h2><p>Before there is anything to explore, the basketball records have to be collected.</p><p>Python scrapers gather statistics, rosters, player profiles and history from Fighting Illini athletics pages.</p><button class="pixel-button" data-reveal aria-controls="source-notes" aria-expanded="false">Peek at the collection +</button><div class="source-notes" id="source-notes" hidden><h3>What gets collected?</h3><ul><li>Team and season statistics</li><li>Player biographies and rosters</li><li>Historical program records</li></ul><p>Requests retrieves the pages; BeautifulSoup extracts their records.</p><a href="https://github.com/cbertrand451/Illini-Basketball-Dashboard/tree/{REVISION}/scrapers">See the pinned scrapers ↗</a></div></div><figure class="illustration"><img class="prop" src="assets/collect.png" width="256" height="192" alt="Pixel source sheets arriving in an orange Fighting Illini crate."><span class="scrap-pages" aria-hidden="true"><i></i><i></i><i></i></span><figcaption class="prop-caption">The athletics pages become the raw material.</figcaption></figure></section>
<section class="court-stop reverse" id="records" aria-labelledby="records-title"><div class="story-copy book-copy"><div class="chapter"><span>02</span> BUILD THE RECORDBOOK</div><h2 id="records-title">Give the records<br>a common home.</h2><p>Collected tables need preparation before they can support comparisons. The pipeline cleans and combines them into structured datasets with pandas.</p><div class="book-tags" aria-label="Data preparation steps"><span>Collect</span><span>Clean</span><span>Combine</span></div><details class="source-notes"><summary>Read the data-creation overview</summary><p>{e(copy["data"])}</p></details></div><figure class="illustration"><img class="prop" src="assets/records.png" width="256" height="192" alt="Stacked pixel recordbooks with prepared tables and a basketball."><span class="record-flip" aria-hidden="true"></span><figcaption class="prop-caption">Separate pages. A connected recordbook.</figcaption></figure></section>
<section class="court-stop" id="players" aria-labelledby="players-title"><div class="story-copy locker-copy"><div class="chapter"><span>03</span> MEET THE PLAYERS</div><h2 id="players-title">Put a player<br>at the center.</h2><p>Player profiles connect the people to their basketball records. Explore biographies, season statistics and career views, then follow the questions that interest you.</p><button id="profiles" class="pixel-button" aria-controls="profile-note" aria-expanded="false">Open the profile cards +</button><p id="profile-note" hidden>These are parts of the player experience: who they are, how their seasons compare, and the bigger career picture.</p></div><figure class="illustration"><img class="prop" src="assets/profiles.png" width="256" height="192" alt="Three illustrated Illinois jersey profile cards, with no real player statistics."><div class="profile-stack"><div class="profile-mini"><b>Biography</b>The person</div><div class="profile-mini"><b>Seasons</b>The record</div><div class="profile-mini"><b>Career</b>The arc</div></div><figcaption class="prop-caption">Illustrated categories, not sample player statistics.</figcaption></figure></section>
<section class="court-stop reverse" id="hometowns" aria-labelledby="map-title"><div class="story-copy map-copy"><div class="chapter"><span>04</span> TRACE THE HOMETOWNS</div><h2 id="map-title">The story reaches<br>beyond campus.</h2><p>Where do the players come from? Hometown information adds a geographic way into the program’s story.</p><p>Geopy turns hometown names into locations for geographic exploration.</p><p class="prop-caption">Tap the orange map marker to see how the connection is made.</p></div><figure class="illustration map-stage"><img class="prop" src="assets/map.png" width="256" height="192" alt="Stylized pixel map showing hometown connections to Illinois. Decorative points are illustrative, not actual recruiting locations."><button class="map-hotspot" data-reveal aria-controls="map-note" aria-expanded="false" aria-label="Explain hometown geocoding">+</button><figcaption class="map-note" id="map-note" hidden><b>Hometown → location</b><br>The scraper collects hometown text from player biographies. Geopy geocodes it for mapping. These illustrated pins represent the process; they are not plotted player data.</figcaption></figure></section>
<section class="court-stop" id="explore" aria-labelledby="explore-title"><div class="story-copy explore-copy"><div class="chapter"><span>05</span> TAKE A CLOSER LOOK</div><h2 id="explore-title">Now follow<br>your own question.</h2><p>Compare teams and seasons. Look into a player’s record. Explore program history and recruiting geography.</p><p>The result is an interactive exploratory dashboard, built on the data journey you just followed.</p><ul class="tools" aria-label="Technology and its purpose">{tech}</ul></div><figure class="illustration"><img class="prop" src="assets/hoop.png" width="256" height="192" alt="An orange pixel basketball beside a shaded hoop and net."><figcaption class="prop-caption">The tools serve the basketball questions.</figcaption></figure></section>
</div><section class="end-court"><p class="eyebrow">YOUR TURN ON THE COURT</p><h2>Which part of Illinois basketball<br>will you explore first?</h2><div class="cta-row" style-placeholder="unused"><a class="pixel-button" href="https://illini-basketball.streamlit.app">Explore the dashboard ↗</a><a class="pixel-button secondary" href="https://github.com/cbertrand451/Illini-Basketball-Dashboard">See the source ↗</a></div><a class="card-link" href="card.html">See this project’s collectible card →</a><p class="fine">Illinois basketball. Built for exploration.</p></section>
</main><footer class="local-note">Local visual proposal · not published · new story copy awaiting review</footer></body></html>"""
    page = page.replace(' style-placeholder="unused"', "")
    page = page.replace("UIUC / FIGHTING ILLINI / BASKETBALL</p>", "by Colin Bertrand</p>")
    page = page.replace(
        f"{e(copy['intro'])}</p></section>",
        f'{e(copy["intro"])}</p><a class="pixel-button early-app" href="https://illini-basketball.streamlit.app">Open the live dashboard ↗</a></section>',
    )
    page = page.replace(
        'class="illustration map-stage">', 'class="illustration map-stage"><div class="map-art">'
    )
    page = page.replace(
        'aria-label="Explain hometown geocoding">+</button>',
        'aria-label="Explain hometown geocoding">+</button></div>',
    )
    card = f"""<!doctype html><html lang="en"><head>{head}<title>Illini Basketball · collectible card</title></head><body class="card-body"><a class="skip" href="#main">Skip to card</a><main id="main" class="card-study"><p class="eyebrow">UIUC / ILLINOIS BASKETBALL</p><h1 class="sr">Illini Basketball Dashboard gallery card</h1><a class="collectible" href="index.html" aria-label="Open the Illini Basketball project story"><div class="card-inner"><img class="card-arena" src="assets/arena.png" alt=""><span class="card-kicker">FIGHTING ILLINI</span><img class="card-title" src="assets/title.svg" alt="Illini Basketball Dashboard"><span class="card-open">Take a closer look ↗</span></div></a><p class="card-description">{e(copy["card"])}</p><a href="index.html">Follow the basketball story →</a></main><footer class="local-note">Local visual proposal · not published</footer></body></html>"""
    (out / "index.html").write_text(page, encoding="utf-8")
    (out / "card.html").write_text(card, encoding="utf-8")
    # Exact source snapshots make each study reviewable after the working files evolve.
    shutil.copytree(SOURCE, out / "build-source", ignore=shutil.ignore_patterns("__pycache__"))
    write_json(
        out / "design-brief.json",
        {
            "status": "unreviewed visual proposal",
            "subject": ["UIUC", "Illinois basketball"],
            "experience": "An immersive arena cover followed by a dribbling-player path through an illustrated data story.",
            "source_repository": PROJECT,
            "source_revision": REVISION,
            "palette_evidence": {
                "path": "colors/theme.json",
                "primary": "#FF5F05",
                "secondary": "#13294b",
                "success": "#1d58a7",
                "warning": "#FCB316",
                "muted": "#707372",
            },
            "source_policy": "Read only. The dashboard repository is unchanged.",
            "typography": {
                "font": "Pixelify Sans",
                "source": FONT_URL,
                "license": "assets/OFL.txt",
                "sha256": digest((out / "assets/pixelify.ttf").read_bytes()),
            },
            "title": "Previous title geometry retained; recolored with Illini material ramps.",
            "motion": [
                "4-frame dribble",
                "scroll-follow player",
                "moving source sheets",
                "recordbook glint",
                "banner sway",
                "court lights",
                "map pulse",
                "interactive profile cards",
            ],
            "accessibility": "Semantic text; keyboard and touch buttons; pause and system reduced motion; no required game controls.",
            "new_copy": "Chapter headings, bridges and calls to action are proposed; exact previously approved wording is separately retained.",
            "not_real_data": "No invented player statistics; map pins and generic jerseys are illustrative.",
            "canonical_publication_package": False,
            "design_approved": False,
            "publication_authorized": False,
        },
    )
    files = {
        p.relative_to(out).as_posix(): digest(p.read_bytes()) for p in out.rglob("*") if p.is_file()
    }
    write_json(
        out / "study-receipt.json",
        {
            "contract": "editorial-story-study-v1",
            "files": files,
            "csp": csp,
            "canonical_publication_package": False,
            "design_approved": False,
            "publication_authorized": False,
        },
    )
    print(json.dumps({"output": str(out), "files": len(files), "publication_authorized": False}))


def serve(out):
    receipt = json.loads((out / "study-receipt.json").read_text(encoding="utf-8"))
    payloads = {}
    for name, expected in receipt["files"].items():
        data = (out / name).read_bytes()
        if digest(data) != expected:
            raise ValueError(f"Changed immutable study file: {name}")
        if name in {"index.html", "card.html"} or name.startswith("assets/"):
            payloads[name] = data
    TYPES[".ttf"] = "font/ttf"
    with snapshot_server(payloads, 0, csp=receipt["csp"]) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        write_json(
            RUNTIME / "story-server.json",
            {"url": url, "pid": os.getpid(), "study": str(out), "expires_after_seconds": 7200},
        )
        timer = threading.Timer(7200, server.shutdown)
        timer.daemon = True
        timer.start()
        print(json.dumps({"url": url, "pid": os.getpid()}), flush=True)
        server.serve_forever(poll_interval=0.2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    if args.serve:
        serve(args.output.resolve())
    else:
        build(args.output.resolve())
