import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,MagicMock,patch
import archives as a
import storage
import screenings as s


class Archives(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(storage,"DB",Path(folder.name)/"archive.db"))
        self.now = self.enterContext(patch("archives.time.time",return_value=10000+169*60))
        self.i = MagicMock(guild_id=1,response=AsyncMock(),followup=AsyncMock())
        self.i.user.id = 2
        self.client = self.i.client
        self.client.server.id = self.i.guild.id = 1
        self.client.get_guild.return_value = self.i.guild
        self.room = MagicMock(id=8,send=AsyncMock(return_value=MagicMock(id=56)))
        self.i.guild.get_channel.side_effect = lambda k:self.room if k==8 else None
        self.edit = AsyncMock()
        self.client.get_partial_messageable.return_value.get_partial_message.return_value.edit = self.edit
        self.e = dict(id=1,title="Interstellar (2014)",start=10000,movie=157336,
                      answers={"2":"Attending","3":"Maybe","4":"Can't attend"},
                      card={"description":"⭐ 8.5/10  •  ⏱ 2h 49m  •  US PG-13"})
        s.save(1,self.e)
        s.update(1,archives=8)

    async def test_cutoff(self):
        self.now.return_value -= 1
        await a.tick(self.client)
        self.assertFalse(a.archived(1))
        self.now.return_value += 1
        await a.tick(self.client)
        await a.tick(self.client)
        self.room.send.assert_awaited_once()
        self.assertTrue(self.room.send.await_args.kwargs["view"].is_persistent())
        self.assertEqual(a.get(1,1)["archive_message"],56)
        self.assertFalse(a.archived(2))

    async def test_backfill(self):
        s.update(1,archives=None)
        await a.tick(self.client)
        self.assertTrue(a.archived(1))
        self.room.send.assert_not_awaited()
        s.update(1,archives=8)
        await a.tick(self.client)
        self.room.send.assert_awaited_once()

    async def test_cancel(self):
        s.save(1,dict(self.e,cancelled=True))
        await a.tick(self.client)
        self.assertFalse(a.archived(1))

    async def test_scores(self):
        await a.tick(self.client)
        for u in (3,4,5):
            self.i.user.id=u
            await a.submit(self.i,1,value=9)
            await a.submit(self.i,1,text="hidden")
        self.i.user.id=2
        for v in (8,9.5,9.2,0,11):
            await a.rate.callback(self.i,1,v)
        self.assertEqual(a.get(1,1)["scores"],{"2":9.5})
        self.assertFalse(a.get(1,1)["reviews"])
        self.assertEqual(self.edit.await_count,2)
        await a.top.callback(self.i)
        self.assertIn("9.5/10",self.i.response.send_message.await_args.args[0])

    async def test_reviews(self):
        await a.tick(self.client)
        await a.submit(self.i,1,text="first")
        await a.submit(self.i,1,text="twist || secret")
        e = a.get(1,1)
        self.assertEqual(len(e["reviews"]),1)
        self.assertNotIn("secret",a.Reader(e).content)
        self.assertIn("secret",a.Reader(e,reveal=True).content)
        await a.review.callback(self.i,1)
        self.assertEqual(self.i.response.send_modal.await_args.args[0].body.default,"twist || secret")
        self.i.message.id=56
        await a.Panel().children[0].callback(self.i)
        self.assertEqual(len(self.i.response.send_message.await_args.kwargs["view"].children[0].options),19)

    async def test_unknown_runtime(self):
        s.save(1,dict(self.e,card={}))
        self.client.tmdb=""
        await a.tick(self.client)
        self.assertFalse(a.archived(1))
        a.retry.clear()
