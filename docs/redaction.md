# What to blur on a shared screen

A reel of a talk exists so viewers can see how a tool works. Blur the private
**words** on the screen, never the screen itself. (Kyle, on the Talk #5 draft:
"whenever you show a screen, you basically blocked out the entire screen. It's
kind of pointless." And: "Just be reasonable about what you take out.")

## The rule

Blur a word when a stranger watching the reel could learn something private
from it. Keep everything else readable.

| Hide (blur the word or the line) | Keep (leave it readable) |
|---|---|
| Real people's names other than the presenters: staff, family, members, contacts | The presenters' own names, and the names of the presenters' bots ("Vince Vega", "Dr. Eggbot", "Jules") |
| Customer, client and company names; private project or deal names | A bot's avatar and the way it is personalized |
| Money: revenue, prices, balances, invoice totals ("$12,400", "4.5M USD") | Generic task and chat text ("Submit marketing by Friday", "Q3 roadmap", "10 tasks") |
| Personal details: a child's name, school or age, a personal e-mail inbox, health details, a home address, a town | Product and site names ("Asana", "Claude", "asana.com", a public repo path) |
| E-mail addresses, phone numbers, keys and tokens, card numbers | Menus, buttons, headings, labels, dates |
| Links and IDs that point at one record ("app.asana.com/0/1203344556/list", "...?id=77") | The layout of the app: panes, columns, the shape of a workflow |

When unsure, ask whether the word identifies a person, a customer or an amount.
If it does not, keep it.

### Member talk videos: who spoke stays visible (Kyle, 2026-12-14)

For Pipeline AI member talk recordings, "the names of who was asking a question
in a meeting and who was presenting in a meeting is not a problem." So in those
videos:

- Keep the faces and Meet name tiles of presenters and of people who ask questions.
  Don't add them to a terms file and don't blur them.
- Still blur the private things people show or say on a shared screen: other people
  named on that screen (contacts, staff, family), clients, money, personal details,
  records. The table above still applies to everything on the screen share.
- This covers member videos only. Decks, Slack posts and public material keep the
  stricter no-member-names rule in the Pipeline AI talks CONFIDENTIALITY file.

## How the bot applies it

- `--redact` with no value is `--redact auto`: OCR reads the frames the reel shows and
  blurs only the matching words. Built in: e-mail addresses, phone numbers, keys and
  tokens, card numbers, SSNs, money amounts and links that carry an ID.
- Names, clients, projects and places can't be told from ordinary words by a pattern.
  List them in a terms file (`--redact-terms names.txt`: one per line, `re:` for a
  regular expression, `#` for comments) and include the OCR misreadings the leak check
  turns up. Talk #3's file (people, companies, medical words and their OCR variants)
  is the model to copy.
- A hand-drawn `redactions.json` is for the few spots OCR can't read, like an image
  of text, and its boxes should be about the size of a word or a line. The run
  **refuses** boxes, drawn or found, that cover more than 40% of the shared screen at once
  (of the whole frame when nobody is sharing), and names the time ranges. `--allow-large-blur` overrides this, but only for a screen that
  is private from edge to edge, such as someone's personal inbox shown by accident.
- `--redact text` blurs every line of text; it has the same problem, is held to the same
  40%, and is rarely the right choice for a reel.

## Check by eye

For a talk video, this is the privacy part (P1 to P5) of the checklist in [aoi-standard.md](aoi-standard.md).

`clipbot check-redaction` reads the rendered reel back for anything still readable, and
`clipbot check-coverage` compares the masked copy with the original for a screen that is hidden too much.
After that, look at each distinct screen at full size or zoomed in. Every sensitive
word should be gone, and the screen should still be readable. A screen that is a grey
smear fails the check, just as a readable client name does.

## Full talk videos

The full recording of a talk is masked differently: keep the shared content, black out the rest of the
desktop. See [full-video-masking.md](full-video-masking.md).
