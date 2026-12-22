"""Kokpit: one ready ComfyUI workflow per family of image and video model, for "Talk to it" (api/kokpit_try.py), and
where a creation is kept in a project. A model whose family is not here has no "Talk to it" button."""
from __future__ import annotations

import os
import re
from datetime import datetime

from . import kokpit_projects as projects

CREATIONS = "Créations"
MAIN_FOLDERS = ("checkpoints", "diffusion_models", "unet")      # the rest are parts of a model (VAE, encoders...)
NOT_WANTED = "blurry, low quality, distorted, watermark"


def family(model_id: str) -> str:
    """"" = no workflow for this one. `model_id`: comfyui/<folder>/<file>."""
    parts = model_id.split("/", 2)
    if len(parts) != 3 or parts[0] != "comfyui" or parts[1] not in MAIN_FOLDERS or ".." in model_id:
        return ""
    name = parts[2].lower()
    if parts[1] == "checkpoints":
        return "checkpoint"
    if re.search(r"qwen[-_]?image[-_]?2[._]1", name) and name.endswith(".gguf"):
        return "qwen"
    if re.search(r"wan[-_]?2[._]2.*ti2v", name):
        return "wan"
    if re.search(r"ltx[-_]?2[-_.]?5", name):
        return "ltx"
    return ""


def is_video(fam: str) -> bool:
    return fam in ("wan", "ltx")


def _pick(options: list[str], what: str, *words: str) -> str:
    for name in options:
        if all(w in name.lower() for w in words):
            return name
    raise ValueError(f"ComfyUI has no {what} for this model (a file with: {', '.join(words)})")


def _text(clip: list, text: str) -> dict:
    return {"class_type": "CLIPTextEncode", "inputs": {"clip": clip, "text": text}}


def _sample(model: list, pos: list, neg: list, latent: list, seed: int, steps: int, cfg: float, sampler: str,
            scheduler: str) -> dict:
    return {"class_type": "KSampler", "inputs": {"model": model, "positive": pos, "negative": neg, "latent_image": latent,
                                                 "seed": seed, "steps": steps, "cfg": cfg, "sampler_name": sampler,
                                                 "scheduler": scheduler, "denoise": 1.0}}


def _video(images: list, fps: int, **audio: list) -> dict:
    return {"video": {"class_type": "CreateVideo", "inputs": {"images": images, "fps": fps, **audio}},
            "out": {"class_type": "SaveVideo", "inputs": {"video": ["video", 0], "filename_prefix": "kokpit-try/video",
                                                          "format": "auto", "codec": "auto"}}}


def _checkpoint(file: str, prompt: str, seed: int, clips: list[str], vaes: list[str]) -> dict:
    side = 512 if any(k in file.lower() for k in ("1.5", "1_5", "v1-5", "sd15")) else 1024
    return {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": file}},
        "pos": _text(["ckpt", 1], prompt), "neg": _text(["ckpt", 1], NOT_WANTED),
        "latent": {"class_type": "EmptyLatentImage", "inputs": {"width": side, "height": side, "batch_size": 1}},
        "sample": _sample(["ckpt", 0], ["pos", 0], ["neg", 0], ["latent", 0], seed, 25, 6.5, "dpmpp_2m", "karras"),
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sample", 0], "vae": ["ckpt", 2]}},
        "out": {"class_type": "PreviewImage", "inputs": {"images": ["decode", 0]}},
    }


def _qwen(file: str, prompt: str, seed: int, clips: list[str], vaes: list[str]) -> dict:
    return {
        "unet": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": file}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": _pick(clips, "text encoder", "qwen"),
                                                        "type": "qwen_image", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": _pick(vaes, "VAE", "qwen")}},
        "cond": {"class_type": "TextEncodeQwenImage21", "inputs": {"clip": ["clip", 0], "vae": ["vae", 0], "prompt": prompt,
                                                                   "negative_prompt": NOT_WANTED, "resolution": 1024}},
        "sample": _sample(["unet", 0], ["cond", 0], ["cond", 1], ["cond", 2], seed, 30, 4.0, "euler", "simple"),
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sample", 0], "vae": ["vae", 0]}},
        "out": {"class_type": "PreviewImage", "inputs": {"images": ["decode", 0]}},
    }


