# AAEP v1.1.1

**The VoiceOver and Orca bridges are on PyPI.** Nothing else changed: no specification change, no schema change, and no behaviour change in any package that was already published.

```bash
pip install aaep-voiceover-bridge   # macOS
pip install aaep-orca-bridge        # Linux
```

If you are on 1.1.0, you are current. The only reason to notice this release is if you wanted one of those two and found it was not installable.

## Why they were not there in 1.1.0

Both shipped in 1.1.0 as source in the repository, and both were left out of the release matrices. Publishing to PyPI through trusted publishing needs a publisher configured per project, and neither had one, so adding them to the matrix would have failed the release for two packages after the tag already existed. They have publishers now.

## Before you install either

Read the package's README first. Neither has been through a session with somebody who uses the screen reader it targets, and being installable does not change that. They are prototypes in the same sense the NVDA and Narrator ones are: the event handling is tested without the screen reader running, which is what made them tractable to write, and is also exactly what those tests cannot tell you.

**VoiceOver** needs *Allow VoiceOver to be controlled with AppleScript*, in VoiceOver Utility under General, which is off by default. Without it the bridge falls back to `say`, which is a system voice talking over VoiceOver rather than your own voice queued behind it. It says which path it is using when it starts.

**Orca** speaks through Speech Dispatcher, the same server Orca itself uses, so its announcements come out in your voice and queue against Orca's speech. Install `python3-speechd` if you can: without it the bridge uses `spd-say`, which cannot stop its own earlier speech, so an urgent announcement waits its turn.

## One fix to the release itself

The version gate read `pyproject.toml` and nothing else. npm publishes whatever version its manifest names, and the npm half of the workflow has no equivalent of the skip-existing check the Python half relies on, so a `package.json` left at the previous version would have published that version under the new tag with the run still passing. Fourteen Python packages and two npm packages are now all checked against the tag before anything is built.

Full detail is in [CHANGELOG.md](https://github.com/Ramseyxlil/aaep/blob/v1.1.1/CHANGELOG.md).
