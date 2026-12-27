"""One active ballot per server. All writes share the nominations lock."""
import logging
import time
from collections import Counter

import discord
from discord import app_commands
from discord.ext import tasks

import nominations as picks
import storage
import screenings

log = logging.getLogger(__name__)
PAGE = 15


def new_poll(rows, channel, minutes):
    return dict(channel=channel, duration=minutes*60, end=int(time.time())+minutes*60,
                movies={str(r["id"]): dict(r).get("movie") for r in rows},
                films={str(r["id"]): r["title"] for r in rows}, votes={}, runoff=False)


def summary(p):
    title = "Runoff" if p["runoff"] else "Movie night vote"
    card = discord.Embed(title=title, color=0xBBA6F8)
    card.set_author(name="☾  THE MIDNIGHT REEL")
    card.description = (f"Closes <t:{p['end']}:R> • <t:{p['end']}:f>\n"
                        "Choose one movie. You can change your pick until voting closes.\n\n")
    items = list(p["films"].items())
    card.description += "\n".join(f"**#{k}** {discord.utils.escape_markdown(v)}" for k,v in items[:PAGE])
    if len(items) > PAGE:
        card.description += "\nOpen the ballot to see all movies."
    card.set_footer(text="Results hidden until voting closes")
    return card


def cast(p, member, movie):
    if p.get("result") or time.time() >= p["end"] or movie not in p["films"]:
        return False
    p["votes"][str(member)] = movie
    return True


def finish(p, cancel=False):
    counts = Counter(p["votes"].values())
    leaders = [k for k in counts if counts[k] == max(counts.values())] if counts else []
    if cancel:
        p.pop("winner",None)
        result = "Voting cancelled. No winner selected."
    elif not leaders:
        result = "Voting closed without any votes. No winner selected."
    elif len(leaders) == 1:
        key = leaders[0]
        movie = p.get("movies",{}).get(key)
        if movie:
            p["winner"] = dict(movie=movie,title=p["films"][key])
        name = discord.utils.escape_markdown(p["films"][key])
        result = f"🏆 **{name}** wins movie night! ({counts[leaders[0]]} of {len(p['votes'])} votes)"
    elif not p["runoff"]:
        p.update(runoff=True, votes={}, end=int(time.time())+p["duration"],
                 films={k:v for k,v in p["films"].items() if k in leaders}, pending=True)
        return
    else:
        result = "Runoff tied. No winner selected. " + ", ".join(
            discord.utils.escape_markdown(p["films"][k]) for k in leaders)[:1500]
    p.update(result=result, votes={}, pending=True)


class Ballot(discord.ui.View):
    def __init__(self, p, page=0):
        super().__init__(timeout=180)
        self.key = (p["message"], p["runoff"])
        items = list(p["films"].items())
        options = [discord.SelectOption(label=f"#{k} {v}"[:100], value=k)
                   for k,v in items[page*PAGE:(page+1)*PAGE]]
        menu = discord.ui.Select(placeholder="Choose your movie", options=options)

        async def choose(i):
            await i.response.defer()
            async with picks.changes:
                current = storage.poll(i.guild_id)
                choice = i.data["values"][0]
                if (current and (current["message"],current["runoff"]) == self.key
                        and cast(current, i.user.id, choice)):
                    storage.save_poll(i.guild_id,current)
                    text = f"Your vote is **{discord.utils.escape_markdown(current['films'][choice])}**. Reopen the ballot to change it."
                else:
                    text = "This ballot has closed. Check /vote-status."
            await i.edit_original_response(content=text,view=None)

        menu.callback = choose
        self.add_item(menu)
        for label, number in (("Previous",page-1),("Next",page+1)):
            if 0 <= number*PAGE < len(items):
                button = discord.ui.Button(label=label)
                async def switch(i, target=number):
                    await i.response.edit_message(view=Ballot(p,target))
                button.callback = switch
                self.add_item(button)


def film_page(rows, page):
    lines = []
    for row in rows[page*10:page*10+10]:
        link = f"https://discord.com/channels/{row['guild']}/{row['channel']}/{row['message']}"
        lines.append(f"**#{row['id']}** {discord.utils.escape_markdown(row['title'])} · [Movie card]({link})")
    return discord.Embed(title="On the ballot", description="\n".join(lines), color=0xBBA6F8)


class Browse(discord.ui.View):
    def __init__(self, rows, page):
        super().__init__(timeout=180)
        for label, number in (("Previous",page-1),("Next",page+1)):
            if 0 <= number*10 < len(rows):
                button = discord.ui.Button(label=label)
                async def switch(i, target=number):
                    await i.response.edit_message(embed=film_page(rows,target),view=Browse(rows,target))
                button.callback = switch
                self.add_item(button)


