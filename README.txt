CLAWS CARD STUDIO
In the Claws of the Eagle card editor
======================================

THIS COPY (LITE, 2026-11-28)
This is the Lite copy, made for sharing. It starts with an empty card list
and no card art, so it's small enough to zip and send. Make a card with
New card, pick its picture with Browse..., fill in the form and bake it.
Everything else works the same as in the full studio.


WHAT IT IS
Card Studio is a small Windows program for making and editing the Claws of the
Eagle cards. You fill in a card's title, type, power, blood, text and art, you
see the finished card update as you type, and you bake it to a print-ready JPG.
It works offline. Nothing gets uploaded anywhere.


STARTING IT
1. Keep the whole CardStudio folder together. The program needs everything in it.
2. Double-click "Start Card Studio.bat".
3. The window opens full screen. If Windows shows a blue "Windows protected your
   PC" box the first time, click "More info" and then "Run anyway". That appears
   because the program isn't signed by a publisher, not because anything is wrong.

You don't need to install Python or anything else. The fonts it uses (Palatino
Linotype and Georgia) come with Windows.

Only one copy of Card Studio can be open at a time. If you double-click it
again, it tells you it's already open, so two windows can't overwrite each
other's work.


THE WINDOW
Left side: the card list.
  - "All decks" picks which deck to show: one character, every Land card,
    all equipment, or one equipment folder (german, soviet, occult and so on).
  - "All cards" filters by status. The status badge on each row means:
      OK          The card is complete.
      NEEDS SPEC  The card is missing type, power, rarity or other required
                  fields. It can't be baked until those are filled in.
      STUB TEXT   The card works but its text is still placeholder text.
      STALE       The JPG on disk is out of date: the card engine or a shared
                  setting (a deck-wide look, a text position for every card
                  on a blank) changed after it was baked. Baking the card,
                  or Bake stale only, refreshes it.
      HOLD        Someone asked for this card to be left alone for now. Bake
                  deck skips it. The note in the form says why.
      ART MISSING The card's picture isn't on this computer (or no picture
                  has been picked yet). The preview shows the card with an
                  empty dark art window labelled ART MISSING. Pick art with
                  Browse... to fix it. The status filter "Art missing" lists
                  every card like this.
  - The search box matches titles and ids.
  - Buttons: New card, Duplicate, Delete, Bake deck, Contact sheet,
    Open exports (opens your output folder with the finished JPGs),
    Bake stale only, Bake list to review, and Output folder... (changes where
    finished JPGs go).
  - New card makes a card for the deck that's showing. With Land showing, it
    makes a Land card; with one equipment folder showing (for example SOVIET
    EQUIPMENT), it makes a card for that folder.
  - Delete doesn't destroy anything. It moves the card out of the card list
    into cards_RETIRED.json, where it can be brought back. Its JPGs stay.

Middle: the form for the selected card. Under it: Save card, Revert, Reload
cards.json, Bake to review and Bake this card.
Right: the live preview and a Warnings box.


CARD TYPE
Every card is one of five types. Pick it in the Card type box in the Card
section of the form:
  Spell      A one-time effect. Shows the book icon.
  Trap       Played face down. Shows the bear-trap icon.
  Equipment  Shows the pack icon. Subtype: one-shot, magical, or blank for a
             regular item.
  Power      Units and characters that fight. Keeps the power fist.
             Subtype: unit or character.
  Land       A place that stays in play (a Location). Shows the map icon.
The type picks the small icon in the power pocket, so changing it changes how
the card looks. (Card type replaced the old Attacker tick box, which the
card engine never used.)


CARD DETAILS
The Card details section of the form holds the other fields the rules read:
  - Subtype, which goes with Card type (see above).
  - Owner: the character the card belongs to, or "none" for cards anyone can
    play at their printed price.
  - Support (yes or no), Tags (separated by commas, for example: priest,
    human) and Rule source (a note on where the rules text came from).
A blank box leaves that field off the card. New cards get these filled in.

Nation (equipment) is only for German and Soviet equipment, because it picks
the German or Soviet equipment frame. Occult and religion equipment leave it
blank; their deck banner (OCCULT EQUIPMENT, RELIGION EQUIPMENT) files them.


FILLING IN A "NEEDS SPEC" CARD
1. Set the status filter to "Needs spec" and click the card.
2. If the card shows ART MISSING, press Browse... next to Art and pick its
   picture first. Until the card is filled in, the preview shows the old baked
   JPG if there is one on this computer, or a plain NEEDS SPEC placeholder.
3. Fill in Type, Power, Blood, the description and the flavor text.
   Rarity sets itself from Blood, so you don't pick it.
4. Tick "show the bake on disk instead" above the preview to compare your
   version with the old JPG.
