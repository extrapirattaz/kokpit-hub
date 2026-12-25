"""Kokpit Hub: "Talk to it" for the image and video models, what a project keeps of it, what every harness is given."""
from __future__ import annotations

import base64
import time

import httpx
import pytest

from maxxing import kokpit_media as media
from maxxing import kokpit_projects, local_models
from maxxing.api import kokpit_try
from maxxing.engines import skills as harness_skills

CLIPS = ["gemma4_12b_ltx25.safetensors", "qwen3vl_8b.safetensors", "umt5_xxl.safetensors"]
VAES = ["ltx25_audio_vae.safetensors", "ltx25_video_vae.safetensors", "qwen_image_2.1_vae.safetensors", "wan2.2_vae.safetensors"]
MODELS = {"comfyui/checkpoints/sd_xl_base_1.0.safetensors": "checkpoint",
          "comfyui/diffusion_models/qwen-image-2.1-UC-Q8_0.gguf": "qwen",
          "comfyui/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors": "wan",
          "comfyui/diffusion_models/ltx25_uncensored_v1.1-fp8_scaled.safetensors": "ltx"}


def test_every_family_has_a_complete_workflow_and_parts_have_none():
    for model, fam in MODELS.items():
        assert media.family(model) == fam
        graph = media.workflow(model, "a boat", 1, CLIPS, VAES)
        assert "out" in graph
        for node in graph.values():
            for value in node["inputs"].values():
                assert not isinstance(value, list) or value[0] in graph, (model, node["class_type"])
    for part in ("comfyui/vae/wan2.2_vae.safetensors", "comfyui/text_encoders/umt5.safetensors",
                 "comfyui/upscale_models/RealESRGAN_x4plus.pth", "hf/org/LTX-2.5", "comfyui/checkpoints/../x"):
        assert not media.family(part), part
    with pytest.raises(ValueError, match="text encoder"):
        media.workflow("comfyui/diffusion_models/wan2.2_ti2v_5B.safetensors", "a boat", 1, [], VAES)


def test_the_list_says_which_models_can_be_talked_to_and_ltx_is_a_video():
    m = local_models._model("comfyui/diffusion_models/ltx25_uncensored.safetensors", "ComfyUI", "", "disk", "image")
    assert m["talk"] and m["kind"] == "video"
    assert not local_models._model("comfyui/vae/wan2.2_vae.safetensors", "ComfyUI", "", "disk", "video")["talk"]


@pytest.fixture
def project(client, mx):
    folder = mx["tmp"] / "Jeu"
    folder.mkdir()
    name = client.post("/api/kokpit/projects", json={"name": "Jeu", "folder": str(folder), "kno": "none"}).json()["name"]
    return {"name": name, "folder": folder}


def test_what_a_model_makes_is_kept_in_the_project(client, project):
    png = "data:image/png;base64," + base64.b64encode(b"PNG-bytes").decode()
    body = {"project": project["name"], "prompt": "Un bateau rouge !", "data": png}
    first = client.post("/api/kokpit/try/keep", json=body).json()["saved"]
    second = client.post("/api/kokpit/try/keep", json=body).json()["saved"]
    assert first != second and first.startswith("Créations/") and first.endswith("un-bateau-rouge.png")
    assert (project["folder"] / first).read_bytes() == b"PNG-bytes"
    assert client.post("/api/kokpit/try/keep", json={**body, "data": "data:text/html;base64,PGI+"}).status_code == 400
    assert client.post("/api/kokpit/try/keep", json={**body, "project": "nope"}).status_code == 404


def test_a_creations_folder_that_leads_outside_is_refused(project, mx):
    (mx["tmp"] / "elsewhere").mkdir()
    (project["folder"] / media.CREATIONS).symlink_to(mx["tmp"] / "elsewhere")
    with pytest.raises(ValueError):
        media.keep(project["name"], "x", b"x", "png")
    assert not list((mx["tmp"] / "elsewhere").iterdir())