def _wan(file: str, prompt: str, seed: int, clips: list[str], vaes: list[str]) -> dict:
    return {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": file, "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": _pick(clips, "text encoder", "umt5"), "type": "wan",
                                                        "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": _pick(vaes, "VAE", "wan2.2")}},
        "pos": _text(["clip", 0], prompt), "neg": _text(["clip", 0], NOT_WANTED),
        "shift": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["unet", 0], "shift": 8.0}},
        "latent": {"class_type": "Wan22ImageToVideoLatent", "inputs": {"vae": ["vae", 0], "width": 832, "height": 480,
                                                                       "length": 49, "batch_size": 1}},
        "sample": _sample(["shift", 0], ["pos", 0], ["neg", 0], ["latent", 0], seed, 20, 5.0, "uni_pc", "simple"),
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sample", 0], "vae": ["vae", 0]}},
        **_video(["decode", 0], 24),
    }


def _ltx(file: str, prompt: str, seed: int, clips: list[str], vaes: list[str]) -> dict:
    # shortcut: one stage at 768x512; the official two stages need the LTX latent upscaler, not installed here
    frames, fps = 97, 24
    return {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": file, "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": _pick(clips, "text encoder", "gemma", "ltx"),
                                                        "type": "ltxv", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": _pick(vaes, "video VAE", "ltx", "video")}},
        "avae": {"class_type": "VAELoader", "inputs": {"vae_name": _pick(vaes, "audio VAE", "ltx", "audio")}},
        "pos": _text(["clip", 0], prompt), "neg": _text(["clip", 0], NOT_WANTED),
        "cond": {"class_type": "LTXVConditioning", "inputs": {"positive": ["pos", 0], "negative": ["neg", 0],
                                                              "frame_rate": fps}},
        "latent": {"class_type": "EmptyLTXVLatentVideo", "inputs": {"width": 768, "height": 512, "length": frames,
                                                                    "batch_size": 1}},
        "sound": {"class_type": "LTXVEmptyLatentAudio", "inputs": {"frames_number": frames, "frame_rate": fps,
                                                                   "batch_size": 1, "audio_vae": ["avae", 0]}},
        "av": {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["latent", 0], "audio_latent": ["sound", 0]}},
        "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "guider": {"class_type": "LTXVDualCFGGuider", "inputs": {"model": ["unet", 0], "positive": ["cond", 0],
                                                                 "negative": ["cond", 1], "video_cfg": 1.0, "audio_cfg": 1.0}},
        "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler_ancestral"}},
        "sigmas": {"class_type": "ManualSigmas",
                   "inputs": {"sigmas": "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"}},
        "sample": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["noise", 0], "guider": ["guider", 0],
                                                                    "sampler": ["sampler", 0], "sigmas": ["sigmas", 0],
                                                                    "latent_image": ["av", 0]}},
        "split": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["sample", 0]}},
        "decode": {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["split", 0], "vae": ["vae", 0], "tile_size": 512,
                                                              "overlap": 64, "temporal_size": 64, "temporal_overlap": 16}},
        "voice": {"class_type": "LTXVAudioVAEDecode", "inputs": {"samples": ["split", 1], "audio_vae": ["avae", 0]}},
        **_video(["decode", 0], fps, audio=["voice", 0]),
    }


BUILD = {"checkpoint": _checkpoint, "qwen": _qwen, "wan": _wan, "ltx": _ltx}


def workflow(model_id: str, prompt: str, seed: int, clips: list[str], vaes: list[str]) -> dict:
    """The graph for ComfyUI's /prompt; its result comes out of the node "out". ValueError: said to the person."""
    fam = family(model_id)
    if not fam:
        raise ValueError("No ready workflow for this model")
    return BUILD[fam](model_id.split("/", 2)[2], prompt, seed, clips, vaes)


def keep(project: str, prompt: str, data: bytes, ext: str) -> str:
    """Writes a creation in the project's `Créations` folder, under a new name; returns it relative to the project."""
    root = projects.place(project)
    folder = root / CREATIONS
    folder.mkdir(exist_ok=True)
    if folder.is_symlink():                                      # it could lead anywhere
        raise ValueError("The Créations folder leads outside the project")
    stem = f"{datetime.now():%Y%m%d-%H%M%S}-{projects._slug(prompt[:60])}"
    for n in range(1, 100):
        path = folder / f"{stem}{'' if n == 1 else f'-{n}'}.{ext}"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        return path.relative_to(root).as_posix()
    raise ValueError("Too many creations with this name")
