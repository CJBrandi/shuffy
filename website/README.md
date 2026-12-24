# shuffy website

One static page that shows and explains shuffy. Plain HTML, CSS and JavaScript: no build step, no dependencies, nothing loaded from other sites.

    python3 -m http.server -d website    # from the repository root, then open http://localhost:8000

## Hosting it

Copy this folder to your host and serve `index.html`. All paths to its own files are relative, so it also works in a subfolder such as `/shuffy/`. Keep the slash at the end of that address (redirect `/shuffy` to `/shuffy/`), or the files will not be found.

Once the address is known, edit the head of `index.html`: make `og:image` a full `https://` URL and add `og:url`, so that shared links show the picture.

## What is what

| File | Job |
|---|---|
| `index.html` | all the text |
| `assets/style.css` | the look. Colors are at the top |
| `assets/player.js` | the working screen and knob. Copies the layout, font and timing of `software/shuffy/ui.py` and `buttons.py` |
| `assets/plate.jpg`, `knob.png` | the device without its knob, and the knob that turns on top. Their positions in `style.css` are percentages of `plate.jpg`, so keep its shape and crop |
| `assets/font.png` | the display's letters, 6 x 11 pixels each |
| `assets/share.jpg` | the picture for shared links, 1200 x 630 |

The part list, files and guides are linked from GitHub, so they stay up to date by themselves.
