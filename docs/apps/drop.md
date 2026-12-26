# Drop: send files to your shuffy

Open **Drop** on shuffy. It shows an address and a six-digit code. On a phone or computer on the **same Wi-Fi**, type the address into the browser (like `192.168.1.23:8080`), enter the code and choose your files.

- Music (mp3, flac, ogg, opus, m4a, aac, wav, wma, aiff) goes to your music. Other files go to the shared folder.
- Several files can be sent at once. Both screens show how far they are.
- A file you already have is not replaced: the new one gets a number, like `Song (2).mp3`.
- Keep the page and Drop open until everything has arrived. Holding the knob leaves Drop and stops what is still on its way.

Nothing has run on a real shuffy yet. Drop has been tried in the simulator on a computer.

## How safe it is

Drop speaks plain HTTP, without encryption. **Anyone else on the same Wi-Fi who records its traffic can read the code and the files while you send them**, and could then send files to your shuffy while Drop is open. Use it on a network you trust, such as your own at home.

What protects you:

- It only runs while Drop is open.
- It only takes files in. Nothing on the card can be seen, fetched or deleted through it.
- Nothing is accepted without the code. There is a new one each time you open Drop. After 10 wrong codes it takes no more until you click the knob for a new one. Without the code, somebody can still open the empty upload page, and can use up those 10 tries so that you have to click.
- Another website open in your browser cannot send files to shuffy.
- It keeps 64 MB of the card free.

## If it does not work

| | |
|---|---|
| shuffy says "No Wi-Fi" | Join a network in Settings |
| The page does not open | Is the phone on the same Wi-Fi? Guest networks often keep devices apart. Type the address with its number after the `:` |
| "The connection broke" | The phone lost the Wi-Fi or the page was closed. Nothing half is kept, send the file again |
| "The card is full" | Delete some files |

Folders cannot be sent, only files, so an album arrives as loose songs.

## For app writers

[Drop](../../software/apps/drop) is a sample of a file app, with the permissions `network` and `files-write`. `receive.py` is the web server, `main.py` the screens. Files are written through `app.files`, which shows a file under its name only once it is complete.

To use a network port an app needs `network`, and the port must be 1024 or higher.
