import re
import aiohttp
import discord

ERRORS = (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError)


async def get(token, path, **params):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
        async with session.get("https://api.themoviedb.org/3/" + path, params=params,
                               headers={"Authorization": f"Bearer {token}"}) as response:
            response.raise_for_status()
            return await response.json()


async def search(token, query):
    data = await get(token, "search/movie", query=query, include_adult="false")
    return [f for f in data["results"] if not f.get("adult")]


def label(film):
    year = (film.get("release_date") or "")[:4] or "Year unknown"
    return f"{film['title'][:84]} ({year})"


async def lookup(token, query):
    match = re.fullmatch(r"tmdb:([0-9]{1,12})", query)
    if match:
        ident = int(match[1])
    else:
        results = await search(token, query)
        if not results:
            return None
        ident = results[0]["id"]
    film = await get(token, f"movie/{ident}", append_to_response="credits,videos,release_dates")
    return None if film.get("adult") else film


def render(film):
    url = f"https://www.themoviedb.org/movie/{film['id']}"
    facts = []
    if film.get("vote_count") and film.get("vote_average") is not None:
        facts.append(f"⭐ {film['vote_average']:.1f}/10")
    minutes = film.get("runtime")
    if minutes:
        facts.append(f"⏱ {minutes // 60}h {minutes % 60:02d}m" if minutes >= 60 else f"⏱ {minutes}m")
    ratings = [r["certification"] for country in film.get("release_dates", {}).get("results", [])
               if country.get("iso_3166_1") == "US" for r in country.get("release_dates", [])
               if r.get("certification")]
    if ratings:
        facts.append("US " + ratings[0])
    card = discord.Embed(title=label(film), url=url, color=0xBBA6F8,
                         description="  •  ".join(facts) or None)
    card.set_author(name="☾  THE MIDNIGHT REEL")
    credits = film.get("credits", {})
    directors = [p for p in credits.get("crew", []) if p.get("job") == "Director"]
    for name, people in [("Genres", film.get("genres", [])), ("Director", directors),
                         ("Starring", credits.get("cast", [])[:3])]:
        names = ", ".join(p["name"] for p in people)
        if names:
            card.add_field(name=name, value=names[:512], inline=name != "Starring")
    summary = film.get("overview") or "No synopsis available."
    card.add_field(name="Synopsis", value=summary if len(summary)<=1024 else summary[:1023]+"…", inline=False)
    if film.get("poster_path"):
        card.set_thumbnail(url="https://image.tmdb.org/t/p/w342" + film["poster_path"])
    if film.get("backdrop_path"):
        card.set_image(url="https://image.tmdb.org/t/p/w780" + film["backdrop_path"])
    card.set_footer(text="This product uses the TMDB API but is not endorsed or certified by TMDB.")
    view = discord.ui.View(timeout=180)
    videos = film.get("videos", {}).get("results", [])
    for v in sorted(videos, key=lambda item: not item.get("official")):
        if v.get("site") == "YouTube" and v.get("type") == "Trailer" and re.fullmatch(r"[\w-]{11}", v.get("key") or ""):
            view.add_item(discord.ui.Button(label="▶ Trailer", url="https://www.youtube.com/watch?v="+v["key"]))
            break
    view.add_item(discord.ui.Button(label="View on TMDB", url=url))
    return card, view