5. Press Save card (Ctrl+S), then Bake this card (Ctrl+B).


RARITY
Rarity follows the card's Blood cost automatically:
  0 wood, 1 stone, 2 iron, 3 silver, 4 gold, 5 blood, 6 gemstone.
Power is the damage the card deals and its strength in a fight. It doesn't set
the rarity. Blood can't go above 6.
Equipment can't go above Blood rarity, so an equipment card that costs 6 blood
stays Blood.
A gemstone card uses its character's own gem blank, and that's filled in for you.
Each character gets only one gemstone card.
Tick "set by hand" next to Rarity only if you truly need to override it.


ART
  - Browse... picks a picture. Art from outside the studio folder is copied into
    assets\art\_imported so the studio keeps working if you move the folder.
  - The Lite copy comes with no card art. A new card shows ART MISSING until
    you pick a picture with Browse.... Nothing breaks if art is missing.
  - Zoom slider, or the mouse wheel over the preview, makes the art bigger.
  - The arrow buttons nudge the art by the "step" amount. You can also drag the
    art in the preview with the mouse.
  - The art is pinned to the top of the window, so it can move up but not down
    past the top edge.
  - Reset art puts zoom and nudge back to normal.
  - Zoom and nudge are saved with the card when you press Save.


WARNINGS
The Warnings box under the preview checks the house rules as you type:
  - A second Gem card for the same character (each character gets one Gem).
  - A Gem blank on an equipment card (equipment tops out at Blood).
  - Blood over 6.
  - A rarity that doesn't match the blood cost (only when it was set by hand).
  - Text that doesn't fit the text box. Shorten the description or flavor.
  - Text moved so far that part of it gets cut off.
  - Missing fields that stop the card from baking.
A warning doesn't stop you from saving. It tells you what to fix.


BAKING
  - The first time you bake, Card Studio asks which folder the finished JPGs
    should go in. Pick any folder you like (for example Documents\Claws cards).
    It remembers that folder in studio_settings.json. To change it later,
    press Output folder... under the card list.
  - Bake this card writes one JPG. If the card's art is missing, it asks
    first, and a yes bakes the card with an empty dark art window. It won't do
    that over an earlier bake that shows art: pick the art first.
  - Bake deck bakes every ready card in the deck shown on the left. It skips
    cards marked NEEDS SPEC, HOLD or ART MISSING and tells you how many.
  - Bake stale only does the same, but only for cards marked STALE.
  - Before a bake, if a card's art has changed since its last bake, a window
    shows the last bake next to the new art. Choose Bake anyway, Skip these
    (bake the rest of the deck), or Cancel.
  - Nothing is ever deleted. A bake first moves the card's old JPG into
    <your output folder>\_older_versions\<card id>_<date time>\. That
    includes the old file when the card's title (and so its file name)
    changed.
  - Bake to review (one card) and Bake list to review (the list on the left)
    make draft JPGs in a new folder each time:
    <your output folder>\_REVIEW\studio_<name>_<date time>\. A list also gets
    a contact sheet there. Drafts never replace a finished JPG and don't
    change cards.json.
  - Contact sheet makes one overview image of the deck shown on the left.
  - Finished JPGs go to <your output folder>\<character>\<folder>\. Contact
    sheets go to <your output folder>\_contact_sheets\.


WHERE THINGS ARE SAVED
  cards.json         Every card. Save card writes it straight away. If another
                     program changed cards.json while the studio was open,
                     Save keeps those changes and writes only your card. It
                     asks first if the same card was changed in both places.
                     Reload cards.json shows the other program's changes.
  cards_RETIRED.json Cards taken out with Delete.
  studio_settings.json  The output folder you picked. Delete it to be asked
                     again.
  Your output folder Baked JPGs and contact sheets.
  assets\            Card blanks, gem blanks, masks, textures, the power fist
                     and type icons, plus any art you've picked with Browse...
  _backup\cards_json A copy of cards.json made every time the studio opens.
                     The last 30 are kept. If something goes wrong, close the
                     studio and copy the newest backup over cards.json.
  studio_log.txt     Error details, if anything goes wrong. Send this file to
                     Samuel with a note about what you were doing.


SHARING
To give someone else the studio, zip the whole folder and send it.
They unzip it anywhere (Desktop, Documents, a USB stick) and double-click
"Start Card Studio.bat". The _backup folder and studio_log.txt can be left out.


FOR SAMUEL (REBUILDING THE PROGRAM)
The program is built from app\card_studio.py and engine\claws_engine.py.
After changing either one, run tools\build_exe.bat to rebuild
"Card Studio\Card Studio.exe". It needs Python with PyInstaller, Pillow and
numpy. The --selftest check is written for the full studio's card list, so
it doesn't apply to this empty Lite copy.
