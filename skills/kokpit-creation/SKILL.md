---
name: kokpit-creation
description: Make an image (or run a ComfyUI workflow) on this server's local ComfyUI, nothing sent to the cloud. Use when the user asks to create, generate or draw an image, an illustration, a texture or a picture, says "création", or hands a ComfyUI workflow in API JSON to run.
---

# Kokpit creation (local ComfyUI)

ComfyUI is the server's own (`http://127.0.0.1:8188`). Other services share it: never stop, restart, update or
reconfigure it, never install or delete a model; one job at a time.

## 1. Look first
- `curl -s http://127.0.0.1:8188/system_stats` - it answers, and which GPU. No answer: say ComfyUI is not running,
  stop there.
- Models really there: `curl -s http://127.0.0.1:8188/object_info/CheckpointLoaderSimple` (`ckpt_name` list). Use only
  a name from that list; never invent one.
- `curl -s http://127.0.0.1:8188/queue`: something is running? Say so, and wait for it.

## 2. Queue the job
A workflow in API format (the user's own, or this SDXL one: fill the prompt, the checkpoint and a random seed):

```json
{"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
 "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": "PROMPT"}},
 "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": "blurry, low quality, text, watermark"}},
 "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
 "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
       "latent_image": ["4", 0], "seed": 12345, "steps": 30, "cfg": 7, "sampler_name": "dpmpp_2m",
       "scheduler": "karras", "denoise": 1}},
 "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
 "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "kokpit"}}}
```

Write it to a file, then `curl -s -X POST http://127.0.0.1:8188/prompt -H 'Content-Type: application/json'
--data "{\"prompt\": $(cat workflow.json)}"` -> `prompt_id`. A refused workflow returns `node_errors`: report them.

## 3. Fetch the result
Poll `curl -s http://127.0.0.1:8188/history/<prompt_id>` every few seconds (10 minutes at most). Its `outputs` list
the files: download each with `/view?filename=...&subfolder=...&type=output` into the topic's `attachments/` folder
and show it to the user. Say the prompt, the checkpoint, the seed and the size used, so the image can be made again.

Never claim an image was made when the history shows no output: say what failed.
