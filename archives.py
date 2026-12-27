"""Archive finished screenings and store one editable review and score per attendee."""
import logging
import re
import time
from collections import defaultdict
from statistics import mean

import discord
from discord import app_commands
from discord.ext import tasks

import cards
import screenings as shows

log = logging.getLogger(__name__)
lock = shows.LOCK
SCORES = [n/2 for n in range(2,21)]
retry = {}


def runtime(e):
    if e.get("runtime"):
        return e["runtime"]
    match = re.search(r"⏱\s*(?:(\d+)h\s*)?(\d+)m", e["card"].get("description") or "")
    return int(match[1] or 0)*60 + int(match[2]) if match else None


def archived(guild):
    return sorted((e for e in shows.read(guild)["events"].values() if e.get("archived")),
                  key=lambda e:e["start"], reverse=True)


def get(guild, number):
    return next((e for e in archived(guild) if e["id"] == number),None)


def attendees(e):
    return {u for u,v in e["answers"].items() if v=="Attending"}


def score(values):
    return f"{mean(values):.1f}/10 ({len(values)} ratings)" if values else "No ratings yet"


def card(e):
    c = discord.Embed(title=e["title"], color=0xBBA6F8,
        url=f"https://www.themoviedb.org/movie/{e['movie']}",
        description=f"Screened <t:{e['start']}:D>  •  {len(attendees(e))} marked attending")
    c.set_author(name=f"☾  THE MIDNIGHT REEL   •   ARCHIVES #{e['id']}")
    c.add_field(name="Community rating",value=score(e["scores"].values()))
    c.add_field(name="Reviews",value=str(len(e["reviews"])))
    for key, setter in (("thumbnail",c.set_thumbnail),("image",c.set_image)):
        url = e["card"].get(key,{}).get("url")
        if url:
            setter(url=url)
    c.set_footer(text="This product uses the TMDB API but is not endorsed or certified by TMDB.")
    return c


async def refresh(client,guild,e):
    room = client.get_partial_messageable(e["archive_channel"])
    await room.get_partial_message(e["archive_message"]).edit(embed=card(e))
    e["dirty"] = False
    shows.save(guild,e)


async def tick(client):
    guild = client.get_guild(client.server.id)
    if not guild:
        return
    gid = guild.id
    data = shows.read(gid)
    room = guild.get_channel(data.get("archives") or 0)
    for initial in data["events"].values():
        if initial.get("cancelled") or initial["start"]>time.time():
            continue
        key = gid,initial["id"]
        if retry.get(key,0)>time.time():
            continue
        try:
            if not initial.get("archived") and not runtime(initial):
                retry[key] = time.time()+3600
                if not client.tmdb:
                    continue
                film = await cards.lookup(client.tmdb,f"tmdb:{initial['movie']}")
                if not film or not film.get("runtime"):
                    continue
                async with shows.LOCK:
                    current = shows.read(gid)["events"][str(initial["id"])]
                    current["runtime"] = film["runtime"]
                    shows.save(gid,current)
                retry.pop(key,None)
            async with lock:
                e = shows.read(gid)["events"][str(initial["id"])]
                if e.get("cancelled"):
                    continue
                if not e.get("archived"):
                    minutes = runtime(e)
                    if not minutes or e["start"]+minutes*60>time.time():
                        continue
                    e.update(archived=True,scores={},reviews={})
                    shows.save(gid,e)
                if not e.get("archive_message") and room:
                    msg = await room.send(embed=card(e),view=Panel(),
                                          allowed_mentions=discord.AllowedMentions.none())
                    e.update(archive_channel=room.id,archive_message=msg.id,dirty=False)
                    shows.save(gid,e)
                elif e.get("dirty") and e.get("archive_message"):
                    await refresh(client,gid,e)
        except (discord.HTTPException,*cards.ERRORS):
            retry[key] = time.time()+300
            log.warning("Archive #%s unavailable, will retry",initial["id"])


