# Security policy

Kokpit Hub starts coding agents with wide rights on your machines, so a hole matters. Thank you for reporting it with care.

## Report a vulnerability

**Never in a public issue, discussion or pull request.** On the repository: *Security* → *Report a vulnerability*
([direct link](https://github.com/extrapirattaz/kokpit-hub/security/advisories/new)).

Please say:

- the version (`kokpit status`) and how it is installed;
- what an attacker can do, and from where (the Internet, the home network, another user of the server, a conversation, a web page
  or a file read by an agent);
- the steps to see it, and any idea of a fix.

A hole that is also in the original project is worth reporting there too:
[Harness Maxxing](https://github.com/makushingu/harness-maxxing/security).

## Which version

Only the latest version is corrected. Update with `kokpit update`.

## What counts

The server (`server/`, `core/`), the interface (`web/`), the installers, the programs (`apps/`, `link/`, `cli/`), the skills and
templates shipped. Not: what a harness does with the permissions you gave it, a hole of a harness or an engine itself (tell its
publisher), a scanner's report that shows no effect.
