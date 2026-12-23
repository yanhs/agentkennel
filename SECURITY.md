# Security

## Report a problem privately

Use GitHub's private form: [Report a vulnerability](https://github.com/yanhs/agentkennel/security/advisories/new)
(the repository's **Security** tab). Only the maintainer sees it. Please don't open a public issue
for a hole that isn't fixed yet.

Helpful: the version (at the bottom of the dashboard's sidebar), how it was installed (script or
Docker), the steps, and what an attacker gets. Take keys, passwords and addresses out of logs first.

## What to expect

One person maintains AgentKennel, so there is no round-the-clock desk and no bug bounty. The aim is
a first answer within 3 days, and a fix or a plan within 14 days for anything that gives access to
a terminal. You are named in the release notes unless you'd rather not be.

## Supported versions

The latest release gets fixes; older ones don't. **⋯ → Update** in the dashboard, or the install
command run again, brings an install up to date.

## Known limits

What AgentKennel protects against and what it doesn't is in [docs/threat-model.md](docs/threat-model.md).
What is written there as "doesn't" is known; a way around something listed under "stops" is what
we'd like to hear about.