def eligibility(e,user):
    if not e:
        return "Choose a finished screening from /history."
    if str(user) not in attendees(e):
        return "Only members marked Attending at showtime can rate or review this screening."


async def submit(i,number,value=None,text=None,spoiler=True):
    await i.response.defer(ephemeral=True,thinking=True)
    async with lock:
        e = get(i.guild_id,number)
        result = eligibility(e,i.user.id)
        if not result:
            user = str(i.user.id)
            if text is None and value not in SCORES:
                result = "Use 1 to 10 in half-point steps, for example 8.5."
            elif text is not None and not 1<=len(text.strip())<=1000:
                result = "Write between 1 and 1,000 characters."
            else:
                if text is None:
                    e["scores"][user] = value
                    result = f"Your rating for screening #{number} is {value:g}/10."
                else:
                    e["reviews"][user] = dict(text=text.strip(),spoiler=spoiler)
                    result = "Review saved. " + ("Spoiler protection is on." if spoiler else "Visible without a spoiler warning.")
                e["dirty"] = True
                shows.save(i.guild_id,e)
                if e.get("archive_message"):
                    try:
                        await refresh(i.client,i.guild_id,e)
                    except discord.HTTPException:
                        result += " The archive card will retry updating."
    await i.followup.send(result,ephemeral=True)


class Review(discord.ui.Modal,title="Write or edit your review"):
    def __init__(self,e,user):
        super().__init__()
        self.number = e["id"]
        old = e["reviews"].get(str(user),{})
        self.body = discord.ui.TextInput(label="Review • visible to server members",
            style=discord.TextStyle.paragraph,default=old.get("text"),max_length=1000)
        self.hide = discord.ui.TextInput(label="Hide spoilers? Enter yes or no",
            default="yes" if old.get("spoiler",True) else "no",max_length=3)
        self.add_item(self.body)
        self.add_item(self.hide)

    async def on_submit(self,i):
        flag = self.hide.value.strip().lower()
        if flag not in ("yes","no"):
            return await i.response.send_message("Enter yes or no. Nothing was saved.",ephemeral=True)
        await submit(i,self.number,text=self.body.value,spoiler=flag=="yes")


class Reader(discord.ui.View):
    def __init__(self,e,index=0,reveal=False):
        super().__init__(timeout=180)
        reviews = list(e["reviews"].items())
        index = min(index,len(reviews)-1)
        author,r = reviews[index]
        hidden = r["spoiler"] and not reveal
        body = "⚠️ Spoilers hidden" if hidden else r["text"]
        self.content = f"**{discord.utils.escape_markdown(e['title'])}** • {index+1}/{len(reviews)}\n<@{author}>\n{body}"
        for label,target in (("Previous",index-1),("Reveal spoiler",index),("Next",index+1)):
            if 0<=target<len(reviews) and (target!=index or hidden):
                button = discord.ui.Button(label=label)
                async def click(i,page=target):
                    view = Reader(e,page,page==index)
                    await i.response.edit_message(content=view.content,view=view,
                        allowed_mentions=discord.AllowedMentions.none())
                button.callback = click
                self.add_item(button)


async def read_reviews(i,e):
    if not e or not e["reviews"]:
        return await i.response.send_message("No reviews yet.",ephemeral=True)
    view = Reader(e)
    await i.response.send_message(view.content,view=view,ephemeral=True,
                                  allowed_mentions=discord.AllowedMentions.none())


