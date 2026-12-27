import asyncio
import sqlite3
from contextlib import contextmanager, closing

import discord
from discord import app_commands

import cards
import storage

LIMIT = 3
# Serialize changes across Discord sends without holding a database transaction open.
changes = asyncio.Lock()


@contextmanager
def database():
    with closing(sqlite3.connect(storage.DB)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE IF NOT EXISTS nomination_channels (guild INTEGER PRIMARY KEY, channel INTEGER)")
        db.execute("""CREATE TABLE IF NOT EXISTS nominations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER, member INTEGER,
            movie INTEGER, title TEXT, channel INTEGER, message INTEGER,
            UNIQUE(guild, movie))""")
        yield db


def channel(guild, value=None):
    with database() as db:
        if value is not None:
            db.execute("INSERT OR REPLACE INTO nomination_channels VALUES (?,?)", (guild,value))
        row = db.execute("SELECT channel FROM nomination_channels WHERE guild=?", (guild,)).fetchone()
        return row[0] if row else None


def active(guild):
    with database() as db:
        return db.execute("SELECT * FROM nominations WHERE guild=? ORDER BY id", (guild,)).fetchall()


def attach(view, film):
    button = discord.ui.Button(label="Nominate", emoji="🎟️", style=discord.ButtonStyle.primary)

    async def clicked(i):
        await i.response.defer(ephemeral=True, thinking=True)
        async with changes:
            try:
                result = await submit(i, film)
            except (discord.HTTPException, sqlite3.Error):
                result = "Couldn't confirm the nomination. Check /nominations and the bot's channel permissions."
        await i.followup.send(result, ephemeral=True)

    button.callback = clicked
    links = list(view.children)
    view.clear_items()
    view.add_item(button)
    for link in links:
        view.add_item(link)


async def submit(i, film):
    if storage.poll(i.guild_id):
        return "Nominations are locked during voting."
    guild, member = i.guild_id, i.user.id
    target = channel(guild)
    if not target:
        return "Ask a server manager to set the nominations channel with /configure."
    room = i.guild.get_channel(target)
    if not room or not room.permissions_for(i.user).view_channel:
        return "The nominations channel is unavailable to you."
    rows = active(guild)
    if any(r["movie"] == film["id"] for r in rows):
        return "That movie is already nominated."
    used = sum(r["member"] == member for r in rows)
    if used >= LIMIT:
        return f"You have {LIMIT} active nominations. Use /withdraw to free a slot."
    card, links = cards.render(film)
    post = await room.send(f"🎟️ Nominated by <@{member}>", embed=card, view=links,
                           allowed_mentions=discord.AllowedMentions.none())
    try:
        with database() as db:
            db.execute("""INSERT INTO nominations (guild,member,movie,title,channel,message)
                          VALUES (?,?,?,?,?,?)""", (guild,member,film["id"],cards.label(film),target,post.id))
    except sqlite3.Error:
        await post.delete()
        raise
    return f"Posted in <#{target}>. You have {used+1}/{LIMIT} active nominations."


@app_commands.command(description="List active nominations and their numbers")
async def nominations(i: discord.Interaction, page: app_commands.Range[int, 1] = 1):
    rows = active(i.guild_id)
    count = sum(r["member"] == i.user.id for r in rows)
    pages = max(1, (len(rows)+9)//10)
    page = min(page,pages)
    lines = []
    for row in rows[(page-1)*10:page*10]:
        title = discord.utils.escape_markdown(row["title"])
        lines.append(f"**#{row['id']}** {title} · <@{row['member']}>")
    card = discord.Embed(title="☾  Movie nominations", color=0xBBA6F8,
                         description="\n".join(lines) or "No nominations yet. Try /movie.")
    card.set_footer(text=f"Your picks {count}/{LIMIT}  •  Page {page}/{pages}  •  Use /withdraw with the number")
    await i.response.send_message(embed=card, ephemeral=True)


async def remove(i, row):
    room = i.client.get_partial_messageable(row["channel"])
    try:
        await room.get_partial_message(row["message"]).delete()
    except discord.NotFound:
        pass
    except discord.HTTPException:
        return False
    with database() as db:
        db.execute("DELETE FROM nominations WHERE guild=? AND id=?", (i.guild_id,row["id"]))
    return True


@app_commands.command(description="Withdraw your nomination by number. Managers can remove any pick.")
async def withdraw(i: discord.Interaction, number: int):
    await i.response.defer(ephemeral=True)
    async with changes:
        if storage.poll(i.guild_id):
            await i.followup.send("Nominations are locked during voting.", ephemeral=True)
            return
        row = next((r for r in active(i.guild_id) if r["id"] == number), None)
        if not row:
            result = "No such nomination. Check /nominations."
        elif row["member"] != i.user.id and not i.permissions.manage_guild:
            result = "You can only withdraw your own nominations."
        elif await remove(i, row):
            result = f"Removed nomination #{number}."
        else:
            result = "Couldn't delete the Discord post. The nomination is still active."
    await i.followup.send(result, ephemeral=True)


@app_commands.command(name="clear-nominations", description="Delete all active nominations and their posts")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(confirm="Type CLEAR to delete every active nomination and its post")
async def clear(i: discord.Interaction, confirm: str):
    if not i.permissions.administrator or confirm != "CLEAR":
        await i.response.send_message("An administrator must type CLEAR to reset nominations.", ephemeral=True)
        return
    await i.response.defer(ephemeral=True)
    async with changes:
        if storage.poll(i.guild_id):
            await i.followup.send("Nominations are locked during voting.", ephemeral=True)
            return
        rows = active(i.guild_id)
        removed = 0
        for row in rows:
            if await remove(i, row):
                removed += 1
    await i.followup.send(f"Removed {removed} of {len(rows)} nominations. Failed deletions remain active.", ephemeral=True)
