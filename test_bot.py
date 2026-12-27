import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import bot


class Foundation(unittest.IsolatedAsyncioTestCase):
    async def test_channel_error(self):
        i = MagicMock(response=AsyncMock())
        i.response.is_done = MagicMock(return_value=False)
        await bot.configure_error(i, MagicMock(spec=bot.app_commands.TransformerError))
        i.response.send_message.assert_awaited_once()
        self.assertTrue(i.response.send_message.await_args.kwargs["ephemeral"])

    async def test_commands(self):
        client = bot.Projectionist(123, "")
        self.assertTrue(client.intents.guilds)
        self.assertFalse(client.intents.message_content)
        self.assertEqual({c.name for c in client.tree.get_commands(guild=client.server)},
                         {"ping", "movie", "configure", "settings"})
        i = MagicMock(client=client, guild_id=123, response=AsyncMock(), followup=AsyncMock())
        await bot.ping.callback(i)
        i.response.send_message.assert_awaited_once()
        with tempfile.TemporaryDirectory() as folder, patch.object(bot.storage, "DB", Path(folder)/"test.db"):
            channel = MagicMock(id=456, mention="<#456>")
            i.permissions.manage_guild = False
            await bot.configure.callback(i, channel)
            self.assertIsNone(bot.storage.channel(123))
            i.permissions.manage_guild = True
            await bot.configure.callback(i, channel)
            await bot.settings.callback(i)
            self.assertIn("<#456>", i.response.send_message.await_args.args[0])
            self.assertIsNone(bot.storage.channel(789))
        await bot.movie.callback(i, "Arrival")
        self.assertIn("not configured", i.response.send_message.await_args.args[0])
        client.tmdb = "offline-test"
        with patch("bot.aiohttp.ClientSession") as session:
            session.return_value.__aenter__.return_value = MagicMock()
            request = session.return_value.__aenter__.return_value.get.return_value
            request.__aenter__.return_value = MagicMock()
            request.__aenter__.return_value.json = AsyncMock(return_value={
                "results": [{"title": "Arrival", "release_date": "2016-11-11", "id": 329865}]})
            await bot.movie.callback(i, "Arrival")
            self.assertEqual(i.followup.send.await_args.kwargs["embed"].title, "Arrival (2016)")