class Panel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Cast or change vote", emoji="🗳️", custom_id="reel:vote", style=discord.ButtonStyle.primary)
    async def open(self, i, button):
        p = storage.poll(i.guild_id)
        if not p or p["message"] != i.message.id or p.get("result") or time.time() >= p["end"]:
            await i.response.send_message("This vote has closed.",ephemeral=True)
            return
        await i.response.send_message("Pick one film. Only you can see this menu.",view=Ballot(p),ephemeral=True)

    @discord.ui.button(label="View movies", custom_id="reel:films")
    async def movies(self, i, button):
        p = storage.poll(i.guild_id)
        if not p or p["message"] != i.message.id or p.get("result"):
            await i.response.send_message("This vote has closed.",ephemeral=True)
            return
        rows = [r for r in picks.active(i.guild_id) if str(r["id"]) in p["films"]]
        if not rows:
            await i.response.send_message("No movie cards available.", ephemeral=True)
            return
        await i.response.send_message(embed=film_page(rows, 0), view=Browse(rows, 0), ephemeral=True)


async def publish(client, guild, p):
    room = client.get_partial_messageable(p["channel"])
    old = room.get_partial_message(p["message"])
    result = p.get("result")
    text = result or "The top films tied! A runoff is open. Please vote again."
    try:
        await old.edit(content=text, embed=None if result else summary(p), view=None if result else Panel())
    except discord.NotFound:
        if not result:
            post = await room.send(text, embed=summary(p), view=Panel())
            p["message"] = post.id
    if result:
        if p.get("winner"):
            screenings.update(guild,winner=p["winner"])
        storage.save_poll(guild,None)
    else:
        p.pop("pending",None)
        storage.save_poll(guild,p)
    try:
        await room.send(text if result else f"🗳️ Runoff started! https://discord.com/channels/{guild}/{p['channel']}/{p['message']}")
    except discord.HTTPException:
        log.warning("Could not send voting announcement in %s",p["channel"])


async def close(client,guild,p,cancel=False):
    if not p.get("pending") or cancel:
        finish(p,cancel)
        storage.save_poll(guild,p)
    try:
        await publish(client,guild,p)
    except discord.HTTPException:
        if cancel:
            storage.save_poll(guild,None)
            return "Cancelled locally. I couldn't update the Discord post."
        return "Unable to update the vote post. Check channel permissions. I'll retry automatically."
    return p.get("result","The vote tied. A runoff has started.")


def install(client):
    client.add_view(Panel())

    @tasks.loop(seconds=15)
    async def tick():
        if not client.is_ready():
            return
        try:
            async with picks.changes:
                guild = client.server.id
                p = storage.poll(guild)
                if p and (p.get("pending") or time.time() >= p["end"]):
                    await close(client,guild,p)
        except Exception:
            log.exception("Could not process the voting deadline")
    client.vote_clock = tick
    tick.start()


async def manage(i, action, minutes=0):
    if not i.permissions.administrator:
        await i.response.send_message("Administrator permission required.",ephemeral=True)
        return
    await i.response.defer(ephemeral=True)
    async with picks.changes:
        guild = i.guild_id
        p = storage.poll(guild)
        if action == "start":
            rows = picks.active(guild)
            if p:
                text = "A vote is already active. Check /vote-status."
            elif len(rows)<2:
                text = "Nominate at least two different films first."
            else:
                p = new_poll(rows,i.channel_id,minutes)
                try:
                    post = await i.channel.send(embed=summary(p),view=Panel())
                except discord.HTTPException:
                    text = "Cannot post here. Check View Channel, Send Messages and Embed Links."
                else:
                    p["message"] = post.id
                    storage.save_poll(guild,p)
                    text = "Voting is open. Nominations are locked."
        elif not p:
            text = "No active vote."
        else:
            text = await close(i.client,guild,p,action=="cancel")
    await i.followup.send(text,ephemeral=True)


@app_commands.command(name="start-vote",description="Open voting in this channel for 1 minute to 7 days")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(minutes="Voting duration in minutes (default 1440 = 24 hours)")
async def start(i:discord.Interaction, minutes:app_commands.Range[int,1,10080]=1440):
    await manage(i,"start",minutes)


@app_commands.command(name="end-vote",description="Count ballots now and announce the winner or start a runoff")
@app_commands.default_permissions(administrator=True)
async def end(i:discord.Interaction):
    await manage(i,"end")


@app_commands.command(name="cancel-vote",description="Cancel voting without declaring a winner")
@app_commands.default_permissions(administrator=True)
async def cancel(i:discord.Interaction):
    await manage(i,"cancel")


@app_commands.command(name="vote-status",description="Check the deadline and your own choice privately")
async def status(i:discord.Interaction):
    p = storage.poll(i.guild_id)
    if not p:
        text = "No active vote."
    elif p.get("result") or time.time() >= p["end"]:
        text = "Voting has closed. Results are being posted."
    else:
        choice = p["films"].get(p["votes"].get(str(i.user.id)), "No vote yet")
        text = (f"Closes <t:{p['end']}:R> • Your pick: {discord.utils.escape_markdown(choice)}\n"
                f"https://discord.com/channels/{i.guild_id}/{p['channel']}/{p['message']}")
        if i.permissions.administrator:
            text += f"\nBallots received: {len(p['votes'])}"
    await i.response.send_message(text,ephemeral=True)
