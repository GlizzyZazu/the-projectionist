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
                         {"ping", "movie", "configure", "settings", "withdraw", "nominations", "clear-nominations",
                          "start-vote", "end-vote", "cancel-vote", "vote-status", "schedule", "upcoming", "reschedule", "cancel-screening", "attendance", "history", "rate", "review", "ratings", "my-stats", "top-movies", "achievements", "streak", "leaderboard", "recommend", "trivia"})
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
        film = {"title": "Arrival", "release_date": "2016-11-11", "id": 329865}
        with patch("cards.get", side_effect=[{"results": [film]}, film]):
            await bot.movie.callback(i, "Arrival")
            self.assertEqual(i.followup.send.await_args.kwargs["embed"].title, "Arrival (2016)")
            self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])

    async def test_selection(self):
        film = {"title": "Sample", "id": 2, "release_date": "2020", "runtime": 129,
                "credits": {"crew": [{"name": "Example", "job": "Director"}]},
                "videos": {"results": [{"site":"YouTube","type":"Trailer","key":"abcdefghijk"}]},
                "backdrop_path": "/test.jpg"}
        i = MagicMock()
        with patch("cards.get", side_effect=[{"results":[dict(film,id=1,release_date="1990"),film]},film]) as get:
            choices = await bot.suggest(i,"Sample")
            self.assertEqual(choices[1].name,"Sample (2020)")
            result = await bot.cards.lookup("fake", choices[1].value)
            self.assertEqual(get.await_args.args[1], "movie/2")
            card, view = bot.cards.render(result)
            self.assertIn("2h 09m",card.description)
            self.assertEqual(len(view.children),2)
            self.assertTrue(card.image.url.endswith("/test.jpg"))
        with patch("cards.get", return_value={"adult": True}):
            self.assertIsNone(await bot.cards.lookup("fake","tmdb:2"))
        with patch("cards.get", side_effect=TimeoutError):
            self.assertEqual(await bot.suggest(i,"Sample"),[])
