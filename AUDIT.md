# starfield-agent: audits

## Release review of 0.2.2 (2026-12-03)

- Two reviews ran on the changes from v0.2.1 to the release: a code review at high effort and a security review, both on Opus.
- The code review took one round (v0.2.1..58afbd6). It found nothing blocking: two older issues and five small notes. The notes about PRIVACY.md and DESIGN.md were fixed in a docs-only commit (fdc7e7a). The older issues wait for 0.3.0: an earlier `papyrus_ref` value that points at a stale folder hides later ones, and the help's path to your own settings file ignores `SFMOD_USER_CONFIG`.
- The security review took one round (v0.2.1..fdc7e7a) and found nothing. It confirmed that the launcher still ignores `papyrus_ref` in a project's settings file, so a cloned project can't choose the program it runs.
- What 0.2.2 fixes: the setup help of the Papyrus lookup server no longer tells you to set `papyrus_ref` in the project's `.claude/starfield-agent.json`, which the launcher never reads. A new test checks this.