class Panel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for action in ("Rate movie","Write review","Read reviews"):
            button = discord.ui.Button(label=action,custom_id="archives:"+action,
                style=discord.ButtonStyle.primary if action=="Rate movie" else discord.ButtonStyle.secondary)
            async def click(i,mode=action):
                e = next((x for x in archived(i.guild_id) if x.get("archive_message")==i.message.id),None)
                if mode=="Read reviews":
                    return await read_reviews(i,e)
                reason = eligibility(e,i.user.id)
                if reason:
                    return await i.response.send_message(reason,ephemeral=True)
                if mode=="Write review":
                    return await i.response.send_modal(Review(e,i.user.id))
                old = e["scores"].get(str(i.user.id))
                menu = discord.ui.Select(options=[discord.SelectOption(label=f"{v:g}/10",value=str(v),
                    default=v==old) for v in reversed(SCORES)])
                async def choose(inter):
                    await submit(inter,e["id"],value=float(menu.values[0]))
                menu.callback = choose
                await i.response.send_message("Pick your rating. A new score replaces your previous one.",
                    view=discord.ui.View().add_item(menu),ephemeral=True)
            button.callback = click
            self.add_item(button)


async def listing(i,lines,page,heading):
    chunk = lines[(page-1)*7:page*7]
    text = "\n".join(chunk) or "No entries on this page."
    if len(lines)>7*page:
        text += f"\nMore on page {page+1}."
    await i.response.send_message(f"**{heading}**\n{text}",ephemeral=True)


@app_commands.command(description="Browse finished screenings and their numbers")
async def history(i:discord.Interaction,page:app_commands.Range[int,1]=1):
    await listing(i,[f"#{e['id']} • {discord.utils.escape_markdown(e['title'])} • <t:{e['start']}:d>"
                     for e in archived(i.guild_id)],page,"The Midnight Reel • Archives")


@app_commands.command(description="Rate a finished screening or replace your rating")
@app_commands.describe(number="Screening number from /history",rating="1 to 10 in half-point steps")
async def rate(i:discord.Interaction,number:int,rating:app_commands.Range[float,1,10]):
    await submit(i,number,value=rating)


@app_commands.command(description="Write or edit a review for a screening from /history")
async def review(i:discord.Interaction,number:int):
    e = get(i.guild_id,number)
    reason = eligibility(e,i.user.id)
    if reason:
        return await i.response.send_message(reason,ephemeral=True)
    await i.response.send_modal(Review(e,i.user.id))


@app_commands.command(description="Show a screening's community score or read its reviews")
async def ratings(i:discord.Interaction,number:int,reviews:bool=False):
    e = get(i.guild_id,number)
    if not e:
        return await i.response.send_message("Choose a screening from /history.",ephemeral=True)
    if reviews:
        return await read_reviews(i,e)
    await i.response.send_message(embed=card(e),ephemeral=True)


@app_commands.command(name="my-stats",description="Your screening history and scores")
async def stats(i:discord.Interaction,page:app_commands.Range[int,1]=1):
    user = str(i.user.id)
    events = [e for e in archived(i.guild_id) if user in attendees(e)]
    lines = [f"#{e['id']} • {discord.utils.escape_markdown(e['title'])} • " +
             (f"{e['scores'][user]:g}/10" if user in e["scores"] else "Unrated") for e in events]
    await listing(i,lines,page,f"Marked attending for {len(events)} screenings")


@app_commands.command(name="top-movies",description="Movies ranked by community rating")
async def top(i:discord.Interaction,page:app_commands.Range[int,1]=1):
    groups = defaultdict(list)
    titles = {}
    for e in archived(i.guild_id):
        titles[e["movie"]] = e["title"]
        if e["scores"]:
            groups[e["movie"]].extend(e["scores"].values())
    keys = sorted(groups,key=lambda k:(mean(groups[k]),len(groups[k])),reverse=True)
    await listing(i,[f"{discord.utils.escape_markdown(titles[k])} • {score(groups[k])}" for k in keys],
                  page,"Top movies")


def install(client):
    client.add_view(Panel())

    @tasks.loop(seconds=60)
    async def clock():
        if client.is_ready():
            try:
                await tick(client)
            except Exception:
                log.exception("Archive check failed")
    client.archive_clock = clock
    clock.start()
