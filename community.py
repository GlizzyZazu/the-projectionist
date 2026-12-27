"""Member features derived from archived RSVPs, ratings and private daily trivia."""
import json
import random
import re
from collections import Counter
from datetime import datetime
from typing import Literal

import discord
from discord import app_commands

import archives
import cards
import nominations
import screenings


def streaks(events, user):
    current = best = run = 0
    # Archives are newest first. Only a run touching the latest screening is current.
    for index, event in enumerate(events):
        if event["answers"].get(str(user)) == "Attending":
            run += 1
            best = max(best, run)
            if current == index:
                current += 1
        else:
            run = 0
    return current, best


def profile(events, user):
    user = str(user)
    attended = [e for e in events if e["answers"].get(user) == "Attending"]
    current, best = streaks(events, user)
    return dict(nights=len(attended), films=len({e["movie"] for e in attended}),
                minutes=sum(archives.runtime(e) or 0 for e in attended),
                ratings=sum(user in e["scores"] for e in attended),
                reviews=sum(user in e["reviews"] for e in attended),
                current=current, best=best)


def panel(title, description):
    embed = discord.Embed(title=title, description=description, color=0xBBA6F8)
    embed.set_author(name="☾  THE MIDNIGHT REEL")
    return embed


@app_commands.command(description="Check your current and longest run of consecutive screenings")
async def streak(i: discord.Interaction):
    events = archives.archived(i.guild_id)
    p = profile(events, i.user.id)
    text = (f"**Current**  {p['current']}   •   **Personal best**  {p['best']}\n"
            f"{p['nights']} screenings · {p['films']} different films · "
            f"{p['minutes']//60}h {p['minutes']%60:02d}m of scheduled film time")
    embed = panel("Your watch streak", text)
    recent = events[:10][::-1]
    if recent:
        marks = ["🟣" if e["answers"].get(str(i.user.id))=="Attending" else "⚪" for e in recent]
        embed.add_field(name="Recent screenings · newest on the right", value=" ".join(marks))
    embed.set_footer(text="An Attending RSVP counts when a screening enters the archives.")
    await i.response.send_message(embed=embed, ephemeral=True)


@app_commands.command(description="See your earned badges and progress toward the next ones")
async def achievements(i: discord.Interaction):
    p = profile(archives.archived(i.guild_id),i.user.id)
    p["trivia"] = totals(i.guild_id).get(str(i.user.id),0)
    badges = [
        ("Opening night","nights",1,"screening"),
        ("Regular","nights",5,"screenings"),
        ("Film collector","films",10,"different films"),
        ("Three in a row","best",3,"consecutive screenings"),
        ("Seven straight","best",7,"consecutive screenings"),
        ("The critic","ratings",5,"ratings"),
        ("First byline","reviews",1,"review"),
        ("Columnist","reviews",10,"reviews"),
        ("Sharp eye","trivia",1,"correct trivia answer"),
        ("Quiz champion","trivia",25,"correct trivia answers")]
    lines = []
    earned = 0
    for name,key,goal,unit in badges:
        done = p[key]>=goal
        earned += done
        lines.append(f"{'🏅' if done else '◯'} **{name}** · {min(goal,p[key])}/{goal} {unit}")
    await i.response.send_message(embed=panel(f"Achievements · {earned}/{len(badges)}","\n".join(lines)),ephemeral=True)


@app_commands.command(description="Browse the server's attendance, streak, review or trivia leaders")
async def leaderboard(i:discord.Interaction,
                      category:Literal["attendance","streak","reviews","trivia"]="attendance",
                      page:app_commands.Range[int,1]=1):
    if category=="trivia":
        counts = totals(i.guild_id)
    else:
        events = archives.archived(i.guild_id)
        counts = Counter()
        for e in events:
            counts.update(e["reviews"].keys() if category=="reviews" else archives.attendees(e))
        if category=="streak":
            counts = {u:streaks(events,u)[0] for u in counts}
    rows = sorted(((u,n) for u,n in counts.items() if n),key=lambda x:(-x[1],x[0]))
    lines = []
    rank = 0
    for pos,(user,n) in enumerate(rows):
        if pos==0 or n!=rows[pos-1][1]:
            rank = pos+1
        if (page-1)*10<=pos<page*10:
            lines.append(f"**{rank}.** <@{user}> · {n}")
    embed = panel(category.title()+" leaderboard","\n".join(lines) or "No scores on this page yet.")
    embed.set_footer(text=f"Page {page} of {max(1,(len(rows)+9)//10)}")
    await i.response.send_message(embed=embed,ephemeral=True,allowed_mentions=discord.AllowedMentions.none())


