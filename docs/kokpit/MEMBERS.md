# People and devices

The owner keeps the full control room. **Members** (family, friends, a guest) get a small chat page on their phone or
computer, limited to what the owner switched on.

## Set up

1. Turn on local models: Settings -> Features -> Local models, then install a model (Ollama).
2. Open **People** in the app (or `https://<your server>/kokpit/admin`) while signed in.
3. Add a person: a name, a password and a role. Switch on their features, tick their models, set their daily token
   limit.
4. On their device, open `https://<your server>/kokpit/` (or one of the [apps](../../apps/README.md)) and sign in with
   the name and the password. Without a password, press **New pairing code** and type the code there instead: it works
   once, for 15 minutes.

A new person gets Chat and Advisers, **no model until you tick one**, and 200,000 tokens a day.

## Roles

| Role | Signs in | Gets |
|---|---|---|
| Administrator | on the app's own sign-in page: their name, then their password | the whole app, like the first account: they add, change and block people too. Several administrators are allowed; each needs a password of 12 characters or more (8 for a user) |
| User | on the member page | only what an administrator allows them (below) |

A new password or a new role signs out every device of that person.

## What the owner controls

| Control | Effect |
|---|---|
| Pause (one person or everyone) | every request is refused at once |
| Features: Chat, Work, Code, Advisers, Work with tools | a switched-off feature is refused by the server, not just hidden. **Work with tools** (off by default) is the person's **Sandbox** tab: the Work model reads public websites, runs commands and makes files in a sandbox of its own: of your home folder it sees the installed programs only, and nothing of your workspace and its memory, your skills, your MCP servers, your devices, the other services of this server or your home network; one answer at a time, three open sandboxes at most; a new conversation, another tab or leaving the page deletes it, conversation included. Pausing the person or switching this off stops the answer being written |
| Models | only ticked models can be called. "All" leaves out servers you typed in (they may be paid or remote); Ollama's `cloud` models are never offered |
| Tokens a day | past it, the next message is refused; `0` means no limit. A chat asks for no more than what is left, but in **Work with tools** an answer begun under the limit runs to its end |
| Nickname | the name shown to you and on their page |
| Priority, 1 to 5 | when several people ask at once, the server answers two at a time (one per GPU); the others wait by priority, then by arrival, and see their place |
| Allowed hours | outside `HH:MM-HH:MM` (it may cross midnight) every request is refused; empty means any time |
| Minutes a day | each minute with their page in front, or an answer running, counts once; refused when used up; `0` means no limit |
| Advisers | the built-in advisers and those the administrators write (the Advisers menu: a name and how it answers); each person may be limited to some of them |
| Transcription models | the Whisper models a person may pick for dictation; none ticked: the server's own choice |
| Revoke a device | that device must pair again |
| Remove a person | their devices are unpaired; their conversations are kept in the database |

## What a member can do

On a phone the page looks like the chat apps people know: the conversations behind the menu button, a new
conversation with **+**, one rounded box to write in with its buttons inside (documents, dictation, send).

- **Chat**, **Work** (with attached text documents) and **Code** (a programming assistant) with a local model.
- **Advisers**: ideas, reading, planning (always ends with a review), writing critic, model guide, and those the
  administrators add.

In Chat each model is listed once, without its engine: the server picks the engine and the widest context. A person may
change the model of a conversation at any time: the new model first reads all of it again, and the page says so. When a
conversation is longer than what the model can hold, the older part becomes notes and the model searches the full text
when it needs a detail. Nothing is deleted.

Advisers search the Internet (public pages only) and answer from what they read, with their sources. The model guide also
knows how Kokpit works (`server/maxxing/kokpit_guide.md`) and what you measured on your server: write it in
`kokpit_guide.md` in the server's state folder.

These are conversations with a model. In them a member gets **no agent, no terminal, no file of the server, no memory
of the owner, no cloud model**. Only **Work with tools**, off by default, runs an agent with commands: in a sandbox that
holds none of the owner's memory, connectors or keys. One way home cannot be told apart from a website: the public
address of your own box, if it answers its settings page to the inside. Protect that page with a password. Agent sessions outside such a sandbox are deliberately not offered.

## How it is separated

- Members are not users of the control room. They have their own device cookie (`kk_device`) accepted only under
  `/kokpit/`; every route of the control room refuses it (a test walks them all).
- Pairing codes and device tokens are stored hashed. Wrong codes are rate limited.
- A question is counted as soon as it reaches the model, even if the member presses Stop. Each person may keep at
  most 20 million characters of conversations.
- Data is in `kokpit.db` in the server's state folder, readable by its account only. **The owner of the server can
  read members' conversations** in that file: tell the people you invite.

## A folder for one person

The conversations of a person can also be kept as files (one `.md` to read, one `.json` with everything, and the notes of
the long ones), written again after each answer. Set on the server only, no page can choose a path:

```
python -c "from maxxing import kokpit_access as a; a.set_folder('<member id>', '/home/you/chat sam')"
```

## Outside your home network

Use `https` (for example Tailscale or a reverse proxy with a certificate). In plain `http` the pairing code and the
device cookie travel in clear; the apps accept `http` only for local network addresses.
