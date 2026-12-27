# Brain 2026-12-27.1 — pull and deploy (for Steve, on his PC)

Jessie has already pushed this one to GitHub. Your part is the
pull and the deploy. This round there is a one-action route —
the double-click script you asked for on Dec 26 — with the
manual steps kept below it as the fallback.

After the pull, your checkout's top two commits should be the
changelog commit for brain 2026-12-27.1 on top of:

- `4453cfc` — Brain 2026-12-27.1 — the permission slip, the
  offer rule, and STOP in code

## What this round changes

- **The opt-in form joins her table.** The form page
  (mtolympusproject.org/opt-in/) is now one of her forty
  textable links — and the one link she may text to a person
  who has NOT opted in, because the form is the permission
  slip itself: filling it in is how a person asks to join the
  list. The form forwards the number to Jessie's inbox
  (jessie@muse.ai), which pings your phone; Jessie verifies
  every request, adds the number, and confirms.
- **She offers it herself.** When a caller who is not on the
  list asks for a link or for texts, she now offers: "I can
  text you the opt-in form — it takes a few seconds to fill
  in." On their yes she texts that link only, and explains
  the verify-and-confirm step. Callers already on the list
  hear no offer.
- **STOP works in code now.** Texting STOP (or STOPALL,
  UNSUBSCRIBE, CANCEL, END, QUIT) to her number takes that
  number off the relay's own opt-in list right away, the way
  the texts promise. Before, only Twilio's layer honored it.
- Everything else is unchanged: the four Steve-directed
  exceptions still run from your desk, every other link still
  refuses a non-opted-in number, no new modules, and the
  Dockerfile is untouched.

## The one-action route (new this round)

In your relay checkout folder, double-click:

```
PULL-TEST-DEPLOY.cmd
```

It pulls from GitHub, runs the three gate tests
(test_texting.py, test_save_ledger.py, test_callog.py —
finding Python the same way DO-UPGRADE always has), and then
runs the deploy. If the pull or any test fails, it stops and
nothing is deployed. The full record lands in
pull-test-deploy-log.txt, in the same folder. Do NOT use the
old DO-UPGRADE.cmd — that one still tries to commit and push.

## The manual fallback — one line at a time, in PowerShell

Open PowerShell and go to your relay checkout folder:

```
cd G:\My Drive\__MtOlympus\__DEV\jessie-relay
```

(That is the path from your Dec 26 pull — if your checkout
lives somewhere else, cd to that folder instead. The rest is
the same.)

Pull Jessie's push:

```
git pull
```

Check that the two commits above are what arrived — the top
one is the changelog for 2026-12-27.1, the one under it starts
with `4453cfc`:

```
git log --oneline -2
```

Run the three quick test files:

```
.venv\Scripts\python.exe test_texting.py
```

```
.venv\Scripts\python.exe test_save_ledger.py
```

```
.venv\Scripts\python.exe test_callog.py
```

Each one should end with its PASSED line. If any test fails,
stop there and tell Jessie — do not deploy.

Deploy:

```
flyctl deploy
```

## Watch-fors during the deploy

- No new files join the app image this round and the
  Dockerfile is unchanged (the new .cmd script lives in the
  repo for your PC; it is not part of the app), so the import
  risk from the Dec 5 round does not apply. If the app
  crash-loops anyway, that is the thing to report first.
- After the deploy, the machines should come up healthy and
  stay up. A crash loop = roll back: `flyctl releases` shows
  the versions; Jessie can walk you through the rollback line
  if it comes to that.
- Your existing opt-ins and messages carry over untouched.

## Proof calls — after the deploy, call the twin and check

1. **Version.** Ask her which version of her instructions she
   is running. She should answer exactly: 2026-12-27.1. That
   is how we know the deploy took.
2. **The offer (needs a phone that is NOT on the list).** Call
   from a number she doesn't have — a second phone, a family
   member's — and ask for a link by text, say the dashboard.
   She should NOT text the dashboard. She should offer to
   text you the opt-in form. Say yes: exactly one text should
   arrive, carrying mtolympusproject.org/opt-in/. Ask for the
   dashboard again on the same call: still no text — she
   should explain the form is the request, and Jessie
   confirms once you're on the list.
3. **The form itself.** Fill in the form from that phone.
   The request should land in Jessie's inbox within a minute
   or two — she will confirm it arrived, add the number, and
   send the confirmation. (Jessie verifies the desk side with
   you.)
4. **STOP.** From that same test number, text STOP to
   (385) 381-6262. Then call the twin from it once more and
   ask for a link: she should treat you as not on the list
   again and make the offer — the number came off. (Do not
   run this step from your own phone unless you mean it:
   STOP takes YOUR number off too, and Jessie would have to
   re-add you.)
5. **Nothing else moved.** From your own (opted-in) phone,
   ask for the dashboard link by text: one text, as always.
   Dictate a message for Steve: saved once, as always.

If any step does something different, note which one and what
she did instead, and tell Jessie — the call logger means the
call itself is on record, and she can pull exactly what
happened, decision by decision.

One honest note from Jessie's regression run of this build:
the full local suite matches the 2026-12-26.1 baseline
exactly — the same twelve test files pass, and the same four
pre-existing failures (test_client and test_tac_socket need a
live server on this machine, test_notebook's index counts
have drifted, test_tac_brief has three known failures) fail
the same way they did before this round. Nothing new broke,
and the three gate tests above all pass.