async def recommend_film(token,guild,user,favorite):
    events = archives.archived(guild)
    exclude = {e["movie"] for e in events+screenings.upcoming(guild)+[dict(r) for r in nominations.active(guild)]}
    seeds = []
    if favorite:
        matches = await cards.search(token,favorite)
        if not matches:
            return None,"I couldn't find that title. Try another favorite."
        seeds = [(matches[0]["id"],cards.label(matches[0]))]
    else:
        rated = sorted((e for e in events if e["scores"].get(str(user),0)>=7),
                       key=lambda e:e["scores"][str(user)],reverse=True)
        seeds = [(e["movie"],e["title"]) for e in rated[:3]]
    exclude.update(key for key,_ in seeds)
    for key,title in seeds+[(None,None)]:
        data = await cards.get(token,f"movie/{key}/recommendations" if key else "movie/popular")
        choices = [f["id"] for f in data["results"] if f.get("id") and not f.get("adult") and f["id"] not in exclude]
        if choices:
            film = await cards.lookup(token,f"tmdb:{random.choice(choices[:8])}")
            if film:
                return film,("Inspired by **"+discord.utils.escape_markdown(title)+"**" if title else
                             "Popular on TMDB · Rate films 7/10 or higher or enter a favorite for personal picks.")
    return None,"No fresh picks found. Try another favorite."


@app_commands.command(description="Get a private movie suggestion you can nominate")
@app_commands.describe(favorite="Optional movie title to use instead of your ratings")
async def recommend(i:discord.Interaction,favorite:app_commands.Range[str,1,100]|None=None):
    if not i.client.tmdb:
        return await i.response.send_message("TMDB isn't configured yet.",ephemeral=True)
    await i.response.defer(ephemeral=True)
    try:
        film,reason = await recommend_film(i.client.tmdb,i.guild_id,i.user.id,favorite)
        if not film:
            return await i.followup.send(reason,ephemeral=True)
        embed,view = cards.render(film)
        nominations.attach(view,film)
    except cards.ERRORS:
        return await i.followup.send("TMDB couldn't load a recommendation. Try again later.",ephemeral=True)
    await i.followup.send(reason,embed=embed,view=view,ephemeral=True)


# Original questions. The first option is the correct one before shuffling.
BANK = [
    ("Which shot moves the camera closer on a wheeled platform?","Dolly in","Tilt","Pan","Zoom out"),
    ("What is a foley artist most likely to record?","Footsteps","Dialogue translations","A string quartet","A director's commentary"),
    ("Which transition gradually blends one image into the next?","Dissolve","Smash cut","Jump cut","Iris out"),
    ("Which light is typically the main source in a three-point setup?","Key light","Fill light","Backlight","Practical"),
    ("Which credit usually goes to the director of photography?","Cinematography","Production design","Editing","Casting"),
    ("A character hears music from a radio in the scene. What is that music?","Diegetic","Non-diegetic","Voice-over","Silent"),
    ("Which camera move rotates horizontally from a fixed position?","Pan","Tilt","Crane up","Dolly back"),
    ("What do the numbers in an aspect ratio compare?","Width and height","Time and speed","Cost and revenue","Light and sound"),
    ("What does a storyboard show?","Planned shots","Final ticket sales","A cast payroll","A sound mix"),
    ("Which cut lets the next scene's audio arrive before its picture?","J-cut","L-cut","Freeze frame","Fade to black"),
    ("Which technique shifts sharp focus between subjects during a shot?","Rack focus","Time lapse","Whip pan","Cross-cutting"),
    ("What does ADR usually replace in postproduction?","Recorded dialogue","Costumes","Camera lenses","Set walls"),
    ("Which role tracks continuity between takes?","Script supervisor","Location scout","Gaffer","Composer"),
    ("What does a gaffer lead on a film set?","Lighting crew","Costume department","Stunt team","Casting team"),
    ("What is the opening image of a scene that shows its surroundings often called?","Establishing shot","Insert","Reaction shot","Extreme close-up"),
    ("Which technique photographs a physical model one frame at a time?","Stop motion","Rear projection","Motion capture","Dubbing"),
    ("Which camera move points the lens upward without raising the tripod?","Tilt up","Pan right","Track forward","Roll"),
    ("Which item marks a take and helps sync picture with sound?","Clapperboard","Light meter","Boom pole","Viewfinder"),
    ("What is a rough cut?","An early edit","A lighting plan","A stunt rehearsal","A costume fitting"),
    ("What does a boom operator position during a take?","Microphone","Focus ring","Projector","Slate"),
    ("What is a practical light?","A source visible in the scene","A camera filter","A sound cue","A type of cut")
]


