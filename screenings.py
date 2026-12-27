"""Screening times are entered in Phoenix time and stored as UTC timestamps."""
import asyncio
import json
import logging
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import tasks

import cards
import nominations
import storage

LOCK = asyncio.Lock()
ZONE = ZoneInfo("America/Phoenix")
OFFSETS = {86400: "24 hours", 3600: "1 hour", 900: "15 minutes"}
CHOICES = ("Attending", "Maybe", "Can't attend")
log = logging.getLogger(__name__)


def read(guild):
    with nominations.database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS cinema (guild INTEGER PRIMARY KEY, data TEXT)")
        row = db.execute("SELECT data FROM cinema WHERE guild=?", (guild,)).fetchone()
        return json.loads(row[0]) if row else {"events": {}}


def write(guild, data):
    with nominations.database() as db:
        db.execute("INSERT OR REPLACE INTO cinema VALUES (?,?)", (guild, json.dumps(data)))


def update(guild, **fields):
    data = read(guild)
    data.update(fields)
    write(guild, data)


def save(guild, event):
    data = read(guild)
    data["events"][str(event["id"])] = event
    write(guild, data)


def upcoming(guild):
    return sorted((e for e in read(guild)["events"].values()
                   if not e.get("cancelled") and e["start"] > time.time()), key=lambda e:e["start"])


def parse(when):
    start = int(datetime.strptime(when.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=ZONE).timestamp())
    if start <= time.time():
        raise ValueError
    return start


def reset_time(e, start):
    e["start"] = start
    e["sent"] = [offset for offset in OFFSETS if start-offset <= time.time()]


def due(e, now):
    left = e["start"]-now
    if left <= 0 or e.get("cancelled"):
        return None
    return min((n for n in OFFSETS if n >= left and n not in e["sent"]), default=None)


def resolve(items, saved, name):
    def clean(s):
        return re.sub("[^a-z0-9]", "", s.lower())
    found = [x for x in items if (x.id == saved if saved else clean(x.name)==clean(name))]
    return found[0] if len(found)==1 else None


def location(guild, data):
    voice = resolve(guild.voice_channels, data.get("voice"), "Midnight Theatre")
    role = resolve(guild.roles, data.get("role"), "Movie Night")
    return voice, role if role and not role.is_default() and not role.managed else None


def notify(room, role):
    if role and not role.is_default() and (role.mentionable or room.permissions_for(room.guild.me).mention_everyone):
        return dict(content=role.mention, allowed_mentions=discord.AllowedMentions(
            roles=[role], users=False, everyone=False, replied_user=False))
    return dict(content="", allowed_mentions=discord.AllowedMentions.none())


def clean_card(card):
    return {**card, "fields": [f for f in card.get("fields", []) if f.get("name") != "RSVP"]}


def embed(e):
    # discord.py shares the fields list with its input. Keep live counts out of the template.
    card = discord.Embed.from_dict(clean_card(e["card"]))
    card.set_author(name=f"☾  THE MIDNIGHT REEL   •   SCREENING #{e['id']}")
    when = f"<t:{e['start']}:F> · <t:{e['start']}:R>\n📍 <#{e['voice']}>"
    card.description = when + "\n\n" + (card.description or "")
    counts = list(e["answers"].values())
    card.add_field(name="RSVP",value="  •  ".join(f"{counts.count(x)} {x}" for x in CHOICES),inline=False)
    if e.get("cancelled"):
        card.set_author(name="SCREENING CANCELLED")
        card.color = discord.Color.red()
    return card


def post(client, e):
    return client.get_partial_messageable(e["channel"]).get_partial_message(e["message"])


