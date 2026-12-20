"""Kokpit Hub: the "Talk to it" panel of Local models, for an image checkpoint of the server's ComfyUI (the other kinds
go through the local models' own address, api/local_models.py). Ephemeral: the workflow ends on PreviewImage, which
ComfyUI keeps in its temp folder (emptied when it restarts), never in its output folder; the image comes back to the
page as data and nothing is written by Kokpit. Owner only."""
from __future__ import annotations

import asyncio
import base64
import secrets
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..local_models import COMFY_URL
from ..security import require_auth

router = APIRouter(prefix="/api/kokpit/try", tags=["kokpit"], dependencies=[Depends(require_auth)])
WAIT_S = 300
_busy = asyncio.Lock()                                   # one try at a time: ComfyUI is shared with real work


class ComfyIn(BaseModel):
    model: str = Field(max_length=300)                   # comfyui/checkpoints/<file>
    prompt: str = Field(min_length=1, max_length=4000)


def workflow(ckpt: str, prompt: str, side: int, seed: int) -> dict:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": "blurry, low quality, watermark"}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": side, "height": side, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
                                                   "latent_image": ["4", 0], "seed": seed, "steps": 25, "cfg": 6.5,
                                                   "sampler_name": "dpmpp_2m", "scheduler": "karras", "denoise": 1}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "PreviewImage", "inputs": {"images": ["6", 0]}},
    }


@router.post("/comfy")
async def comfy(body: ComfyIn):
    prefix = "comfyui/checkpoints/"
    if not body.model.startswith(prefix) or ".." in body.model:
        raise HTTPException(400, detail={"error": "bad_model", "message": "only an image checkpoint of ComfyUI"})
    ckpt = body.model[len(prefix):]
    side = 512 if any(k in ckpt.lower() for k in ("1.5", "1_5", "v1-5", "sd15")) else 1024
    if _busy.locked():
        raise HTTPException(429, detail={"error": "busy", "message": "an image is already being made"})
    async with _busy, httpx.AsyncClient(timeout=30) as cl:
        try:
            r = await cl.post(f"{COMFY_URL}/prompt", json={"prompt": workflow(ckpt, body.prompt, side, secrets.randbelow(2**31)),
                                                         "client_id": "kokpit-try"})
            if r.status_code != 200:
                raise HTTPException(400, detail={"error": "refused", "message": f"ComfyUI refused it: {r.text[:300]}"})
            pid = r.json()["prompt_id"]
            end = time.monotonic() + WAIT_S
            while time.monotonic() < end:
                await asyncio.sleep(1.5)
                h = (await cl.get(f"{COMFY_URL}/history/{pid}")).json().get(pid) or {}
                imgs = (h.get("outputs") or {}).get("7", {}).get("images") or []
                if imgs:
                    i = imgs[0]
                    v = await cl.get(f"{COMFY_URL}/view", params={"filename": i["filename"], "subfolder": i.get("subfolder", ""),
                                                                 "type": i.get("type", "temp")})
                    return {"image": "data:image/png;base64," + base64.b64encode(v.content).decode(), "size": side}
                if (h.get("status") or {}).get("status_str") == "error":
                    raise HTTPException(400, detail={"error": "failed", "message": "ComfyUI could not make it"})
        except httpx.HTTPError as e:
            raise HTTPException(502, detail={"error": "comfy_down", "message": f"ComfyUI does not answer: {e}"}) from None
    raise HTTPException(504, detail={"error": "timeout", "message": "no image after 5 minutes"})
