import os
from pathlib import Path

import asyncio
import cards
import discord
from discord import app_commands
from dotenv import load_dotenv

import storage


class Projectionist(discord.Client):
    def __init__(self, guild_id, tmdb):
        super().__init__(intents=discord.Intents(guilds=True), allowed_mentions=discord.AllowedMentions.none())
        self.server = discord.Object(id=guild_id)
        self.tmdb = tmdb
        self.tree = app_commands.CommandTree(self)
        for command in (ping, configure, settings, movie):
            self.tree.add_command(command, guild=self.server)

    async def setup_hook(self):
        storage.channel(self.server.id)
        commands = await self.tree.sync(guild=self.server)
        print(f"Synced {len(commands)} commands to {self.server.id}")

    async def on_ready(self):
        print(f"{self.user} is online.")


@app_commands.command(description="Check whether The Projectionist is online")
async def ping(interaction: discord.Interaction):
    await interaction.response.send_message("🎬 Projector online. The Midnight Reel is ready.", ephemeral=True)


@app_commands.command(description="Save the movie night channel for future screenings")
@app_commands.default_permissions(manage_guild=True)
async def configure(interaction: discord.Interaction, channel: discord.TextChannel):
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message("Manage Server is required.", ephemeral=True)
        return
    storage.channel(interaction.guild_id, channel.id)
    await interaction.response.send_message(f"Saved {channel.mention} for movie nights.", ephemeral=True)


@configure.error
async def configure_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.TransformerError):
        message = "I could not resolve that channel. Choose a text channel I can view and try again."
    else:
        message = "Configuration failed. Check the bot terminal for details."
        print(f"Configuration failed: {error}")
    if not interaction.response.is_done():
        await interaction.response.send_message(message, ephemeral=True)


@app_commands.command(description="Check the saved channel and TMDB configuration")
async def settings(interaction: discord.Interaction):
    saved = storage.channel(interaction.guild_id)
    target = f"<#{saved}>" if saved else "Not set"
    state = "Token configured" if interaction.client.tmdb else "Not configured"
    await interaction.response.send_message(f"Movie nights • {target}\nTMDB • {state}", ephemeral=True)


@app_commands.command(description="Search TMDB by title and select a movie by year")
async def movie(interaction: discord.Interaction, title: app_commands.Range[str, 1, 120]):
    token = interaction.client.tmdb
    if not token or not title.strip():
        await interaction.response.send_message("Enter a title." if token else "TMDB is not configured yet.", ephemeral=True)
        return


    await interaction.response.defer(ephemeral=True)
    try:
        film = await cards.lookup(token, title.strip())
        if not film:
            await interaction.followup.send("No match. Try another title.", ephemeral=True)
            return
        card, view = cards.render(film)
    except cards.ERRORS:
        await interaction.followup.send("TMDB lookup failed. Check the read token or retry later.", ephemeral=True)
        return
    await interaction.followup.send(embed=card, view=view, ephemeral=True)


@movie.autocomplete("title")
async def suggest(interaction: discord.Interaction, current: str):
    if not interaction.client.tmdb or len(current.strip()) < 2:
        return []
    try:
        films = await asyncio.wait_for(cards.search(interaction.client.tmdb, current.strip()), 1.8)
        return [app_commands.Choice(name=cards.label(f), value=f"tmdb:{f['id']}") for f in films[:10]]
    except cards.ERRORS:
        return []


if __name__ == "__main__":
    load_dotenv(Path(__file__).with_name(".env"))
    token = os.getenv("DISCORD_TOKEN", "").strip()
    guild = os.getenv("GUILD_ID", "").strip()
    if not token or not guild.isdecimal() or not 0 < int(guild) < 2**63:
        raise SystemExit("Set DISCORD_TOKEN and the numeric GUILD_ID in .env first.")
    Projectionist(int(guild), os.getenv("TMDB_READ_TOKEN", "").strip()).run(token)