class RSVP(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for index, label in enumerate(CHOICES):
            button = discord.ui.Button(label=label,emoji=("✅","❔","❌")[index],
                style=(discord.ButtonStyle.success,discord.ButtonStyle.secondary,discord.ButtonStyle.danger)[index],
                custom_id=f"reel:rsvp:{index}")

            async def respond(i, choice=label):
                await i.response.defer(ephemeral=True,thinking=True)
                async with LOCK:
                    e = next((x for x in upcoming(i.guild_id) if x["message"]==i.message.id),None)
                    if not e:
                        text = "This screening is closed."
                    else:
                        e["answers"][str(i.user.id)] = choice
                        save(i.guild_id,e)
                        text = f"RSVP saved • {choice}"
                        try:
                            await i.message.edit(embed=embed(e))
                        except discord.HTTPException:
                            text += ". Couldn't refresh the public counts."
                await i.followup.send(text,ephemeral=True)
            button.callback = respond
            self.add_item(button)


async def create(i, when, nomination):
    guild = i.guild_id
    start = parse(when)
    data = read(guild)
    film = data.get("winner")
    if nomination is not None:
        film = next((dict(r) for r in nominations.active(guild) if r["id"]==nomination),None)
    if not film:
        return "Select a movie using the nomination number from /nominations."
    room = i.guild.get_channel(storage.channel(guild) or 0)
    voice, role = location(i.guild,data)
    if not room or not voice or not role:
        return "Use /configure to set the announcements channel, theatre and movie_role. No post sent."
    if any(e["start"]==start for e in upcoming(guild)):
        return "A screening is already scheduled at that time."
    minutes = None
    card = discord.Embed(title=film["title"],color=0xBBA6F8,url=f"https://www.themoviedb.org/movie/{film['movie']}")
    if i.client.tmdb:
        try:
            details = await cards.lookup(i.client.tmdb, f"tmdb:{film['movie']}")
            if details:
                minutes = details.get("runtime")
                card,_ = cards.render(details)
        except cards.ERRORS:
            log.warning("Using saved title for screening")
    if start <= time.time():
        raise ValueError
    e = dict(id=data.get("last",0)+1,channel=room.id,voice=voice.id,role=role.id,
             answers={},runtime=minutes,card=card.to_dict(),title=film["title"],movie=film["movie"])
    reset_time(e,start)
    ping = notify(room,role)
    message = await room.send(**ping,embed=embed(e),view=RSVP())
    e["message"] = message.id
    data = read(guild)
    data["last"] = e["id"]
    data["events"][str(e["id"])] = e
    write(guild,data)
    note = "" if ping["content"] else " Movie Night isn't mentionable here. No role ping sent."
    return f"Posted screening #{e['id']} in {room.mention} for <t:{start}:F>.{note}"


async def change(i, number, when):
    e = next((e for e in upcoming(i.guild_id) if e["id"]==number),None)
    if not e:
        return "No matching future screening. Check /upcoming."
    if when is None:
        e["cancelled"] = True
        action = "Cancelled"
    else:
        start = parse(when)
        if any(x["start"]==start for x in upcoming(i.guild_id)):
            return "That time already has a screening."
        reset_time(e,start)
        action = "Rescheduled"
    try:
        await post(i.client,e).edit(embed=embed(e),view=None if e.get("cancelled") else RSVP())
    except discord.NotFound:
        if when is not None:
            return "The original post is missing. Cancel this screening and schedule a new one."
    save(i.guild_id,e)
    text = f"{action} #{number} • {discord.utils.escape_markdown(e['title'])}"
    if when is not None:
        text += f" • <t:{e['start']}:F>"
    room = i.guild.get_channel(e["channel"])
    if room:
        ping = notify(room,i.guild.get_role(e["role"]))
        ping["content"] += " " + text
        try:
            await room.send(**ping)
        except discord.HTTPException:
            return text + ". Saved, but the update notification failed."
    return text


async def manage(i, func, *args):
    if not i.permissions.manage_guild:
        return await i.response.send_message("Manage Server required.",ephemeral=True)
    await i.response.defer(ephemeral=True)
    async with LOCK:
        try:
            result = await func(i,*args)
        except ValueError:
            result = "Enter a future Arizona time as YYYY-MM-DD HH:MM (24-hour clock)."
        except discord.HTTPException:
            result = "Couldn't update the announcement. Check the bot's channel permissions."
    await i.followup.send(result,ephemeral=True)


@app_commands.command(description="Announce the latest winner or a numbered nomination")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(when="Arizona time • YYYY-MM-DD HH:MM (24-hour)", nomination="Optional number from /nominations")
async def schedule(i:discord.Interaction, when:str, nomination:int|None=None):
    await manage(i,create,when,nomination)


@app_commands.command(name="reschedule",description="Change a screening time and keep RSVPs")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(when="Arizona time • YYYY-MM-DD HH:MM (24-hour)")
async def reschedule(i:discord.Interaction,number:int,when:str):
    await manage(i,change,number,when)


@app_commands.command(name="cancel-screening",description="Cancel a screening by its /upcoming number")
@app_commands.default_permissions(manage_guild=True)
async def cancel(i:discord.Interaction,number:int):
    await manage(i,change,number,None)


@app_commands.command(name="upcoming",description="View upcoming screenings in your local time")
async def listing(i:discord.Interaction,page:app_commands.Range[int,1]=1):
    events = upcoming(i.guild_id)
    lines = [f"**#{e['id']}** [{discord.utils.escape_markdown(e['title'])}](https://discord.com/channels/{i.guild_id}/{e['channel']}/{e['message']}) • <t:{e['start']}:F>"
             for e in events[(page-1)*5:page*5]]
    if len(events)>page*5:
        lines.append(f"More screenings on page {page+1}.")
    await i.response.send_message("\n".join(lines) or "No screenings on this page.",ephemeral=True)


@app_commands.command(description="See the RSVP list for an upcoming screening")
@app_commands.default_permissions(manage_guild=True)
async def attendance(i:discord.Interaction,number:int,page:app_commands.Range[int,1]=1):
    if not i.permissions.manage_guild:
        return await i.response.send_message("Manage Server required.",ephemeral=True)
    e = next((e for e in upcoming(i.guild_id) if e["id"]==number),None)
    lines = sorted(f"{choice} • <@{user}>" for user,choice in e["answers"].items()) if e else []
    result = "\n".join(lines[(page-1)*30:page*30]) or ("No RSVPs on this page." if e else "Check /upcoming for the screening number.")
    if len(lines)>page*30:
        result += f"\nMore on page {page+1}."
    await i.response.send_message(result,ephemeral=True,allowed_mentions=discord.AllowedMentions.none())


async def tick(client):
    guild = client.get_guild(client.server.id)
    if not guild:
        return
    async with LOCK:
        for e in read(guild.id)["events"].values():
            if e.get("cancelled") or e.get("closed"):
                continue
            if any(f.get("name") == "RSVP" for f in e["card"].get("fields", [])):
                try:
                    await post(client,e).edit(embed=embed(e), allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException:
                    log.warning("Could not refresh screening %s", e["id"])
                else:
                    e["card"] = clean_card(e["card"])
                    save(guild.id,e)
            if e["start"] <= time.time():
                try:
                    await post(client,e).edit(view=None)
                except discord.HTTPException:
                    log.warning("Could not retire RSVP buttons for %s",e["id"])
                e["closed"] = True
                save(guild.id,e)
                continue
            offset = due(e,time.time())
            if not offset:
                continue
            room = guild.get_channel(e["channel"])
            if not room:
                continue
            ping = notify(room,guild.get_role(e["role"]))
            ping["content"] += (f" 🎬 **{discord.utils.escape_markdown(e['title'])}** starts <t:{e['start']}:R>"
                                f" in <#{e['voice']}> • https://discord.com/channels/{guild.id}/{room.id}/{e['message']}")
            try:
                await room.send(**ping)
            except discord.HTTPException:
                log.warning("Couldn't send screening reminder for %s",e["id"])
                continue
            e["sent"] = sorted(set(e["sent"]) | {n for n in OFFSETS if n>=offset})
            save(guild.id,e)


def install(client):
    client.add_view(RSVP())

    @tasks.loop(seconds=30)
    async def clock():
        if client.is_ready():
            try:
                await tick(client)
            except Exception:
                log.exception("Screening clock failed")
    client.screening_clock = clock
    clock.start()
