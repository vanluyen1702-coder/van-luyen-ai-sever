
import os
import uuid
import asyncio
import subprocess
import tempfile
from pathlib import Path

import fal_client
import httpx
import imageio_ffmpeg

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel

app = FastAPI(title="VAN LUYEN AI", version="2.0.0")

FAL_KEY = os.getenv("FAL_KEY")
MODEL = os.getenv(
    "FAL_MODEL_ID",
    "fal-ai/wan-25-preview/text-to-video"
)

TEMP = Path(tempfile.gettempdir()) / "van_luyen_ai"
TEMP.mkdir(exist_ok=True)

MAX_UPLOAD = 100 * 1024 * 1024


def cleanup(*paths):
    for p in paths:
        try:
            Path(p).unlink(missing_ok=True)
        except Exception:
            pass


def get_video_url(data):
    if isinstance(data, dict):
        video = data.get("video")
        if isinstance(video, dict) and video.get("url"):
            return video["url"]
        if isinstance(video, str):
            return video

        for value in data.values():
            result = get_video_url(value)
            if result:
                return result

    if isinstance(data, list):
        for value in data:
            result = get_video_url(value)
            if result:
                return result

    return None


async def download_video(url, path):
    if not url.startswith("https://"):
        raise HTTPException(502, "Video URL không hợp lệ")

    total = 0

    async with httpx.AsyncClient(timeout=180) as client:
        async with client.stream("GET", url) as response:
            response.raise_for_status()

            with open(path, "wb") as f:
                async for chunk in response.aiter_bytes(1024 * 1024):
                    total += len(chunk)
                    if total > 250 * 1024 * 1024:
                        raise HTTPException(413, "Video quá lớn")
                    f.write(chunk)


class GenerateRequest(BaseModel):
    prompt: str


@app.get("/", response_class=HTMLResponse)
async def home():
    return HTML


@app.get("/health")
async def health():
    return {
        "status": "online",
        "name": "VAN LUYEN AI",
        "ai_enabled": bool(FAL_KEY)
    }


@app.post("/generate")
async def generate(data: GenerateRequest):
    prompt = data.prompt.strip()

    if len(prompt) < 5 or len(prompt) > 2000:
        raise HTTPException(400, "Mô tả phải từ 5 đến 2000 ký tự")

    if not FAL_KEY:
        raise HTTPException(503, "Chưa cấu hình FAL_KEY")

    output = TEMP / f"{uuid.uuid4()}.mp4"

    try:
        result = await asyncio.to_thread(
            fal_client.subscribe,
            MODEL,
            arguments={"prompt": prompt}
        )

        url = get_video_url(result)

        if not url:
            raise RuntimeError("AI không trả về video")

        await download_video(url, output)

        return FileResponse(
            output,
            media_type="video/mp4",
            filename="van-luyen-ai.mp4",
            background=BackgroundTask(cleanup, output)
        )

    except Exception as e:
        cleanup(output)
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(502, str(e)[:500])


def convert_video(source, output):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    command = [
        ffmpeg, "-y",
        "-i", str(source),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-vf", "scale='min(1280,iw)':-2",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-movflags", "+faststart",
        str(output)
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=180
    )

    if result.returncode != 0:
        raise RuntimeError(result.stderr[-1500:])

    if not output.exists() or output.stat().st_size == 0:
        raise RuntimeError("Không xuất được MP4")


