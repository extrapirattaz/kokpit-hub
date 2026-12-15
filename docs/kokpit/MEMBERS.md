# People and devices

The owner keeps the full control room. **Members** (family, friends, a guest) get a small chat page on their phone or
computer, limited to what the owner switched on.

## Set up

1. Turn on local models: Settings -> Features -> Local models, then install a model (Ollama).
2. Open `https://<your server>/kokpit/admin` while signed in.
3. Add a person, switch on their features, tick their models, set their daily token limit.
4. Press **New pairing code**. On their device, open `https://<your server>/kokpit/` (or one of the
   [apps](../../apps/README.md)) and type the code. It works once, for 15 minutes.

A new person gets Chat and Advisers, **no model until you tick one**, and 200,000 tokens a day.

## What the owner controls

| Control | Effect |
|---|---|
| Pause (one person or everyone) | every request is refused at once |
| Features: Chat, Work, Code, Advisers | a switched-off feature is refused by the server, not just hidden |
| Models | only ticked models can be called. "All" leaves out servers you typed in (they may be paid or remote); Ollama's `cloud` models are never offered |
| Tokens a day | the model is asked for no more than what is left; `0` means no limit |
| Nickname | the name shown to you and on their page |
| Priority, 1 to 5 | when several people ask at once, the server answers two at a time (one per GPU); the others wait by priority, then by arrival, and see their place |
| Allowed hours | outside `HH:MM-HH:MM` (it may cross midnight) every request is refused; empty means any time |
| Minutes a day | each minute with their page in front, or an answer running, counts once; refused when used up; `0` means no limit |
| Revoke a device | that device must pair again |
| Remove a person | their devices are unpaired; their conversations are kept in the database |

## What a member can do

- **Chat**, **Work** (with attached text documents) and **Code** (a programming assistant) with a local model.
- **Advisers**: ideas, reading, planning (always ends with a review), writing critic, model guide.

These are conversations with a model. A member gets **no agent, no tool, no terminal, no file of the server, no memory
of the owner, no cloud model**. Real agent sessions for members are deliberately not offered: a session loads the
owner's memory and connectors and holds the owner's keys.

## How it is separated

- Members are not users of the control room. They have their own device cookie (`kk_device`) accepted only under
  `/kokpit/`; every route of the control room refuses it (a test walks them all).
- Pairing codes and device tokens are stored hashed. Wrong codes are rate limited.
- A question is counted as soon as it reaches the model, even if the member presses Stop. Each person may keep at
  most 20 million characters of conversations.
- Data is in `kokpit.db` in the server's state folder, readable by its account only. **The owner of the server can
  read members' conversations** in that file: tell the people you invite.

## Outside your home network

Use `https` (for example Tailscale or a reverse proxy with a certificate). In plain `http` the pairing code and the
device cookie travel in clear; the apps accept `http` only for local network addresses.