def test_a_creation_is_made_saved_and_given_to_the_page(client, project, monkeypatch):
    def comfy(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/object_info/CLIPLoader"):
            return httpx.Response(200, json={"CLIPLoader": {"input": {"required": {"clip_name": [CLIPS]}}}})
        if path.startswith("/object_info/VAELoader"):
            return httpx.Response(200, json={"VAELoader": {"input": {"required": {"vae_name": [VAES]}}}})
        if path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p1"})
        if path == "/history/p1":
            return httpx.Response(200, json={"p1": {"outputs": {"out": {
                "images": [{"filename": "video_1.mp4", "subfolder": "kokpit-try", "type": "output"}]}}}})
        return httpx.Response(200, content=b"MP4")
    real = httpx.AsyncClient
    monkeypatch.setattr(kokpit_try.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(comfy)))
    monkeypatch.setattr(kokpit_try, "POLL_S", 0.01)
    wan = next(m for m, f in MODELS.items() if f == "wan")
    r = client.post("/api/kokpit/try/comfy", json={"model": wan, "prompt": "a boat", "project": project["name"]})
    assert r.status_code == 200, r.text
    for _ in range(200):
        now = client.get(f"/api/kokpit/try/comfy/{r.json()['job']}").json()
        if now["state"] != "working":
            break
        time.sleep(0.02)
    assert now["state"] == "done" and now["kind"] == "video" and now["media"].startswith("data:video/mp4;base64,")
    assert (project["folder"] / now["saved"]).read_bytes() == b"MP4"
    assert not kokpit_try._busy.locked()
    assert client.post("/api/kokpit/try/comfy", json={"model": "comfyui/vae/x.safetensors", "prompt": "a"}).status_code == 400


def test_a_project_tells_its_agents_to_stay_in_its_folder(project):
    note = kokpit_projects.note_of(f"projects/{project['name']}/topics/main")
    assert str(project["folder"]) in note and "only in its folder" in note and "kno_context" not in note


def test_a_new_project_finds_or_makes_its_kno_project(client, mx, monkeypatch):
    vault = mx["tmp"] / "vault"
    vault.mkdir()
    made: list[list[str]] = []
    rows: list[dict] = []
    monkeypatch.setattr(kokpit_projects, "kno_bin", lambda: "kno")
    monkeypatch.setattr(kokpit_projects, "kno_vault", lambda cfg=None: str(vault))
    monkeypatch.setattr(kokpit_projects, "kno_projects", lambda v: list(rows))

    def run(args, **kw):
        made.append(args)
        (vault / "projects" / "neuf").mkdir(parents=True)
        rows.append({"id": "prj_1", "name": args[-1], "status": "active", "folder": str(vault / "projects" / "neuf")})
    monkeypatch.setattr(kokpit_projects.subprocess, "run", run)
    out = client.post("/api/kokpit/projects", json={"name": "Neuf"}).json()
    assert out["kno"] == {"id": "prj_1", "name": "Neuf"} and out["folder"] == str(vault / "projects" / "neuf")
    assert made[0][-3:] == ["new", "--", "Neuf"]
    again = client.post("/api/kokpit/projects", json={"name": "neuf"}).json()
    assert again["kno"]["id"] == "prj_1" and len(made) == 1                  # found by its name: nothing made twice
    assert client.post("/api/kokpit/projects", json={"name": "Seul", "kno": "none"}).json()["kno"] is None


def test_no_skill_is_left_out_of_what_a_harness_is_told(tmp_path):
    def skill(i: int, about: str) -> None:
        d = tmp_path / f"skill-{i:03d}"
        d.mkdir()
        (d / "SKILL.md").write_text(f"---\nname: skill-{i:03d}\ndescription: {about}\n---\n")
    skill(0, "does 0")
    assert harness_skills.catalogue(str(tmp_path), [tmp_path]).endswith(f"In {tmp_path}:\n- skill-000: does 0")
    for i in range(1, 150):
        skill(i, f"does {i} " + "word " * 80)
    text = harness_skills.catalogue(str(tmp_path), [tmp_path])
    assert "- skill-000: does 0\n" in text and "- skill-149: does 149 word" in text
    assert len(text) < harness_skills.LIST_CHARS + len(harness_skills.INTRO) + 10
