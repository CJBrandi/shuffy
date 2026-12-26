# Sounds, shared files, file picker: plan

Second half of step 3 of the app platform, without Nearby and Drop.

## Decided here, for the owner to correct
1. **Apps never touch the sound card.** The core prepares the volume, reads it back, starts `aplay` on
   shuffy's limited output and hands the app only the pipe into it. So the limit holds for every app, and
   the sandbox opens nothing for `sound`. (The design let apps use ALSA directly, which could go around the limit.)
2. **Files are ordinary files.** `files` lets the app see `/srv/shuffy`; `files-write` also lets it write, as
   group `shuffy-files`. The group is not `shuffy`, which may use the `shuffy` command.
3. **Music stays where it is**, in `/srv/music`; `/srv/shuffy/music` is a link to it.
4. **The picker is drawn by the core** and hands over one open file.
5. Sound files are WAV.

## Order
1. `shuffy/files.py` (paths, atomic writing) + `app.files` + sandbox + installer. Commit.
2. Opened files over the app socket + `sound` service + `app.sound`. Commit.
3. `app.pick_file` in the core. Commit.
4. Guides, hardware checklist, Mac and Debian suites.
