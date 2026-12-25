# Fixture papers

Small, self-contained projects paperkit can build, used to exercise the parts
of it that a unit test cannot reach: a real engine run, a real bibliography,
and the checks reading a real PDF.

| Paper | What it is for |
|---|---|
| `minimal` | The smallest thing paperkit can build: one file, no bibliography. Everything clean. |
| `acmart` | A realistic venue class with a bibliography and a citation, under the `acm` profile. Everything clean. |
| `ieee` | The same for IEEEtran, under the `ieee` profile. Everything clean. |
| `lncs` | The same for Springer's llncs, under the `lncs` profile. Everything clean. |
| `lualatex` | The smallest LuaLaTeX build. Its font loader needs a home directory it can write, so the script also builds it in the image as a user id the image does not know. Everything clean. |
| `warnings` | Trips every warning-level check and goes over its page limit, without a single error. |
| `typst-minimal` | A plain Typst document with a bibliography. Clean. |
| `typst-ieee` | Typst Universe's IEEE template (`charged-ieee`), under `typst-ieee`. Clean. |
| `typst-acm` | Typst Universe's ACM template (`faithful-acmart`, sigconf), under `typst-acm`. Clean. |
| `usenix` | A two-column article whose acknowledgments start a second page. Over its one-page budget only because the `usenix` profile counts them: `--strict` exits 1, and would not under `base`. |

`warnings` is the interesting one. It contains, on purpose: a line with
trailing whitespace, a file with a non-ASCII character and no final newline, a
bibliography entry nothing cites, an overfull line, and a page limit of 1 for
a paper of 2 pages. None of that is an error, so `paperkit build` exits 0 and
`paperkit build --strict` exits 1.

Build them all and check those outcomes:

```bash
./scripts/build_fixtures.sh --docker   # through the image, needs only Docker
./scripts/build_fixtures.sh            # on this host, needs a TeX installation
PAPERKIT=.venv/bin/paperkit ./scripts/build_fixtures.sh --docker
```

The `fixtures` workflow runs the Docker form weekly, on demand, and whenever
the build-related code or these papers change.

The unit suite never builds them, since it must run without TeX; it only
loads their configuration files. Build output stays out of git.

These are test fixtures, kept small. The projects a new user should look at
are under `examples/`: one per profile, at the size of a real paper, each
with a commented configuration and a README, and built by the same script.
