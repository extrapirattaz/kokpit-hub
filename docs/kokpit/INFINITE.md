# Infinite mode

The third mode of the bar, beside Normal and Project: a chat that leaves nothing, with or without a computer of its own.

## What happens

1. The page and a process made for this conversation agree on a key (ECDH P-256, HKDF, one AES-256-GCM key each way).
   The key is not kept anywhere: closing the conversation ends it.
2. The Hub only carries sealed lines between the two (`kokpit_infinite.py`). It never holds the key, writes nothing and
   logs nothing of them.
3. The process (`core/bin/kokpit-core-<cpu> infinite`, in Rust) opens them, asks the model on this server's loopback
   address, and seals the answer. It runs in its own systemd unit: no swap, no core dump, closed to other programs of the
   same account, and every piece of its memory is cleared as soon as it is given back. Without systemd, what could not be
   held is said in **Protection**.
4. Leaving the mode, closing the tab or starting another conversation ends the process, and asks the model's server to
   drop its cache.

**Sandbox**: the model gets a real shell, inside Bubblewrap: this computer's programs read-only, two folders in memory,
no network, no other process, no file of anyone. What the model writes to the shell is not an argument, but a program it
starts shows its own arguments in this server's list of processes, as any program does. Files it makes can be downloaded;
what is not is erased with the conversation.

**Save the conversation** is the only way anything stays. It is sealed in the page with a key that a passphrase opens
(PBKDF2, 600,000 rounds). The server keeps sealed text only. A lost passphrase cannot be recovered: everything saved is
then erased.

## What it cannot promise

- The model's server has to read the text to answer it: it is in clear in its memory and the graphics card's while it
  answers. The erasure of its cache is confirmed for Ollama, SGLang and vLLM only; for another one the page says so.
- The administrator (root) of the server can read any memory while a conversation is open, and can change the page the
  Hub serves. The encryption keeps the text out of the Hub, its logs, its disk and its backups; it does not protect from
  the owner of the machine.
- Another program listening on the model's local port would receive the text.
- The browser frees its memory but nothing proves it was overwritten, and an extension can read any page.
- What is downloaded is an ordinary file from then on.
- It needs HTTPS, or `localhost`: browsers give no encryption to a plain `http://` page.

## Limits

4 conversations open at once, 500 saved, 2 GB for each folder of the sandbox. For the owner only. The Windows app's
desktop layout has no mode bar, so no Infinite there: use the classic layout. Linux only (x86_64, ARM64): the process
needs what the Linux kernel gives to close its memory.

Checks: `server/tests/test_kokpit_infinite.py`, `cargo test` in `core/`.
