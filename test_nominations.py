import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import bot
import cards
import nominations as n
import storage


class Picks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(storage, "DB", Path(folder.name)/"test.sqlite3"))
        self.enterContext(patch.object(n, "changes", asyncio.Lock()))
        self.i = MagicMock(guild_id=1, response=AsyncMock(), followup=AsyncMock())
        self.i.user.id = 7
        self.room = MagicMock(id=11, mention="<#11>")
        self.room.send = AsyncMock(return_value=MagicMock(id=88))
        self.i.guild.get_channel.return_value = self.room
        self.delete = AsyncMock()
        self.i.client.get_partial_messageable.return_value.get_partial_message.return_value.delete = self.delete
        storage.channel(1, 42)
        await bot.configure.callback(self.i, nominations=self.room)
        self.assertEqual(storage.channel(1), 42)
        self.assertEqual(n.channel(1), 11)
        self.i.permissions.manage_guild = False
        self.i.permissions.administrator = False

    async def pick(self, num):
        film = {"id":num, "title":f"Movie {num}"}
        _, view = cards.render(film)
        n.attach(view, film)
        await view.children[0].callback(self.i)

    async def test_limits(self):
        await asyncio.gather(self.pick(1), self.pick(1))
        self.room.send.assert_awaited_once()
        for num in (2,3,4):
            await self.pick(num)
        self.assertEqual(len(n.active(1)),3)
        self.assertEqual(n.active(2),[])
        self.i.user.id = 8
        await self.pick(1)
        await self.pick(4)
        self.assertEqual(len(n.active(1)),4)
        await n.withdraw.callback(self.i,1)
        self.delete.assert_not_awaited()
        self.i.user.id = 7
        await n.withdraw.callback(self.i,1)
        self.delete.assert_awaited_once()
        await self.pick(5)
        self.assertEqual([r["movie"] for r in n.active(1)],[2,3,4,5])
        await n.nominations.callback(self.i)
        self.assertIn("3/3",self.i.response.send_message.await_args.kwargs["embed"].footer.text)

    async def test_clear(self):
        await self.pick(2)
        await n.clear.callback(self.i,"CLEAR")
        self.i.permissions.administrator = True
        await n.clear.callback(self.i,"no")
        self.assertEqual(len(n.active(1)),1)
        await n.clear.callback(self.i,"CLEAR")
        self.assertFalse(n.active(1))

    async def test_failure(self):
        self.room.send.side_effect = bot.discord.Forbidden(MagicMock(status=403),"Denied")
        await self.pick(1)
        self.assertFalse(n.active(1))
        self.room.send.side_effect = None
        await self.pick(2)
        self.delete.side_effect = bot.discord.Forbidden(MagicMock(status=403),"Denied")
        await n.withdraw.callback(self.i,1)
        self.assertEqual(len(n.active(1)),1)
