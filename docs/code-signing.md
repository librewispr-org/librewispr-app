# Code signing policy

A signature shows who published a program, and that nobody changed it afterwards.

## State

The files have **no signature that Windows or Apple vouches for yet**, so both systems show a warning at first launch. The [installation guide](install.md) explains how to proceed, and how to compare a download with `SHA256SUMS.txt`.

There is a second signature, which Windows and macOS don't know about. The list of checksums of a release can be signed with the project's own **update key**, as `SHA256SUMS.txt.sig` (Ed25519). LibreWispr [updates itself](install.md#new-versions) only
to files on a list that carries it. Such an update isn't stopped by the warnings, because LibreWispr has checked it, and because neither system marks the files that a program downloads as coming from the internet.

For macOS, the project can also sign with a **certificate that it made for itself**. Apple doesn't vouch for that one, so the warning stays. But macOS then takes each new version for the same app, and what you have allowed stays allowed. Version 0.9.3 and earlier don't have it. Next to **Update now**, LibreWispr says whether your copy does.

For Windows, the project intends to apply to the [SignPath Foundation](https://signpath.org), which signs free software without charge. This page describes the rules for that. It will say so when the first signed version is released.

## Where the files come from

- Every published file is built by [GitHub Actions](https://github.com/librewispr-org/librewispr-app/actions), on computers of GitHub, from the source code in [this repository](https://github.com/librewispr-org/librewispr-app). The [build script](../.github/workflows/build.yml) is part of it.
- For Windows, only LibreWispr's own files will be signed: `LibreWispr.exe`, `sotto-cli.exe` and the installer. Libraries of other projects, such as Qt, are included as those projects publish them.
- Each version is approved by hand before it is signed for Windows or with the update key. Only the certificate for macOS is used by the build itself. It can't put anything on a computer: an update needs the update key, too.
- The private half of the update key isn't on GitHub, and no build has it. The list of a release is signed by hand on an approver's own computer, after [its files were checked](../CONTRIBUTING.md#the-update-key).

## Roles

| Role | Who |
| --- | --- |
| Authors, who may change the source code | [buck3y](https://github.com/buck3y) |
| Reviewers, who check changes proposed by others | [buck3y](https://github.com/buck3y) |
| Approvers, who allow a version to be signed | [buck3y](https://github.com/buck3y) |

## Privacy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it. The question to GitHub whether there is a new version is a switch in the first run, which is on and can be turned off there or in Settings. [What is stored, and when LibreWispr uses the network](privacy.md)

## Removing LibreWispr

[How to remove it, and what stays behind](install.md#removing-librewispr)

## Reporting a problem

If a file that claims to be LibreWispr behaves in an unexpected way, please [open an issue](https://github.com/librewispr-org/librewispr-app/issues/new/choose).