def today():
    return datetime.now(screenings.ZONE).date().isoformat()


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS daily_quiz (
        guild INTEGER, day TEXT, quiz TEXT, PRIMARY KEY(guild,day))""")
    db.execute("""CREATE TABLE IF NOT EXISTS quiz_answers (
        guild INTEGER, day TEXT, user TEXT, question INTEGER, correct INTEGER,
        PRIMARY KEY(guild,day,user,question))""")


def totals(guild):
    with nominations.database() as db:
        schema(db)
        return dict(db.execute("SELECT user,sum(correct) FROM quiz_answers WHERE guild=? GROUP BY user",(guild,)))


def quiz(guild,day):
    with nominations.database() as db:
        schema(db)
        row = db.execute("SELECT quiz FROM daily_quiz WHERE guild=? AND day=?",(guild,day)).fetchone()
        if row:
            return json.loads(row[0])
        recent = db.execute("SELECT quiz FROM daily_quiz WHERE guild=? AND day<? ORDER BY day DESC LIMIT 6",
                            (guild,day)).fetchall()
        used = {q[0] for item in recent for q in json.loads(item[0])}
        questions = random.sample([q for q in BANK if q[0] not in used],3)
        movies = []
        for e in archives.archived(guild):
            match = re.fullmatch(r"(.+) \((\d{4})\)",e["title"])
            if match and not match[1].isdigit():
                movies.append(match.groups())
        fresh = [(title,year) for title,year in movies
                 if f"What is the release year on our archive card for {title}?" not in used]
        if fresh:
            title,year = random.choice(fresh)
            choices = [str(int(year)+n) for n in random.sample([-4,-3,-2,-1,1,2,3,4],3)]
            questions[-1] = (f"What is the release year on our archive card for {title}?",year,*choices)
        result = []
        for prompt,answer,*others in questions:
            options = [answer,*others]
            random.shuffle(options)
            result.append([prompt,options,answer])
        db.execute("INSERT INTO daily_quiz VALUES (?,?,?)",(guild,day,json.dumps(result)))
        return result


def progress(guild,day,user):
    with nominations.database() as db:
        schema(db)
        return db.execute("SELECT count(*),coalesce(sum(correct),0) FROM quiz_answers WHERE guild=? AND day=? AND user=?",
                          (guild,day,str(user))).fetchone()


def answer(guild,day,user,index,pick):
    if day!=today() or progress(guild,day,user)[0]!=index:
        return None
    _,options,correct = quiz(guild,day)[index]
    with nominations.database() as db:
        schema(db)
        saved = db.execute("INSERT OR IGNORE INTO quiz_answers VALUES (?,?,?,?,?)",
                           (guild,day,str(user),index,int(options[pick]==correct)))
        if saved.rowcount!=1:
            return None
    return "Correct! +1 point" if options[pick]==correct else f"The answer was **{correct}**."


def round_view(guild,user,day,feedback=""):
    questions = quiz(guild,day)
    index,points = progress(guild,day,user)
    if index>=len(questions):
        embed = panel(f"Daily trivia · {points}/{len(questions)}",feedback+"\nCome back after midnight Arizona time.")
        return embed,None
    prompt,options,_ = questions[index]
    embed = panel(f"Movie trivia · {index+1}/{len(questions)}",(feedback+"\n\n" if feedback else "")+discord.utils.escape_markdown(prompt))
    embed.set_footer(text=f"{points} correct · One attempt per question · /trivia resumes your game")
    view = discord.ui.View(timeout=180)
    for n,label in enumerate(options):
        button = discord.ui.Button(label=label,row=n//2)
        async def choose(i,pick=n):
            if i.user.id!=user or i.guild_id!=guild:
                return await i.response.send_message("Start your own game with /trivia.",ephemeral=True)
            message = answer(guild,day,user,index,pick)
            if message is None:
                return await i.response.send_message("This question has closed. Use /trivia to resume.",ephemeral=True)
            next_card,next_view = round_view(guild,user,day,message)
            await i.response.edit_message(embed=next_card,view=next_view)
        button.callback = choose
        view.add_item(button)
    return embed,view


@app_commands.command(description="Play three daily movie trivia questions or resume today's game")
async def trivia(i:discord.Interaction):
    embed,view = round_view(i.guild_id,i.user.id,today())
    await i.response.send_message(embed=embed,view=view,ephemeral=True)
