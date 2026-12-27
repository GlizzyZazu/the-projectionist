import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,MagicMock,patch
from datetime import datetime, timezone

import screenings as s
import storage
import voting


class Screenings(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(storage,"DB",Path(folder.name)/"test.db"))
        self.now = self.enterContext(patch("screenings.time.time",return_value=1800000000))
        self.i = MagicMock(guild_id=1, response=AsyncMock(),followup=AsyncMock())
        self.i.client.tmdb = ""
        self.i.client.server.id = self.i.guild.id = 1
        self.i.client.get_guild.return_value = self.i.guild
        self.i.user.id = 5
        self.voice = MagicMock(id=77)
        self.voice.name = "🎥 Midnight Theatre"
        self.role = MagicMock(id=88,managed=False,mentionable=True,mention="<@&88>")
        self.role.name = "🎬 Movie Night"
        self.role.is_default.return_value = False
        self.i.guild.roles = [self.role]
        self.i.guild.voice_channels = [self.voice]
        self.i.guild.get_role.return_value = self.role
        self.i.message = MagicMock(id=8,edit=AsyncMock())
        self.room = MagicMock(id=66,send=AsyncMock(return_value=self.i.message))
        self.i.guild.get_channel.return_value = self.room
        self.i.client.get_partial_messageable.return_value.get_partial_message.return_value = self.i.message
        storage.channel(1,66)
        self.film = dict(movie=157336,title="Interstellar (2014)",id=1)
        s.update(1,winner=self.film)
        self.date = "2035-07-01 20:00"

    async def test_winner(self):
        p = voting.new_poll([self.film,dict(id=2,title="B",movie=2)],66,5)
        p["message"]=8
        voting.cast(p,8,"2")
        self.i.client.get_partial_messageable.return_value.send = AsyncMock()
        await voting.close(self.i.client,1,p)
        self.assertEqual(s.read(1)["winner"],dict(movie=2,title="B"))
        await s.create(self.i,self.date,None)
        self.assertEqual(s.upcoming(1)[0]["movie"],2)

    async def test_time_and_rsvp(self):
        self.assertEqual(s.parse(self.date),datetime(2035,7,2,3,tzinfo=timezone.utc).timestamp())
        with self.assertRaises(ValueError):
            s.parse("2001-01-01 12:00")
        with patch.object(s.nominations,"active",return_value=[self.film]):
            await s.create(self.i,self.date,1)
        args = self.room.send.await_args.kwargs
        self.assertEqual(args["allowed_mentions"].to_dict()["roles"],[88])
        self.assertEqual(args["allowed_mentions"].to_dict()["parse"],[])
        self.assertTrue(args["view"].is_persistent())
        for button in args["view"].children[:2]:
            await button.callback(self.i)
        self.assertEqual(s.upcoming(1)[0]["answers"],{"5":"Maybe"})
        await s.change(self.i,1,"2035-07-02 19:00")
        self.assertEqual(s.upcoming(1)[0]["answers"],{"5":"Maybe"})
        await s.change(self.i,1,None)
        self.assertFalse(s.upcoming(1))
        await args["view"].children[0].callback(self.i)
        self.assertIn("closed",self.i.followup.send.await_args.args[0])

    async def test_reminders(self):
        await s.create(self.i,self.date,None)
        start = s.upcoming(1)[0]["start"]
        for offset in (86400,3600,900,0):
            self.now.return_value = start-offset
            await s.tick(self.i.client)
            await s.tick(self.i.client)
        self.assertEqual(self.room.send.await_count,4)
        self.assertTrue(s.read(1)["events"]["1"]["closed"])

    async def test_late_restart(self):
        await s.create(self.i,self.date,None)
        self.now.return_value = s.upcoming(1)[0]["start"]-600
        await s.tick(self.i.client)
        await s.tick(self.i.client)
        self.assertEqual(self.room.send.await_count,2)
        self.assertEqual(len(s.read(1)["events"]["1"]["sent"]),3)

    async def test_permissions(self):
        self.i.permissions.manage_guild = False
        await s.schedule.callback(self.i,self.date)
        self.room.send.assert_not_awaited()
        self.role.mentionable = False
        self.room.permissions_for.return_value.mention_everyone = False
        await s.create(self.i,self.date,None)
        self.assertEqual(self.room.send.await_args.kwargs["content"],"")
        self.assertFalse(s.upcoming(2))

    async def test_repair_duplicate_counts(self):
        await s.create(self.i,self.date,None)
        e = s.upcoming(1)[0]
        e["card"]["fields"] = [{"name":"Genres","value":"Drama"}]
        for _ in range(3):
            self.assertEqual(len(s.embed(e).fields),2)
        self.assertEqual(len(e["card"]["fields"]),1)
        e["card"]["fields"].append({"name":"RSVP","value":"0 Maybe"})
        e["answers"] = {"5":"Maybe"}
        s.save(1,e)
        await s.tick(self.i.client)
        await s.tick(self.i.client)
        self.i.message.edit.assert_awaited_once()
        args = self.i.message.edit.await_args.kwargs
        self.assertEqual(args["allowed_mentions"].to_dict()["parse"],[])
        self.assertEqual([f.name for f in args["embed"].fields],["Genres","RSVP"])
        self.assertIn("1 Maybe",args["embed"].fields[-1].value)
        self.assertEqual(s.upcoming(1)[0]["answers"],e["answers"])
        self.room.send.assert_awaited_once()
