# The Projectionist · The Midnight Reel

## 1. Create and install the bot
Open https://discord.com/developers/applications and choose New Application. Name it The Projectionist, accept the terms and create it. On Bot, leave all privileged intents off.

Under Installation enable Guild Install. Select Discord Provided Link and set Guild Install scopes to applications.commands and bot. Grant View Channels, Send Messages and Embed Links. Save, open the install link, choose Add to Server and authorize The Midnight Reel. You need Manage Server. The bot stays offline until you start Python.

## 2. Prepare CachyOS
Open a terminal in the extracted the-projectionist folder. If Python is missing, install it with your system package manager. Run once in Bash or fish.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest
cp -n .env.example .env
chmod 600 .env
```

## 3. Connect privately
Open .env in a local text editor. In the portal under Bot, use Reset Token for the new bot, then copy the token directly into DISCORD_TOKEN after the equals sign. Never share it or show it in screenshots. If exposed, reset it immediately and replace the local value.

In Discord, enable User Settings → Advanced → Developer Mode. Right-click The Midnight Reel and choose Copy Server ID. Put those digits in GUILD_ID. Leave TMDB_READ_TOKEN blank for now. Save the file.

## 4. Start and check
Run `.venv/bin/python bot.py` in the project folder. Wait for the online message and try /ping in The Midnight Reel. If commands are missing, confirm the server ID and installation scopes, then reload Discord. This project syncs the entire guild command list for this application, so use the new dedicated app.

Use /configure to select your movie night text channel (Manage Server required). Check /settings after restarting to confirm SQLite saved it. No announcements are sent. Keep the terminal running while using the bot. Ctrl+C stops it.

## 5. Enable movie cards
Visit https://www.themoviedb.org/settings/api and request API access if needed. Save the API Read Access Token in TMDB_READ_TOKEN locally, restart the bot and try /movie title:Arrival. Select a suggestion by year or submit a plain title for the first match. Results are private. Before public distribution, review TMDB branding and attribution requirements at https://developer.themoviedb.org/docs/faq.

Keep .env and reel.sqlite3 private. Back up the database while the bot is stopped.

## 6. Movie nominations
After restarting, use /configure and select only the nominations option to set the nominations channel. Leave channel blank to keep existing movie night announcements. The bot needs View Channel, Send Messages and Embed Links there. Check /settings. A fresh /movie search gives you a private Nominate button for three minutes. Pressing it publicly posts the card with your name to the selected channel. Each member gets three active picks. Duplicate TMDB IDs are blocked server-wide.

Use /nominations to see the server list and /withdraw number to remove a pick and its post. Managers can withdraw any pick. Administrators can use /clear-nominations with CLEAR to delete all active posts and picks. Use these commands instead of manually deleting posts. Run one bot instance. Voting is a future step.

## 7. Voting
Restart the bot. With at least two films nominated, an administrator can use /start-vote in the desired public voting channel. The optional minutes field accepts 1–10080 and defaults to 1440. Give members access to the nominations channel for movie card links. Cast or change one vote privately. /vote-status shows your choice and the deadline. Administrators also see total turnout. The bot stores member IDs and choices locally until the round ends.

The bot checks deadlines every 15 seconds while online and catches up on restart. A tie starts one fresh runoff of equal length among the leaders. A second tie or no votes means no winner. Results appear in the voting channel. Administrators can /end-vote early or /cancel-vote without a winner. Nominations are frozen during voting and retained afterward. Use /clear-nominations only when you want to delete all nomination posts and reset everyone's slots.

## 8. Screening nights
Run /settings to check the announcement channel, Movie Night role and Midnight Theatre voice channel. If needed, set theatre and movie_role using /configure. The bot only requests mentions for that role, and sends silently if it cannot mention it.

Members with Manage Server can publish with /schedule when:YYYY-MM-DD HH:MM (24-hour Phoenix time). Discord shows the time locally. Use the optional nomination number from /nominations for a specific film or an older winner. New winners are remembered automatically. Scheduling posts immediately. Keep the bot online for reminders at 24 hours, 1 hour and 15 minutes. Missed reminders are combined into one on restart before showtime.

Use /upcoming to find screening numbers. Managers can use /attendance, /reschedule and /cancel-screening with those numbers. Rescheduling keeps RSVPs. Changes and cancellations notify the configured role. RSVP choices are stored with Discord user IDs in the local database.

## 9. The Archives
Use /configure archives to choose a text channel. The bot checks every minute and posts finished screenings there without pinging a role. If configured later, it posts missing cards. Cancelled screenings are skipped. Missing runtimes are retried through TMDB when configured.

The Attending RSVP at showtime determines who can rate and review. Use /history for screening numbers, /rate for half-point scores from 1 to 10, and /review to write or edit a review. Spoilers are hidden by default. Reviews identify their authors and can be read by server members through /ratings with reviews enabled. The archive card shows aggregate scores. /my-stats shows personal attendance and scores. /top-movies combines ratings across screenings of the same TMDB movie. Ratings and reviews are stored locally with Discord user IDs.

## 10. Community features
Restart the bot once to register all 27 commands. No extra permissions or keys are needed.

- /trivia gives each member three private questions per Arizona day. Resume with the same command. A correct answer earns one point. The daily quiz is shared across the server and uses archived movie years when available.
- /recommend accepts an optional favorite title. Otherwise it uses up to three of your highest-rated films scored at least 7/10, falling back to popular movies. The bot excludes archived, scheduled and nominated films. Suggestions stay private until you press Nominate.
- /streak counts consecutive completed screenings marked Attending, including your longest run. Times reflect scheduled runtimes.
- /achievements tracks ten personal badges based on archived RSVPs, ratings, reviews and trivia.
- /leaderboard ranks attendance, current streak, reviews or all-time trivia points. Ties share a rank. Members can see ranked names and counts. Results appear only to the requester.

The bot stores quiz questions, member IDs and answer correctness in the local SQLite database. Keep the database private. Stop the bot before making a backup.

## 11. Run in the background on CachyOS
The included systemd user service assumes the checkout is in ~/Projects/the-projectionist. Stop the foreground bot with Ctrl+C before starting the service. Run the following as your normal user.

```sh
mkdir -p ~/.config/systemd/user
install -m 644 the-projectionist.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now the-projectionist.service
systemctl --user is-active the-projectionist.service
```

To start at boot without signing in and keep running after logout, use `loginctl enable-linger "$USER"` if authorized. This applies to the entire user service manager. The computer must remain on, awake, and connected. For unattended hosting on another machine, run only one bot instance at a time. Transfer the stopped database privately and set up credentials separately.

After code or credential changes run `systemctl --user restart the-projectionist.service`. Inspect logs locally with `journalctl --user -u the-projectionist.service -n 30`. To return to manual operation run `systemctl --user disable --now the-projectionist.service`. Keep a separate private backup of reel.sqlite3 while stopped. Git contains only source and documentation.
