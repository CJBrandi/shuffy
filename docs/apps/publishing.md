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

The list is [catalog/index.json](../../catalog/index.json) in this repository. It is empty so far, and `shuffy install` finds it only once that file is on the main branch on GitHub.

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

## What is checked on installing

Id, name, version, permissions, size and checksum must be those of the entry. Ids that start with `shuffy.` are for shuffy's own apps. Whoever has an app installed gets updates only from the place it came from, and an app with the same id from somewhere else does not get what yours saved without a question. If a new version wants more permissions than before, shuffy asks first.

## Python packages

```toml
requires = ["requests>=2.31"]
```

They are installed for your app alone, from the Python package index. Only names and versions are allowed, and only packages that exist ready-built for the computer: on shuffy that is 64-bit ARM Linux. Most packages written in plain Python work; one that its author offers only as source does not.

Try this with `shuffy install`, not `shuffy sim my-game`: the simulator does not install packages.
