import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import community as c
import storage


class Community(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(storage,"DB",Path(folder.name)/"test.db"))
        self.i = MagicMock(guild_id=1,response=AsyncMock(),followup=AsyncMock())
        self.i.user.id = 7
        self.i.client.tmdb = "test"
        self.day = self.enterContext(patch.object(c,"today",return_value="2030-01-01"))
        for n in range(1,7):
            e = dict(id=n,start=n,archived=True,title=f"Example {n} (2001)",runtime=90,
                     movie=n,answers={"7":"Maybe" if n==4 else "Attending","8":"Attending" if n!=1 else "Maybe"},
                     scores={"7":9} if n==5 else {}, reviews={}, card={})
            c.screenings.save(1,e)

    async def test_streaks(self):
        events = c.archives.archived(1)
        p = c.profile(events,7)
        self.assertEqual((p["current"],p["best"],p["minutes"]),(2,3,450))
        self.assertEqual(c.streaks(events,8),(5,5))
        self.assertEqual(c.streaks([],7),(0,0))
        self.assertEqual(c.streaks(events,42),(0,0))
        await c.streak.callback(self.i)
        await c.achievements.callback(self.i)
        self.assertIn("3/10",self.i.response.send_message.await_args.kwargs["embed"].title)

    async def test_tie(self):
        await c.leaderboard.callback(self.i)
        args = self.i.response.send_message.await_args.kwargs
        self.assertEqual(args["embed"].description.count("**1.**"),2)
        self.assertTrue(args["ephemeral"])
        self.assertEqual(args["allowed_mentions"].to_dict()["parse"],[])

    async def test_trivia(self):
        day = c.today()
        quiz = c.quiz(1,day)
        self.assertEqual(len(quiz),3)
        self.assertIn("Example",quiz[-1][0])
        await c.trivia.callback(self.i)
        view = self.i.response.send_message.await_args.kwargs["view"]
        first = view.children[quiz[0][1].index(quiz[0][2])]
        await first.callback(self.i)
        await first.callback(self.i)
        self.assertEqual(tuple(c.progress(1,day,7)),(1,1))
        self.assertEqual(tuple(c.progress(1,day,8)),(0,0))
        self.assertEqual(c.quiz(1,day),quiz)
        for idx in (1,2):
            _,options,correct = quiz[idx]
            c.answer(1,day,7,idx,options.index(correct))
        self.assertEqual(c.totals(1),{"7":3})
        self.assertEqual(c.totals(2),{})
        self.assertIsNone(c.round_view(1,7,day)[1])
        self.day.return_value = "2030-01-02"
        self.assertIsNone(c.answer(1,day,8,0,0))
        self.assertEqual(tuple(c.progress(1,c.today(),7)),(0,0))

    async def test_fresh_recommendation(self):
        results = {"results":[{"id":5},{"id":7},{"id":8},{"id":9,"adult":True},{"id":10}]}
        with patch.object(c.cards,"get",return_value=results) as fetch, \
             patch.object(c.cards,"lookup",return_value={"id":10,"title":"New"}) as lookup, \
             patch.object(c.nominations,"active",return_value=[{"movie":7}]), \
             patch.object(c.screenings,"upcoming",return_value=[{"movie":8}]):
            await c.recommend.callback(self.i)
            fetch.assert_awaited_once_with("test","movie/5/recommendations")
            lookup.assert_awaited_once_with("test","tmdb:10")
            args = self.i.followup.send.await_args.kwargs
            self.assertTrue(args["ephemeral"])
            self.assertEqual(args["view"].children[0].label,"Nominate")

    async def test_cold_start(self):
        with patch.object(c.cards,"get",return_value={"results":[]}) as fetch:
            await c.recommend_film("test",2,3,None)
            fetch.assert_awaited_once_with("test","movie/popular")
        with patch.object(c.cards,"search",return_value=[{"id":33,"title":"Arrival"}]), \
             patch.object(c.cards,"get",return_value={"results":[{"id":10} ]}) as get, \
             patch.object(c.cards,"lookup",return_value={"id":10}):
            film,reason = await c.recommend_film("test",2,3,"Arrival")
            get.assert_awaited_once_with("test","movie/33/recommendations")
            self.assertIn("Arrival",reason)
        with patch.object(c.cards,"get",side_effect=TimeoutError):
            await c.recommend.callback(self.i)
            self.assertIn("try again",self.i.followup.send.await_args.args[0].lower())

    async def test_quiz_rotation(self):
        prompts = [q[0] for d in range(1,8) for q in c.quiz(2,f"2030-01-{d:02d}")]
        self.assertEqual(len(set(prompts)),21)
