import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import bot
import storage
import voting as v


class Voting(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(storage, "DB", Path(folder.name)/"vote.db"))
        self.rows = [dict(id=k,title=f"Film {k}") for k in range(1,4)]
        self.p = v.new_poll(self.rows,99,5)
        self.p["message"] = 100
        self.i = MagicMock(guild_id=1,channel_id=99,response=AsyncMock(),followup=AsyncMock(),
                           edit_original_response=AsyncMock())
        self.i.user.id = 22
        self.room = MagicMock(send=AsyncMock(return_value=MagicMock(id=100)))
        self.room.get_partial_message.return_value.edit = AsyncMock()
        self.i.channel = self.room
        self.i.client.get_partial_messageable.return_value = self.room

    async def test_commands(self):
        c = bot.Projectionist(1,"")
        commands = [cmd.to_dict(c.tree) for cmd in c.tree.get_commands(guild=c.server)]
        self.assertEqual(len(commands),27)
        self.assertTrue(v.Panel().is_persistent())
        self.i.permissions.administrator = False
        await v.start.callback(self.i,5)
        self.room.send.assert_not_awaited()
        self.i.permissions.administrator = True
        await v.start.callback(self.i,5)
        self.room.send.assert_not_awaited()
        with patch.object(v.picks,"active",return_value=self.rows):
            await v.start.callback(self.i,5)
            await v.start.callback(self.i,5)
        self.room.send.assert_awaited_once()
        self.assertEqual(storage.poll(1)["duration"],300)
        self.assertIsNone(storage.poll(2))
        self.assertIn("locked",await v.picks.submit(self.i,{}))
        await v.picks.withdraw.callback(self.i,1)
        await v.picks.clear.callback(self.i,"CLEAR")
        self.assertIn("locked",self.i.followup.send.await_args.args[0])
        await v.cancel.callback(self.i)
        self.assertIsNone(storage.poll(1))

    async def test_change_and_close(self):
        storage.save_poll(1,self.p)
        for k in ["1","2"]:
            self.i.data = {"values":[k]}
            await v.Ballot(self.p).children[0].callback(self.i)
        p = storage.poll(1)
        self.assertEqual(p["votes"],{"22":"2"})
        self.assertEqual(v.summary(p).to_dict(),v.summary(self.p).to_dict())
        self.i.permissions.administrator = False
        self.i.user.id = 42
        await v.status.callback(self.i)
        self.assertNotIn("Film 2",self.i.response.send_message.await_args.args[0])
        self.assertIn("Film 2",await v.close(self.i.client,1,p))
        self.assertIsNone(storage.poll(1))

    async def test_tie(self):
        p = self.p
        for _ in range(2):
            v.cast(p,1,"1")
            v.cast(p,2,"2")
            await v.close(self.i.client,1,p)
            if "result" not in p:
                self.assertEqual(set(p["films"]),{"1","2"})
                self.assertFalse(p["votes"])
        self.assertIn("Runoff tied",p["result"])

    async def test_expiry(self):
        self.p["end"] = 1
        self.assertFalse(v.cast(self.p,22,"1"))
        self.assertIn("without any votes",await v.close(self.i.client,1,self.p))
        many = v.new_poll([dict(id=k,title="Film") for k in range(50)],99,15)
        many["message"]=1
        self.assertEqual(len(v.Ballot(many,3).children[0].options),5)
