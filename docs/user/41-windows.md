---
section: Using Kokpit Hub
---
# Your Windows computer

The Kokpit Hub program for Windows 10 and 11 shows the whole app, and lets the server use this computer, if you allow it, as
long as the program is open.

## Install it

Download it from the [releases page](https://github.com/extrapirattaz/kokpit-hub/releases/latest) and open it. It looks for
your server on the network and proposes it; you can also type its address. Then sign in with your account. The program is not
signed: Windows may warn, **More info → Run anyway**.

It adds itself to the Machines page: name, processor, memory, disks, graphics cards.

## Harnesses on this computer

The model is on the server, the work is on the PC: its folder, its programs, its files.

1. **Settings → Engine → This computer → Allow**.
2. On each harness, the row **On (this computer)** installs it, or uses the one you already have.
3. In a project, under the message box: the harness menu, **Windows**. The first time, choose the project's folder on the PC.

Nothing of the harness is changed: it is the publisher's program, with its own permissions - see [Harnesses](engines).
While it works, it reaches the models and the connections of the server through this computer; no other program can use that way.
From the server come its instructions, your skills, the files you attach and the sign-ins of your online connections (MCP). Your
keys stay on the server.

**Rights.** By allowing it, you let the server run any command on this computer with your rights: say yes only to your own
server, at the address you know. A harness has the rights of the program. To install something for the whole system, **Restart as administrator**
(Windows asks you). Go back to a normal user when it is done.

## The same folder on both sides

A project can live on the server and on the PC at once. In the harness menu of the project, **Sync**: choose the folder on the
server, the folder on the PC, and **Keep both folders the same**. Both ways, in the background, while the program is open.

- When a file is removed on one side, the other side keeps it in `.kokpit-corbeille`. Nothing is destroyed.
- When both sides changed the same file, the PC's version is kept and the server's one is put beside it.
- Left on their own side: files over 32 MB, `.git`, `node_modules`, `.venv`, `target` and `__pycache__`.

**Stop** ends it; both folders stay as they are.

## SSH

The **SSH** page connects the PC to the server with your own SSH key: a terminal, the services of the server on addresses only
this PC can use, and a folder of the PC shown live to the server while you are connected.

## If something does not answer

- *"… is not connected"*: open the Kokpit Hub program on that computer.
- The harness is said "not installed there": **Settings → Engine**, its row for this computer, **Install**.
- The page does not open: check the server's address (**Machines**, or start the program with `--change`).
