# Give your app to others

Three ways, from quick to easy to find. All of them end in the same command, `shuffy install`.

| | Who installs it types | Checked by somebody |
|---|---|---|
| A file | `shuffy install snake-1.0.0.zip` | no |
| A GitHub repository with `shuffy.toml` at its top | `shuffy install github.com/yourname/snake` | no |
| The app list | `shuffy install snake` | yes |

Only a file has no updates. With a repository, `shuffy update` finds your newer version as soon as the number in `shuffy.toml` is higher. With the app list, as soon as your new entry is in the list.

## Make the file

```
shuffy pack snake
```

This checks the app and writes `snake-1.0.0.zip`. Hidden files (names that start with a dot), `__pycache__` and packages you made before stay out, links to other places are refused. An app may have 5000 files, 200 MB in all and 50 MB when packed. The same folder always gives the same file.

Try it before you give it away:

```
shuffy install snake-1.0.0.zip
```

## Get into the app list

The list is [catalog/index.json](../../catalog/index.json) in this repository. `shuffy install` and the Apps screen read it from the main branch on GitHub, so a change counts for everybody as soon as it is merged there. It has two small apps, which are also good to read:

| App | What it is | Source |
|---|---|---|
| Moonguard | A game: turn the knob to swing your moon into the path of the rocks | [catalog/apps/moonguard](../../catalog/apps/moonguard) |
| Timer | A kitchen timer that beeps and flashes when the time is up. Only while it is open: after you leave it, it keeps counting but cannot ring | [catalog/apps/timer](../../catalog/apps/timer) |

To get yours in:

1. Put the zip into a **release** of your GitHub repository.
2. `shuffy pack` printed an entry. Fill in `summary` (one short sentence), `author`, and `url`: the address of the file in your release.
3. Add the entry to `apps` in `catalog/index.json` and open a pull request.

The address must lead to a file that you uploaded, not to "Source code (zip)" or `/archive/`: GitHub makes those anew and their bytes may change, and then the checksum is wrong and nobody can install the app.

The pull request is read by a person, who looks at:

- does it do what the summary says, and nothing else
- does it ask only for the permissions it needs
- can its source be read, if it is not plain Python
- is the id yours: `io.github.yourname...` for your GitHub name

For a new version, change `version`, `url`, `sha256` and `size` in the same way.

The tests of this repository check the entries that are kept here (below). For an app in your own release they do not know yet what to do: whoever merges the pull request has to change `software/tests/platform/test_catalog.py` with it.

## Apps kept in this repository

```
catalog/
  index.json                  the list
  apps/timer/                 the sources: shuffy.toml, main.py, ...
  packages/timer-1.0.0.zip    every version that was ever in the list
```

The folder is the last part of the id. The address in the list is `https://raw.githubusercontent.com/CJBrandi/shuffy/main/catalog/packages/timer-1.0.0.zip`.

A new app, or a new version of one:

1. Change the sources, and raise `version` in `shuffy.toml`.
2. Pack it into `packages/`. From the top folder of the repository:

   ```
   shuffy pack catalog/apps/timer -o catalog/packages/timer-1.0.1.zip
   ```

3. In `index.json`, set `version`, `url`, `sha256` and `size` to what `shuffy pack` said and the new file name. A new app gets a whole entry.
4. Run the tests: `python -m pytest tests/platform/test_catalog.py tests/platform/test_catalog_flow.py` in `software/`.

**Never change or delete a packed file that was on main.** Somebody may still have the older list, and its entry must keep working. A change to the sources without a higher version makes the tests fail.

Packing the same folder again gives the same file on the same computer. Another computer may compress differently, so take the checksum of the file you commit. The tests compare what is inside, not the compressed bytes.

## What is checked on installing

Id, name, version, permissions, size and checksum must be those of the entry. Ids that start with `shuffy.` are for shuffy's own apps. Whoever has an app installed gets updates only from the place it came from, and an app with the same id from somewhere else does not get what yours saved without a question. If a new version wants more permissions than before, shuffy asks first.

## Python packages

```toml
requires = ["requests>=2.31"]
```

They are installed for your app alone, from the Python package index. Only names and versions are allowed, and only packages that exist ready-built for the computer: on shuffy that is 64-bit ARM Linux. Most packages written in plain Python work; one that its author offers only as source does not.

Try this with `shuffy install`, not `shuffy sim my-game`: the simulator does not install packages.