@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    ext = Path(file.filename or "").suffix.lower()

    if ext not in [".mp4", ".mov", ".avi", ".webm", ".m4v"]:
        raise HTTPException(400, "Định dạng không hỗ trợ")

    source = TEMP / f"{uuid.uuid4()}{ext}"
    output = TEMP / f"{uuid.uuid4()}.mp4"

    try:
        size = 0

        with open(source, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break

                size += len(chunk)

                if size > MAX_UPLOAD:
                    raise HTTPException(413, "Video tối đa 100 MB")

                f.write(chunk)

        if size == 0:
            raise HTTPException(400, "File trống")

        await asyncio.to_thread(
            convert_video, source, output
        )

        return FileResponse(
            output,
            media_type="video/mp4",
            filename="van-luyen-export.mp4",
            background=BackgroundTask(cleanup, source, output)
        )

    except Exception as e:
        cleanup(source, output)
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(500, str(e)[:500])

    finally:
        await file.close()


HTML = """
<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VĂN LUYỆN AI</title>
<style>
*{box-sizing:border-box}
body{
 margin:0;background:#080b17;color:white;
 font-family:Arial,sans-serif
}
header{
 text-align:center;padding:30px 15px;
 background:linear-gradient(120deg,#101a38,#32105d);
 border-bottom:1px solid #714cff
}
h1{color:#ad91ff;letter-spacing:3px}
main{max-width:750px;margin:30px auto;padding:15px}
.card{
 background:#11182a;border:1px solid #393c69;
 border-radius:17px;padding:22px;margin-bottom:22px
}
h2{color:#bba2ff}
textarea,input{
 width:100%;padding:14px;margin:12px 0;
 background:#080d1d;color:white;
 border:1px solid #5545a8;border-radius:10px
}
textarea{height:120px}
button{
 width:100%;padding:15px;margin-top:10px;
 background:linear-gradient(90deg,#673bff,#a02cff);
 color:white;border:0;border-radius:10px;
 font-size:16px;font-weight:bold
}
button:disabled{opacity:.5}
video{width:100%;margin-top:15px;border-radius:12px}
.status{color:#c4b4ff;margin-top:15px}
.download{
 display:block;text-align:center;padding:15px;
 margin-top:15px;background:#168b65;
 color:white;text-decoration:none;border-radius:10px
}
</style>
</head>
<body>
<header>
<h1>VĂN LUYỆN AI</h1>
<p>AI VIDEO GENERATOR & EXPORT</p>
</header>

<main>
<section class="card">
<h2>✦ AI TẠO VIDEO</h2>
<textarea id="prompt"
placeholder="Nhập ý tưởng video của bạn..."></textarea>
<button id="gen" onclick="generate()">TẠO VIDEO AI</button>
<div id="gs" class="status"></div>
<div id="gr"></div>
</section>

<section class="card">
<h2>▣ TẢI LÊN VÀ XUẤT VIDEO</h2>
<input id="file" type="file" accept="video/*">
<button id="up" onclick="upload()">XUẤT VIDEO MP4</button>
<div id="us" class="status"></div>
<div id="ur"></div>
</section>
</main>

<script>
async function showVideo(response, target, filename){
 if(!response.ok){
  let data={};
  try{data=await response.json()}catch(e){}
  throw new Error(data.detail || "Có lỗi xảy ra");
 }

 const blob=await response.blob();
 const url=URL.createObjectURL(blob);

 target.innerHTML=`
 <video controls playsinline src="${url}"></video>
 <a class="download" href="${url}" download="${filename}">
 TẢI VIDEO VỀ ĐIỆN THOẠI
 </a>`;
}

async function generate(){
 const prompt=document.getElementById("prompt").value.trim();
 const button=document.getElementById("gen");
 const status=document.getElementById("gs");
 const result=document.getElementById("gr");

 if(prompt.length<5){
  status.textContent="Hãy nhập mô tả video.";
  return;
 }

 button.disabled=true;
 result.innerHTML="";
 status.textContent="AI đang tạo video...";

 try{
  const response=await fetch("/generate",{
   method:"POST",
   headers:{"Content-Type":"application/json"},
   body:JSON.stringify({prompt})
  });

  await showVideo(response,result,"van-luyen-ai.mp4");
  status.textContent="Tạo video thành công!";
 }catch(e){
  status.textContent="Lỗi: "+e.message;
 }finally{
  button.disabled=false;
 }
}

async function upload(){
 const file=document.getElementById("file").files[0];
 const button=document.getElementById("up");
 const status=document.getElementById("us");
 const result=document.getElementById("ur");

 if(!file){
  status.textContent="Hãy chọn video.";
  return;
 }

 button.disabled=true;
 result.innerHTML="";
 status.textContent="Đang xử lý video...";

 try{
  const form=new FormData();
  form.append("file",file);

  const response=await fetch("/upload",{
   method:"POST",
   body:form
  });

  await showVideo(response,result,"van-luyen-export.mp4");
  status.textContent="Xuất MP4 thành công!";
 }catch(e){
  status.textContent="Lỗi: "+e.message;
 }finally{
  button.disabled=false;
 }
}
</script>
</body>
</html>
"""
