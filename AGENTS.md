# Roleplay Desk
![Strix CI](https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml/badge.svg) [Strix CI](https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml)

Keep recordings, résumés, transcripts, and machine-specific configuration out of Git.
Only trusted main-branch code should execute on the self-hosted runner.

![Release](https://github.com/newdarwindev/roleplay-desk/actions/workflows/release.yml/badge.svg) [Release](https://github.com/newdarwindev/roleplay-desk/actions/workflows/release.yml)

Keep CI and deployment limited to trusted main. Do not run pull request code on Strix. Publish only the public CA certificate and its fingerprint from Strix. Never export either private key.

![Guide screenshots](https://github.com/newdarwindev/roleplay-desk/actions/workflows/guide.yml/badge.svg) [Guide screenshots](https://github.com/newdarwindev/roleplay-desk/actions/workflows/guide.yml)

![Publish guide](https://github.com/newdarwindev/roleplay-desk/actions/workflows/pages.yml/badge.svg) [Publish guide](https://github.com/newdarwindev/roleplay-desk/actions/workflows/pages.yml)

Record only the synthetic Playwright fixtures in Strix CI. Keep generated media outside Git. Publish the same verified Actions archive with the release and on Pages.
